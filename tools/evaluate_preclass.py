"""评估 MinerU 输出信号对页面预分类的覆盖度，以及 flash 与 standard 的信号一致性。"""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402


def signals(f: dict) -> dict:
    tc = f.get("type_counts", {})
    return {
        "has_index": bool(f["has_index"]),
        "has_image": bool(f["has_image"]),
        "has_equation": bool(f["has_equation"]),
        "has_table": bool(f["has_table"]),
        "has_doc_title": bool(f["has_doc_title"]),
        "col_split": bool(f.get("col_split")),
        "ref_text_dom": tc.get("ref_text", 0) >= 3 and tc.get("text", 0) == 0,
        "low_chars_le30": f["body_chars"] <= 30,
        "high_chars_ge400": f["body_chars"] >= 400,
        "is_first_page": f["pdf_page_1based"] == 1,
    }


def main() -> int:
    feats = json.loads((LAB / "analysis" / "page_features.json").read_text(encoding="utf-8"))
    labels = json.loads((LAB / "samples" / "labels.json").read_text(encoding="utf-8"))["labels"]
    std = [f for f in feats if f["run_id"].startswith("A_")]
    fl = [f for f in feats if f["run_id"].startswith("C_flash_")]
    assert len(std) == 60 and len(fl) == 60, (len(std), len(fl))
    fl_by = {(f["run_id"].replace("C_flash_", "A_"), f["pdf_page_1based"]): f for f in fl}

    # 1. flash vs standard 信号一致性
    keys = list(signals(std[0]).keys()) + ["block_count_bucket"]
    agree_rows = []
    for k in keys:
        same = diff = 0
        for f in std:
            g = fl_by[(f["run_id"], f["pdf_page_1based"])]
            a = signals(f); b = signals(g)
            va = (min(a["block_count"] if "block_count" in a else 0, 0),)
            if k == "block_count_bucket":
                va = f["block_count"] // 5
                vb = g["block_count"] // 5
            else:
                va, vb = a[k], b[k]
            if va == vb:
                same += 1
            else:
                diff += 1
        agree_rows.append({"signal": k, "same": same, "diff": diff,
                           "agreement": round(same / (same + diff), 4)})
    with open(LAB / "analysis" / "flash_vs_standard.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(agree_rows[0].keys()))
        w.writeheader(); w.writerows(agree_rows)
    print("=== flash vs standard (60 pages) ===")
    for r in agree_rows:
        print(f"  {r['signal']:20s} agree={r['agreement']:.3f} diff={r['diff']}")

    # 2. 信号 × 人工标签矩阵（standard 档）
    tag_counts = collections.Counter()
    for rid, d in labels.items():
        for p, ts in d.items():
            tag_counts.update(ts)
    print("=== label counts ===", dict(tag_counts))
    rows = []
    for sig in signals(std[0]):
        hits = [f for f in std if signals(f)[sig]]
        hit_tags = collections.Counter(t for f in hits for t in labels[f["run_id"]].get(str(f["pdf_page_1based"]), []))
        for tag in sorted(tag_counts):
            tp = hit_tags[tag]
            prec = tp / len(hits) if hits else 0
            rec = tp / tag_counts[tag] if tag_counts[tag] else 0
            rows.append({"signal": sig, "label": tag, "signal_hits": len(hits),
                         "tp": tp, "precision": round(prec, 3), "recall": round(rec, 3),
                         "label_total": tag_counts[tag]})
    with open(LAB / "analysis" / "signal_matrix.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)
    print("=== key signal vs label (precision / recall) ===")
    for r in rows:
        if r["precision"] >= 0.5 or r["recall"] >= 0.5:
            print(f"  {r['signal']:18s} -> {r['label']:16s} P={r['precision']:.2f} R={r['recall']:.2f} "
                  f"({r['tp']}/{r['signal_hits']} hits, {r['tp']}/{r['label_total']} label)")

    # 3. 失败案例：目录/表格/插图/空白页中未被对应信号命中的页
    failures = []
    for f in std:
        p = str(f["pdf_page_1based"])
        labs = labels[f["run_id"]].get(p, [])
        s = signals(f)
        if "toc" in labs and not s["has_index"]:
            failures.append({"run": f["run_id"], "page": p, "missed": "toc",
                             "reason": "no index block", "body_chars": f["body_chars"],
                             "type_counts": f["type_counts"]})
        if "table" in labs and not s["has_table"]:
            failures.append({"run": f["run_id"], "page": p, "missed": "table",
                             "reason": "no table block", "body_chars": f["body_chars"],
                             "type_counts": f["type_counts"]})
        if "illustration" in labs and not s["has_image"]:
            failures.append({"run": f["run_id"], "page": p, "missed": "illustration",
                             "reason": "no image block", "body_chars": f["body_chars"],
                             "type_counts": f["type_counts"]})
        if "blank" in labs and not s["low_chars_le30"]:
            failures.append({"run": f["run_id"], "page": p, "missed": "blank",
                             "reason": f"body_chars={f['body_chars']}", "body_chars": f["body_chars"],
                             "type_counts": f["type_counts"]})
    (LAB / "analysis" / "miss_cases.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== miss cases ===", len(failures))
    for x in failures[:30]:
        print(f"  {x['run']:12s} p{x['page']:>3s} missed={x['missed']:12s} {x['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
