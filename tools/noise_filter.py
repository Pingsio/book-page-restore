"""识别并剔除页面中的「装饰性/重复性」噪声块（印章、竖排版权、页眉刊名、页码等）。

只依赖 MinerU middle_json 的块类型、归一化 bbox 与文本，不依赖书-specific 规则。
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from analyze_schema import block_text, bbox_of  # noqa: E402
from lab_common import LAB  # noqa: E402

CONTENT_TYPES = {"image", "table", "equation", "equation_inline", "chart", "code",
                 "index", "doc_title", "aside_text", "paragraph_title", "header",
                 "footer", "page_number", "page_footnote"}
DECOR_TYPES = {"aside_text", "doc_title", "header", "footer", "page_number", "page_footnote"}


def area(bb: list[float]) -> float:
    return max(0.0, bb[2] - bb[0]) * max(0.0, bb[3] - bb[1])


def center(bb: list[float]) -> tuple[float, float]:
    return ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)


def near(a: list[float], b: list[float], tol: float = 0.035) -> bool:
    ca, cb = center(a), center(b)
    return abs(ca[0] - cb[0]) <= tol and abs(ca[1] - cb[1]) <= tol and \
        abs((a[2] - a[0]) - (b[2] - b[0])) <= tol * 2 and \
        abs((a[3] - a[1]) - (b[3] - b[1])) <= tol * 2


def is_edge_noise(b: dict, bb: list[float]) -> bool:
    """边缘小面积块：角落印章、页边竖排版权、页脚页码等。"""
    a = area(bb)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    txt = block_text(b).strip()
    if len(txt) > 40:
        return False
    left_edge = bb[2] <= 0.11 and w <= 0.12
    right_edge = bb[0] >= 0.89 and w <= 0.12
    bottom_edge = bb[1] >= 0.88 and h <= 0.12
    top_edge = bb[3] <= 0.12 and h <= 0.10
    # 角落或极细边条，且面积很小
    return bool((left_edge or right_edge or bottom_edge or top_edge) and a <= 0.025)


def is_tiny_blob(b: dict, bb: list[float]) -> bool:
    """正文区内的小方块/圆点伪图像：扫描墨点、印刷圆圈、装饰符号。

    面积 < 0.01 且接近正方形且无文本；细长的行内公式（宽高比 >> 2.2）不误删。
    """
    if b.get("type") not in ("image", "table"):
        return False
    if block_text(b).strip():
        return False
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    if w <= 0 or h <= 0:
        return False
    ratio = w / h
    return area(bb) < 0.010 and 0.45 <= ratio <= 2.2


def recurring_clusters(run_blocks: list[tuple[int, dict, list[float]]], min_pages: int):
    """跨页同位置重复块聚类：返回 {(type, cluster_id): set(page_idx)}。"""
    clusters: list[dict] = []
    for pidx, b, bb in run_blocks:
        t = b.get("type", "?")
        txt = block_text(b).strip()
        if len(txt) > 60:
            continue
        placed = False
        for cl in clusters:
            if cl["type"] == t and near(cl["rep_bbox"], bb):
                cl["pages"].add(pidx)
                cl["texts"].append(txt)
                placed = True
                break
        if not placed:
            clusters.append({"type": t, "rep_bbox": bb, "pages": {pidx}, "texts": [txt]})
    return {i: cl for i, cl in enumerate(clusters) if len(cl["pages"]) >= min_pages}


def analyze_run(run_id: str) -> dict:
    d = json.loads((LAB / "runs" / run_id / "unpacked" / "middle_json.json").read_text(encoding="utf-8"))
    all_blocks = []
    by_page = collections.defaultdict(list)
    for pg in d["pages"]:
        for b in pg.get("blocks", []):
            bb = bbox_of(b)
            if not bb:
                continue
            all_blocks.append((pg["page_idx"], b, bb))
            by_page[pg["page_idx"]].append((b, bb))
    npages = len(d["pages"])
    min_pages = max(3, int(round(npages * 0.12)))
    rec = recurring_clusters(all_blocks, min_pages)

    # 建立 (page_idx, type, bbox) -> cluster_id 映射
    rec_map = {}
    for cid, cl in rec.items():
        for pidx, b, bb in all_blocks:
            if pidx in cl["pages"] and b.get("type") == cl["type"] and near(cl["rep_bbox"], bb):
                rec_map[(pidx, b.get("type"), tuple(bb))] = cid

    # 小方块噪点：同书内此类「近方形小空图像」系统性出现 >=5 次，
    # 说明是扫描墨点/印刷圆圈而非偶发小插图（朝霞 p21/p23 仅 2 次，保留）。
    blob_cands = [(pidx, b, bb) for pidx, b, bb in all_blocks if is_tiny_blob(b, bb)]
    systematic_blobs = len(blob_cands) >= 5

    noise_by_page = collections.defaultdict(list)
    kept_by_page = collections.defaultdict(list)
    for pidx, items in by_page.items():
        for b, bb in items:
            cid = rec_map.get((pidx, b.get("type"), tuple(bb)))
            edge = is_edge_noise(b, bb)
            blob = systematic_blobs and is_tiny_blob(b, bb)
            reason = "recurring" if cid is not None else ("edge" if edge else ("tiny_blob" if blob else None))
            if reason:
                noise_by_page[pidx].append({
                    "type": b.get("type"), "bbox": [round(x, 3) for x in bb],
                    "area": round(area(bb), 4), "text": block_text(b).strip()[:60],
                    "reason": reason, "cluster": cid,
                })
            else:
                kept_by_page[pidx].append(b)
    return {
        "run_id": run_id, "pages": npages, "min_pages": min_pages,
        "recurring": {str(k): {"type": v["type"], "bbox": [round(x, 3) for x in v["rep_bbox"]],
                               "pages": len(v["pages"]),
                               "top_text": collections.Counter(v["texts"]).most_common(2)}
                      for k, v in rec.items()},
        "noise_by_page": dict(noise_by_page),
        "kept_types_by_page": {p: dict(collections.Counter(b.get("type") for b in bs))
                               for p, bs in kept_by_page.items()},
    }


def signals_from_types(tc: collections.Counter) -> dict:
    return {
        "has_image": tc.get("image", 0) > 0,
        "has_table": tc.get("table", 0) > 0,
        "has_equation": tc.get("equation", 0) > 0 or tc.get("equation_inline", 0) > 0,
        "has_index": tc.get("index", 0) > 0,
        "has_doc_title": tc.get("doc_title", 0) > 0,
        "has_aside_text": tc.get("aside_text", 0) > 0,
        "has_chart": tc.get("chart", 0) > 0,
        "has_code": tc.get("code", 0) > 0,
    }


def main():
    runs = sorted(p.parent.parent.name for p in (LAB / "runs").glob("*/unpacked/middle_json.json"))
    out = {}
    for rid in runs:
        out[rid] = analyze_run(rid)
        r = out[rid]
        noise_n = sum(len(v) for v in r["noise_by_page"].values())
        kept_n = sum(sum(v.values()) for v in r["kept_types_by_page"].values())
        total_n = kept_n + noise_n
        print(f"{rid:22s} pages={r['pages']:3d} noise={noise_n:4d}/{total_n:4d} "
              f"recurring_clusters={len(r['recurring'])}")
        for cid, cl in sorted(r["recurring"].items(), key=lambda kv: -kv[1]["pages"])[:8]:
            print(f"    [{cid:>2s}] {cl['type']:16s} {cl['pages']:3d}p bbox={cl['bbox']} txt={cl['top_text']}")
    (LAB / "analysis" / "noise_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SAVED noise_report.json")


if __name__ == "__main__":
    main()
