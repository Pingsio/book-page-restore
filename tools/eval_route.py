"""按「纯正文 vs 需特殊处理」新金标评估 MinerU 输出信号的判别能力与漏放率。"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402

feats = json.loads((LAB / "analysis" / "page_features.json").read_text(encoding="utf-8"))
gl = json.loads((LAB / "samples" / "route_labels.json").read_text(encoding="utf-8"))["labels"]

TEXT_TYPES = {"text", "ref_text", "paragraph_title", "header", "footer", "page_number"}


def nontext_blocks(f: dict) -> int:
    return sum(1 for k, v in f["type_counts"].items() if k not in TEXT_TYPES)


def rules(f: dict) -> dict:
    tc = f["type_counts"]
    assets = f["image_assets"]
    chars = f["body_chars"]
    exotic = any(tc.get(k, 0) for k in ("image", "table", "equation", "index", "doc_title", "aside_text"))
    return {
        "R1_exotic": exotic or assets > 0,
        "R2_exotic_or_lowchars": exotic or assets > 0 or chars <= 60,
        "R3_exotic_or_lowchars_or_lowarea": exotic or assets > 0 or chars <= 60 or f["bbox_area"] < 0.55,
        "R4_nontext_block": nontext_blocks(f) > 0 or assets > 0,
        "R5_R2_plus_doc_title": exotic or assets > 0 or chars <= 60 or tc.get("doc_title", 0) > 0,
        "R6_image_table_eq_only": any(tc.get(k, 0) for k in ("image", "table", "equation")) or assets > 0,
    }


def evaluate(rows: list[dict], tag: str):
    gold = [(f["run_id"], str(f["pdf_page_1based"])) for f in rows]
    rid = lambda r: r.replace("C_flash_", "A_")
    truth = {(rid(k[0]), k[1]): gl[rid(k[0])][k[1]] for k in gold}
    print(f"\n=== {tag} (n={len(rows)}) gold={dict(collections.Counter(truth.values()))} ===")
    print("信号在各金标类中的命中率：")
    sigs = ["has_image", "has_table", "has_equation", "has_index", "has_doc_title"]
    for s in sigs:
        c = collections.Counter()
        n = collections.Counter()
        for f in rows:
            g = truth[(rid(f["run_id"]), str(f["pdf_page_1based"]))]
            n[g] += 1
            c[g] += bool(f[s])
        print(f"  {s:16s} " + "  ".join(f"{k}={c[k]}/{n[k]}" for k in ("plain", "special", "trivial")))

    for name in rules(rows[0]):
        tp = fp = tn = fn = 0
        miss_special = []
        for f in rows:
            g = truth[(rid(f["run_id"]), str(f["pdf_page_1based"]))]
            pred_nonplain = rules(f)[name]
            is_nonplain = g != "plain"
            if pred_nonplain and is_nonplain:
                tp += 1
            elif pred_nonplain and not is_nonplain:
                fp += 1
            elif not pred_nonplain and not is_nonplain:
                tn += 1
            else:
                fn += 1
                if g == "special":
                    miss_special.append(f"{f['run_id']} p{f['pdf_page_1based']}")
        prec = tp / (tp + fp) if tp + fp else 0
        rec = tp / (tp + fn) if tp + fn else 0
        plain_prec = tn / (tn + fn) if tn + fn else 0
        leak = len(miss_special) / sum(1 for v in truth.values() if v == "special")
        print(f"  {name:34s} flag={tp+fp:2d} 非正文P={prec:.3f} R={rec:.3f} | 判纯正文P={plain_prec:.3f} "
              f"| special漏放={len(miss_special)}/{sum(1 for v in truth.values() if v=='special')} ({leak:.3f})")
        if name in ("R2_exotic_or_lowchars", "R3_exotic_or_lowchars_or_lowarea"):
            print("     漏放:", ", ".join(miss_special))
    return truth


std = [f for f in feats if f["run_id"].startswith("A_")]
fl = [f for f in feats if f["run_id"].startswith("C_flash_")]
evaluate(std, "standard")
evaluate(fl, "flash")

# flash 与 standard 在最优判别规则上的一致率
flmap = {(f["run_id"].replace("C_flash_", "A_"), f["pdf_page_1based"]): f for f in fl}
for name in rules(std[0]):
    diff = [f"{f['run_id']} p{f['pdf_page_1based']}" for f in std
            if rules(f)[name] != rules(flmap[(f["run_id"], f["pdf_page_1based"])])[name]]
    print(f"  agree {name:34s} = {60-len(diff)}/60" + (f"  diff={diff}" if diff else ""))
