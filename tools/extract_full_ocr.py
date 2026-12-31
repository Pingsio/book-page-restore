"""从 MinerU 自带 OCR 模型体系抽取指定 PDF 的全量行级原始数据。

使用同一套本地 ONNX：
  - ch 主通道：PP-OCRv6 tiny_det + small_rec（det/sorted_boxes/merge_det_boxes/rotate_crop/CTC 全开）
  - seal 通道：PP-OCRv4 seal_det + small_rec（印章专用多边形检测全开）
并与 MinerU standard 全功能扫描的 middle_json 块级原生标签按几何对齐合并。
零新增模型、零后处理 AI。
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

PDF_REL = "摘译/摘译  外国哲学历史经济  1975第4期 (上海外国哲学历史经济著作编译组编) (z-lib.org).pdf"
RUN_ID = "G_zhaiyi1975_4_standard"
MODEL_DIR = Path(r"E:\F\_runtime\models\MinerU-4_models_onnx\OCR\paddleocr")
OUT = LAB / "exp_full_zhaiyi1975_4"
OUT.mkdir(parents=True, exist_ok=True)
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


def main() -> None:
    pdf_path = SOURCE_ROOT / PDF_REL
    sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    middle = json.loads((LAB / "runs" / RUN_ID / "unpacked" / "middle_json.json").read_text(encoding="utf-8"))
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

    doc = {
        "schema": "mineru-ocr-full-raw-v1",
        "pdf": PDF_REL,
        "sha256": sha,
        "dpi": DPI,
        "model_tier": "standard",
        "models": {
            "ch_det": str(MODEL_DIR / "ch_PP-OCRv6_tiny_det_infer.onnx"),
            "ch_rec": str(MODEL_DIR / "ch_PP-OCRv6_small_rec_infer.onnx"),
            "seal_det": str(MODEL_DIR / "seal_PP-OCRv4_det_infer.onnx"),
            "load_sec": load_sec,
            "mineru_middle_json": str(LAB / "runs" / RUN_ID / "unpacked" / "middle_json.json"),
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

        scan_name = f"zhaiyi1975_4_p{pno}.jpg"
        pil.save(OUT / scan_name, quality=90, optimize=True)

        blocks = mp.get(idx, [])
        blk_norm = []
        for b in blocks:
            bb = b["bbox"]
            blk_norm.append({
                "type": b["type"],
                "index": b.get("index"),
                "level": b.get("level"),
                "bbox_norm": bb,
                "bbox_px": [bb[0] * pil.width, bb[1] * pil.height, bb[2] * pil.width, bb[3] * pil.height],
                "text": block_text(b.get("content", [])),
            })

        def pack(items, channel):
            out = []
            for item in items:
                quad, (text, conf) = item
                xs = [float(p[0]) for p in quad]
                ys = [float(p[1]) for p in quad]
                box = [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)]
                cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                # 与 MinerU middle_json 原生块标签对齐：优先行中心落入块框，再按重叠面积回退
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
        rec = {
            "page": pno,
            "page_idx": idx,
            "width": pil.width,
            "height": pil.height,
            "scan": f"exp_full_zhaiyi1975_4/{scan_name}",
            "render_sec": t_render,
            "ch_ocr_sec": t_ch,
            "seal_ocr_sec": t_seal,
            "line_count": len(lines),
            "char_count": sum(len(l["text"]) for l in lines),
            "lines": lines,
            "blocks": blk_norm,
        }
        doc["pages"].append(rec)
        print(f"p{pno:2d} ch={len(res):3d} seal={len(seal_res):2d} blocks={len(blocks):2d} "
              f"chars={rec['char_count']:4d} render={t_render:.2f}s ch={t_ch:.2f}s seal={t_seal:.2f}s", flush=True)
    pdf.close()

    (OUT / "full_ocr.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print("DONE", len(doc["pages"]), "load_sec", load_sec)


if __name__ == "__main__":
    main()
