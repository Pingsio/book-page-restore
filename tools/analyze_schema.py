"""从 MinerU middle_json 提取页级预分类信号与块级统计（独立规则，不依赖旧工作区）。"""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402


def flatten_content(obj) -> list[str]:
    out: list[str] = []
    if obj is None:
        return out
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        if "content" in obj:
            return flatten_content(obj["content"])
        if "text" in obj:
            return flatten_content(obj["text"])
        return out
    if isinstance(obj, list):
        for x in obj:
            out.extend(flatten_content(x))
    return out


def block_text(b: dict) -> str:
    return "".join(flatten_content(b.get("content")))


def bbox_of(b: dict) -> list[float] | None:
    bb = b.get("bbox")
    if isinstance(bb, list) and len(bb) == 4:
        try:
            return [float(x) for x in bb]
        except (TypeError, ValueError):
            return None
    return None


def column_signal(blocks: list[dict]) -> dict:
    """用正文 text 块 bbox 的水平分布检测单栏/双栏信号。"""
    centers, spans = [], []
    for b in blocks:
        if b.get("type") != "text":
            continue
        bb = bbox_of(b)
        if not bb:
            continue
        x0, _, x1, _ = bb
        w = x1 - x0
        if w <= 0.02 or not block_text(b).strip():
            continue
        centers.append((x0 + x1) / 2)
        spans.append(w)
    if len(centers) < 4:
        return {"text_blocks_geom": len(centers), "col_split": None, "left_n": 0, "right_n": 0,
                "mid_n": 0, "mean_span": round(sum(spans) / len(spans), 3) if spans else 0}
    left = sum(1 for c in centers if c < 0.47)
    right = sum(1 for c in centers if c > 0.53)
    mid = sum(1 for c in centers if 0.47 <= c <= 0.53)
    # 窄块占比：双栏正文每块宽约 0.40-0.46，单栏约 0.80-0.90
    narrow = sum(1 for w in spans if w < 0.56)
    return {
        "text_blocks_geom": len(centers),
        "left_n": left, "right_n": right, "mid_n": mid,
        "narrow_span_ratio": round(narrow / len(spans), 3),
        "mean_span": round(sum(spans) / len(spans), 3),
        "col_split": (left >= 3 and right >= 3 and narrow / len(spans) >= 0.65),
    }


def page_features(d: dict, page_idx: int) -> dict:
    pages = d["pages"]
    by_idx = {p["page_idx"]: p for p in pages}
    pg = by_idx.get(page_idx)
    if pg is None:
        return {"page_idx": page_idx, "missing": True}
    blocks = pg.get("blocks", [])
    types = collections.Counter(b.get("type", "?") for b in blocks)
    body = [b for b in blocks if b.get("type") not in ("header", "footer", "page_number")]
    body_chars = sum(len(block_text(b)) for b in body)
    all_chars = sum(len(block_text(b)) for b in blocks)
    image_assets = len([b for b in blocks if b.get("type") in ("image", "table", "equation")])
    cs = column_signal(blocks)
    bboxes = [bbox_of(b) for b in blocks]
    bboxes = [b for b in bboxes if b]
    area = None
    if bboxes:
        x0 = min(b[0] for b in bboxes); y0 = min(b[1] for b in bboxes)
        x1 = max(b[2] for b in bboxes); y1 = max(b[3] for b in bboxes)
        area = round((x1 - x0) * (y1 - y0), 3)
    return {
        "page_idx": page_idx,
        "pdf_page_1based": page_idx + 1,
        "block_count": len(blocks),
        "type_counts": dict(types),
        "body_chars": body_chars,
        "all_chars": all_chars,
        "body_blocks": len(body),
        "image_assets": image_assets,
        "bbox_area": area,
        "has_doc_title": types.get("doc_title", 0) > 0,
        "has_paragraph_title": types.get("paragraph_title", 0) > 0,
        "has_index": types.get("index", 0) > 0,
        "has_image": types.get("image", 0) > 0,
        "has_table": types.get("table", 0) > 0,
        "has_equation": types.get("equation", 0) > 0 or types.get("equation_inline", 0) > 0,
        "sample_text": " ".join(block_text(b).strip().replace("\n", " ") for b in body[:3])[:120],
        **cs,
    }


def main() -> int:
    out_json = LAB / "analysis" / "page_features.json"
    out_csv = LAB / "analysis" / "page_features.csv"
    rows = []
    for mj in sorted((LAB / "runs").glob("*/unpacked/middle_json.json")):
        rid = mj.parent.parent.name
        d = json.loads(mj.read_text(encoding="utf-8"))
        lay = d.get("extensions", {}).get("docvortex_layout", {}).get("pages", [])
        size_by_idx = {p["page_idx"]: (p.get("width_pt"), p.get("height_pt")) for p in lay}
        for p in d["pages"]:
            f = page_features(d, p["page_idx"])
            f["run_id"] = rid
            w, h = size_by_idx.get(p["page_idx"], (None, None))
            f["width_pt"], f["height_pt"] = w, h
            rows.append(f)
    rows.sort(key=lambda r: (r["run_id"], r["page_idx"]))
    out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    cols = ["run_id", "page_idx", "pdf_page_1based", "width_pt", "height_pt", "block_count",
            "body_chars", "all_chars", "body_blocks", "image_assets", "bbox_area",
            "has_doc_title", "has_paragraph_title", "has_index", "has_image", "has_table",
            "has_equation", "text_blocks_geom", "left_n", "right_n", "mid_n",
            "narrow_span_ratio", "mean_span", "col_split", "type_counts", "sample_text"]
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            rr = dict(r); rr["type_counts"] = json.dumps(r.get("type_counts", {}), ensure_ascii=False)
            w.writerow(rr)
    print("FEATURES", len(rows), "pages ->", out_csv)
    all_types = collections.Counter()
    for r in rows:
        all_types.update(r.get("type_counts", {}))
    print("BLOCK TYPES:", dict(all_types.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
