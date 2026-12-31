"""只调用 PP-OCRv6 ONNX 产出页级行级原始 OCR 数据 + 原页渲染图；不做任何 AI 后处理。"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from mineru.model.ocr.pp_ocr_v6_onnx import PPOCRv6ONNX

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT  # noqa: E402

CFG = json.loads((LAB / "config" / "exp_f.json").read_text(encoding="utf-8"))
OUT = LAB / "exp_raw"
OUT.mkdir(parents=True, exist_ok=True)
MODEL_DIR = Path(r"E:\F\_runtime\models\MinerU-4_models_onnx\OCR\paddleocr")
DPI = CFG["dpi"]


def main() -> None:
    manifest = list(csv.DictReader(open(r"E:\F\资料库_文本化\index\library_manifest.csv", encoding="utf-8-sig")))
    t_load = time.perf_counter()
    ocr = PPOCRv6ONNX(
        str(MODEL_DIR / "ch_PP-OCRv6_tiny_det_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_inference.yml"),
        device="cpu",
    )
    load_sec = round(time.perf_counter() - t_load, 3)

    doc = {
        "schema": "ocr-raw-v1",
        "note": "仅 PP-OCRv6 ONNX det+rec 的原始行级输出；无版面分类、无 LLM/VLM、无纠错、无剔噪",
        "dpi": DPI,
        "model": {
            "det": str(MODEL_DIR / "ch_PP-OCRv6_tiny_det_infer.onnx"),
            "rec": str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
            "dict": str(MODEL_DIR / "ch_PP-OCRv6_small_rec_inference.yml"),
            "load_sec": load_sec,
        },
        "pages": [],
    }

    for book, rel_suffix in CFG["books"].items():
        rel = next(r["rel"] for r in manifest if r["rel"].replace("\\", "/").endswith(rel_suffix))
        pdf_path = SOURCE_ROOT / rel
        sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        pdf = pdfium.PdfDocument(str(pdf_path))
        for pno in CFG["pages"][book]:
            t0 = time.perf_counter()
            pil = pdf[pno - 1].render(scale=DPI / 72).to_pil().convert("RGB")
            t_render = time.perf_counter() - t0
            scan_name = f"{book}_p{pno}.jpg"
            pil.save(OUT / scan_name, quality=88, optimize=True)
            t1 = time.perf_counter()
            res = ocr.ocr(np.asarray(pil))[0] or []
            t_ocr = time.perf_counter() - t1
            lines = []
            for quad, (text, conf) in res:
                xs = [p[0] for p in quad]
                ys = [p[1] for p in quad]
                lines.append({
                    "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad],
                    "bbox": [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)],
                    "text": text,
                    "conf": round(float(conf), 4),
                })
            rec = {
                "book": book,
                "rel": rel,
                "pdf_sha256": sha,
                "page": pno,
                "width": pil.width,
                "height": pil.height,
                "scan": f"exp_raw/{scan_name}",
                "render_sec": round(t_render, 3),
                "ocr_sec": round(t_ocr, 3),
                "line_count": len(lines),
                "char_count": sum(len(x["text"]) for x in lines),
                "lines": lines,
            }
            doc["pages"].append(rec)
            print(f"{book:8s} p{pno:<3d} lines={len(lines):3d} chars={rec['char_count']:4d} "
                  f"render={t_render:.2f}s ocr={t_ocr:.2f}s", flush=True)
        pdf.close()

    (OUT / "raw_ocr.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    total_pages = len(doc["pages"])
    total_ocr = sum(p["ocr_sec"] for p in doc["pages"])
    total_render = sum(p["render_sec"] for p in doc["pages"])
    print(f"DONE pages={total_pages} load={load_sec:.2f}s render={total_render:.2f}s "
          f"ocr={total_ocr:.2f}s ocr_s_per_page={total_ocr / total_pages:.3f}")


if __name__ == "__main__":
    main()
