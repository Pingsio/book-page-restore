"""评估「剔除装饰性/重复性噪声块」前后的分流判别效果。"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402

feats = json.loads((LAB / "analysis" / "page_features.json").read_text(encoding="utf-8"))
noise = json.loads((LAB / "analysis" / "noise_report.json").read_text(encoding="utf-8"))
gl = json.loads((LAB / "samples" / "route_labels.json").read_text(encoding="utf-8"))["labels"]

TEXT_TYPES = {"text", "ref_text", "paragraph_title", "header", "footer", "page_number", "page_footnote"}
SPECIAL_TYPES = ("image", "table", "equation", "equation_inline", "chart", "code", "index")


def enriched(f: dict, clean: bool) -> dict:
    rid = f["run_id"]
    pidx = f["page_idx"]
    if not clean or rid not in noise:
        tc = collections.Counter(f["type_counts"])
        noise_reasons = []
    else:
        tc = collections.Counter(noise[rid]["kept_types_by_page"].get(str(pidx), {}))
        noise_reasons = [n["type"] for n in noise[rid]["noise_by_page"].get(str(pidx), [])]
    out = dict(f)
    out["tc"] = tc
    out["noise_types"] = noise_reasons
    return out


def rule_flags(f: dict, clean: bool) -> dict:
    tc = f["tc"]
    exotic = any(tc.get(k, 0) for k in ("image", "table", "equation", "equation_inline", "index", "doc_title", "aside_text", "chart", "code"))
    special = any(tc.get(k, 0) for k in SPECIAL_TYPES)
    chars = f["body_chars"]
    area = f["bbox_area"] or 0
    return {
        "R1_exotic": exotic,
        "R2_exotic_or_lowchars": exotic or chars <= 60,
        "R3_R2_or_lowarea": exotic or chars <= 60 or area < 0.55,
        "R6_special_only": special or (tc.get("image", 0) + tc.get("table", 0) + tc.get("equation", 0)) > 0,
        "R7_clean_special": special or chars <= 60,
        "R8_clean_special_strict": special,
    }


def evaluate(rows: list[dict], tag: str, clean: bool):
    data = [enriched(f, clean) for f in rows]
    rid_of = lambda r: r.replace("C_flash_", "A_")
    truth = {(rid_of(f["run_id"]), str(f["pdf_page_1based"])): gl[rid_of(f["run_id"])][str(f["pdf_page_1based"])]
             for f in data}
    n_special = sum(1 for v in truth.values() if v == "special")
    n_plain = sum(1 for v in truth.values() if v == "plain")
    print(f"\n=== {tag} | clean={clean} | n={len(data)} plain={n_plain} special={n_special} ===")
    res = {}
    for name in rule_flags(data[0], clean):
        tp = fp = tn = fn = 0
        miss = []
        for f in data:
            g = truth[(rid_of(f["run_id"]), str(f["pdf_page_1based"]))]
            pred = rule_flags(f, clean)[name]
            nonplain = g != "plain"
            if pred and nonplain: tp += 1
            elif pred and not nonplain: fp += 1
            elif not pred and not nonplain: tn += 1
            else:
                fn += 1
                if g == "special": miss.append(f"{f['run_id']} p{f['pdf_page_1based']}")
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        plain_prec = tn / (tn + fn) if tn + fn else 0
        res[name] = {"flag": tp + fp, "nonplain_P": round(prec, 3), "nonplain_R": round(rec, 3),
                     "plain_P": round(plain_prec, 3), "miss_special": len(miss), "miss_list": miss}
        print(f"  {name:26s} flag={tp+fp:2d} 非正文P={prec:.3f} R={rec:.3f} 判纯正文P={plain_prec:.3f} "
              f"special漏放={len(miss)}/{n_special}  {miss}")
    return res


std = [f for f in feats if f["run_id"].startswith("A_")]
fl = [f for f in feats if f["run_id"].startswith("C_flash_")]
nat = [f for f in feats if f["run_id"].startswith("N_")]

out = {"standard": {"raw": evaluate(std, "standard 60p", False), "clean": evaluate(std, "standard 60p", True)},
       "flash": {"raw": evaluate(fl, "flash 60p", False), "clean": evaluate(fl, "flash 60p", True)}}

print("\n=== 自然分布 338 页 flag 率（raw vs clean）===")
nat_summary = {}
for rid in sorted(set(f["run_id"] for f in nat)):
    rows = [f for f in nat if f["run_id"] == rid]
    r = {}
    for name in rule_flags(enriched(rows[0], False), False):
        a = sum(1 for f in rows if rule_flags(enriched(f, False), False)[name])
        b = sum(1 for f in rows if rule_flags(enriched(f, True), True)[name])
        r[name] = {"raw": a, "clean": b, "pages": len(rows)}
        print(f"  {rid:18s} {name:26s} {a:3d} -> {b:3d}  ({a/len(rows):.3f} -> {b/len(rows):.3f})")
    nat_summary[rid] = r
out["natural"] = nat_summary

# 噪声在各 run 击中的真特殊内容（面积大的 image/table/equation 被误删？）
print("\n=== 被 noise_filter 剔除的非装饰类块（需人工复核是否误删）===")
for rid, r in sorted(noise.items()):
    suspicious = [n for items in r["noise_by_page"].values() for n in items
                  if n["type"] in ("image", "table", "equation", "chart", "code", "index") and n["area"] > 0.025]
    if suspicious:
        print(f"  {rid}: {len(suspicious)}", suspicious[:5])
(LAB / "analysis" / "noise_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("SAVED noise_eval.json")
