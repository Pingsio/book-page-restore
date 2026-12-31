"""从 MinerU 日志提取冷启动与推理阶段耗时分解。"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402


def last_match(pattern: str, text: str):
    ms = re.findall(pattern, text)
    return ms[-1] if ms else None


def main() -> int:
    rows = []
    for mp in sorted((LAB / "logs").glob("*.log")):
        rid = mp.stem
        t = mp.read_text(encoding="utf-8", errors="replace")
        m = json.loads((LAB / "runs" / rid / "metrics.json").read_text(encoding="utf-8"))
        predictor = last_match(r"get lmdeploy-engine predictor cost:\s*([\d.]+)s", t)
        infer = last_match(r"model_list infer finished,.*?pages=(\d+),\s*cost=([\d.]+)s,\s*speed=([\d.]+)\s*page/s", t)
        layout = last_match(r"Layout Predict: 100%\|[^\r\n]*?(\d+\.\d+)it/s", t)
        vlm = last_match(r"VLM Predict: 100%\|[^\r\n]*?(\d+)/(\d+)", t)
        ocr = last_match(r"OCR-det: 100%\|[^\r\n]*?(\d+)/(\d+)", t)
        win = last_match(r"page_count=(\d+),\s*window_size=(\d+),\s*total_windows=(\d+)", t)
        r = {
            "run_id": rid,
            "n_pages": m["n_pages"],
            "total_sec": m["elapsed_sec"],
            "predictor_load_sec": float(predictor) if predictor else None,
            "infer_sec": float(infer[1]) if infer else None,
            "infer_sec_per_page": round(float(infer[1]) / m["n_pages"], 2) if infer else None,
            "infer_page_per_sec": float(infer[2]) if infer else None,
            "layout_it_per_sec": float(layout) if layout else None,
            "vlm_blocks": int(vlm[1]) if vlm else None,
            "ocr_regions": int(ocr[1]) if ocr else None,
            "window_size": int(win[1]) if win else None,
            "gpu_mem_peak_mib": m["gpu_mem_peak_mib"],
            "zip_mb": m["zip_mb"],
        }
        rows.append(r)
    out = LAB / "analysis" / "timing_breakdown.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
