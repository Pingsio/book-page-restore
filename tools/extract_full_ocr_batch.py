"""通用行级原始数据抽取器：把 MinerU standard 全功能 middle_json 与同套本地 ONNX
PP-OCRv6 ch + PP-OCRv4 seal 的行级输出合并，产出 full_ocr.json。

零新增模型、零 AI 后处理。只用于批量预跑，不改变 tools/extract_full_ocr.py 历史留档。
用法：
  python -I extract_full_ocr_batch.py <pdf_rel> <run_id> <out_dir> [--no-scan]
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT  # noqa: E402
from mineru.model.ocr.pp_ocr_v6_onnx import PPOCRv6ONNX  # noqa: E402

MODEL_DIR = Path(r"E:\F\_runtime\models\MinerU-4_models_onnx\OCR\paddleocr")
DPI = 200


def block_text(content) -> str:
    """递归展平 middle_json 块内 content：复杂册会出现 list/dict 嵌套（如目录块）。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block_text(x) for x in content)
    if isinstance(content, dict):
        return block_text(content.get("content", ""))
    return ""


def iou(a: list[float], b: list[float]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1])
    ub = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (ua + ub - inter) if ua + ub - inter > 0 else 0.0


def extract(pdf_rel: str, run_id: str, out_dir: Path, save_scan: bool = True) -> dict:
    pdf_path = SOURCE_ROOT / pdf_rel
    middle_path = LAB / "runs" / run_id / "unpacked" / "middle_json.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    middle = json.loads(middle_path.read_text(encoding="utf-8"))
    mp = {p["page_idx"]: p.get("blocks", []) for p in middle["pages"]}

    t_load = time.perf_counter()
    ch = PPOCRv6ONNX(
        str(MODEL_DIR / "ch_PP-OCRv6_tiny_det_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_inference.yml"),
        device="cpu",
    )
    seal = PPOCRv6ONNX(
        str(MODEL_DIR / "seal_PP-OCRv4_det_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
        str(MODEL_DIR / "ch_PP-OCRv6_small_rec_inference.yml"),
        device="cpu",
        lang="seal",
    )
    load_sec = round(time.perf_counter() - t_load, 3)

    slug = run_id
    doc = {
        "schema": "mineru-ocr-full-raw-v1",
        "pdf": pdf_rel,
        "sha256": sha,
        "dpi": DPI,
        "model_tier": "standard",
        "models": {
            "ch_det": str(MODEL_DIR / "ch_PP-OCRv6_tiny_det_infer.onnx"),
            "ch_rec": str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
            "seal_det": str(MODEL_DIR / "seal_PP-OCRv4_det_infer.onnx"),
            "load_sec": load_sec,
            "mineru_middle_json": str(middle_path),
        },
        "pages": [],
    }

    pdf = pdfium.PdfDocument(str(pdf_path))
    for idx in range(len(pdf)):
        pno = idx + 1
        t0 = time.perf_counter()
        pil = pdf[idx].render(scale=DPI / 72).to_pil().convert("RGB")
        img = np.asarray(pil)
        t_render = round(time.perf_counter() - t0, 3)

        t1 = time.perf_counter()
        res = ch.ocr(img)[0] or []
        t_ch = round(time.perf_counter() - t1, 3)

        t2 = time.perf_counter()
        seal_res = seal.ocr(img)[0] or []
        t_seal = round(time.perf_counter() - t2, 3)

        scan_name = f"{slug}_p{pno}.jpg"
        if save_scan:
            pil.save(out_dir / scan_name, quality=90, optimize=True)

        blocks = mp.get(idx, [])
        blk_norm = []
        for b in blocks:
            bb = b["bbox"]
            blk_norm.append({
                "type": b["type"],
                "index": b.get("index"),
                "level": b.get("level"),
                "bbox_norm": bb,
                "bbox_px": [bb[0] * pil.width, bb[1] * pil.height,
                            bb[2] * pil.width, bb[3] * pil.height],
                "text": block_text(b.get("content", [])),
            })

        def pack(items, channel):
            out = []
            for item in items:
                quad, (text, conf) = item
                xs = [float(p[0]) for p in quad]
                ys = [float(p[1]) for p in quad]
                box = [round(min(xs), 1), round(min(ys), 1),
                       round(max(xs), 1), round(max(ys), 1)]
                cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                contained = [b for b in blk_norm
                             if b["bbox_px"][0] <= cx <= b["bbox_px"][2]
                             and b["bbox_px"][1] <= cy <= b["bbox_px"][3]]
                pool = contained or blk_norm
                best, best_iou = None, 0.0
                for b in pool:
                    v = iou(box, b["bbox_px"])
                    if v > best_iou:
                        best_iou, best = v, b
                ok = bool(contained) or best_iou >= 0.08
                out.append({
                    "channel": channel,
                    "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad],
                    "bbox": box,
                    "text": text,
                    "conf": round(float(conf), 4),
                    "block_type": best["type"] if best and ok else None,
                    "block_index": best["index"] if best and ok else None,
                    "block_level": best.get("level") if best and ok else None,
                    "block_iou": round(best_iou, 3),
                })
            return out

        lines = pack(res, "ch") + pack(seal_res, "seal")
        lines.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
        doc["pages"].append({
            "page": pno,
            "page_idx": idx,
            "width": pil.width,
            "height": pil.height,
            "scan": f"exp_overnight/{slug}/{scan_name}" if save_scan else None,
            "render_sec": t_render,
            "ch_ocr_sec": t_ch,
            "seal_ocr_sec": t_seal,
            "line_count": len(lines),
            "char_count": sum(len(l["text"]) for l in lines),
            "lines": lines,
            "blocks": blk_norm,
        })
    pdf.close()

    out_path = out_dir / "full_ocr.json"
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return {
        "full_ocr": str(out_path),
        "pages": len(doc["pages"]),
        "lines": sum(p["line_count"] for p in doc["pages"]),
        "chars": sum(p["char_count"] for p in doc["pages"]),
        "load_sec": load_sec,
    }


def main() -> None:
    if len(sys.argv) < 4:
        raise SystemExit("usage: extract_full_ocr_batch.py <pdf_rel> <run_id> <out_dir> [--no-scan]")
    pdf_rel, run_id, out_dir = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    info = extract(pdf_rel, run_id, out_dir, save_scan="--no-scan" not in sys.argv[4:])
    print(json.dumps(info, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
