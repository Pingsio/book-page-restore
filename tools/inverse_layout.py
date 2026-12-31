"""从全册扫描几何逆向标定原书排版规则，并正向校验占位、反查 OCR 异常。

原理：扫描件带倾斜、水平漂移与缩放误差，单页坐标不能当版式标准；
但同一册书的字格、行距、天头、页码、标题间距在数百页上恒定，
按分布做稳健统计即可逆向还原原书的生成规则。
本模块只做统计与确定性规则，不引入任何新模型、不逐页自适应。
"""
from __future__ import annotations

import collections
import json
import re
import statistics as st
from pathlib import Path

SCALE = 0.218  # 视图尺度：3604×5294 → 786×1154（与 10 页基线同尺度）


def _q(vals: list[float], p: float) -> float:
    """线性插值分位数，避免 statistics.quantiles 的样本数限制。"""
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(len(s) - 1, int(k) + 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


PAGE_NO_FMT = re.compile(r"^[·.、，,\s\[\]（）()]*\d{1,4}[·.、，,\s\[\]（）()]*$")

# 行级 PP-OCR 可能漏检，MinerU 原生 middle_json 块才是全量结构真值。
# 仅对「可对应单行」的文本类块做确定性补行，排除图像/表格/公式/页脚等有专门建模路径的块。
RECONCILE_BLOCK_TYPES = frozenset({
    "page_number", "text", "doc_title", "paragraph_title", "page_footnote", "index", "header",
})


def reconcile_block_lines(pages: list[dict]) -> list[dict]:
    """块级 ↔ 行级单次归一：把行级漏检的原生文本块补成可溯源行，幂等。

    行级是 PP-OCR 检测结果，原生块是 MinerU middle_json 全量结构；两层并不等价。
    以前只看行级，页码行漏检时整页被误判 back-matter、走小字号挤排兜底。
    归一后所有标定、页类、页码、守恒共用同一份数据，杜绝各层各自兜底造成的不一致。
    补行带 origin='block'、quad 为块框矩形、conf=None，可一键高亮回原扫描位置。
    """
    for p in pages:
        covered = {(l.get("block_type"), l.get("block_index"))
                   for l in p["lines"] if l.get("channel") == "ch"}
        added = []
        for b in p["blocks"]:
            if b.get("type") not in RECONCILE_BLOCK_TYPES:
                continue
            key = (b.get("type"), b.get("index"))
            if key in covered or not str(b.get("text") or "").strip():
                continue
            x0, y0, x1, y1 = [float(v) for v in b["bbox_px"]]
            added.append({
                "channel": "ch",
                "quad": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
                "bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                "text": str(b["text"]),
                "conf": None,
                "block_type": b.get("type"),
                "block_index": b.get("index"),
                "block_level": b.get("level"),
                "block_iou": None,
                "origin": "block",
            })
        if added:
            p["lines"].extend(added)
            p["lines"].sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
    return pages


def reconciled_lines(p: dict) -> list[dict]:
    return [l for l in p["lines"] if l.get("origin") == "block"]


def is_page_number_line(p: dict, l: dict, rule: dict) -> bool:
    """全书统一页码识别：原生标签 + 全册标定的页码带/格式/外侧位置三通道。

    MinerU 偶尔把页码误标成 text 块（本册第 7 页的「4」），
    也可能把表格百分比留在页码带内（第 111 页的「65%」）；
    因此标签、纯页码格式、页面左右外侧必须同时成立，防止假阳性。
    """
    if l.get("channel") != "ch" or not l.get("text"):
        return False
    if l.get("block_type") == "page_number":
        return True
    txt = l["text"].strip()
    if not PAGE_NO_FMT.match(txt):
        return False
    yc = (l["bbox"][1] + l["bbox"][3]) / 2
    xc = (l["bbox"][0] + l["bbox"][2]) / 2
    Wp, Hp = p["width"], p["height"]
    band = rule.get("pageno_band_ratio", 0.90) * Hp
    hmax = rule.get("pageno_h_med_scan", 150.0) * 1.8
    return (yc > band and (xc < 0.25 * Wp or xc > 0.75 * Wp)
            and (l["bbox"][3] - l["bbox"][1]) < hmax)


def _page_class(p: dict, rule: dict | None = None) -> str:
    """页面类型判定：正文页必须有页码行；封面/封底/元数据页不参与正文占位审计。"""
    bts = {b["type"] for b in p["blocks"]}
    if "code" in bts:
        return "metadata"
    if "index" in bts:
        return "toc"
    L = [l for l in p["lines"] if l.get("channel") == "ch" and l.get("text")]
    pn = [l for l in L if rule and is_page_number_line(p, l, rule)]
    body = [l for l in L if l.get("block_type") == "text" and l not in pn]
    if not pn:
        return "cover" if "image" in bts and not body else "back-matter"
    return "body"


def _block_buckets(p: dict) -> dict[tuple, list[dict]]:
    out: dict[tuple, list[dict]] = collections.defaultdict(list)
    for l in p["lines"]:
        if l["channel"] == "ch":
            out[(l["block_type"], l.get("block_index"))].append(l)
    return out


def _intra_gaps(bucket: list[dict], lo: float = 70.0, hi: float = 230.0) -> list[float]:
    """同块相邻行中心距：最可靠的原书行距观测（消除扫描倾斜对单点坐标的影响）。"""
    s = sorted(bucket, key=lambda x: x["bbox"][1])
    ys = [(l["bbox"][1] + l["bbox"][3]) / 2 for l in s]
    return [b - a for a, b in zip(ys, ys[1:]) if lo < b - a < hi]


def _cw(l: dict) -> float:
    t = l["text"]
    return (l["bbox"][2] - l["bbox"][0]) / len(t) if t else 0.0


def _two_means(vals: list[float]) -> tuple[float, float, set[int]]:
    """无先验 1D 2-means，返回 (低簇中心, 高簇中心, 低簇下标集合)。"""
    a, b = min(vals), max(vals)
    low: set[int] = set()
    for _ in range(60):
        low = {i for i, v in enumerate(vals) if abs(v - a) <= abs(v - b)}
        high = [v for i, v in enumerate(vals) if i not in low]
        new_a = st.median([vals[i] for i in low]) if low else a
        new_b = st.median(high) if high else b
        if abs(new_a - a) < 1e-6 and abs(new_b - b) < 1e-6:
            break
        a, b = new_a, new_b
    return a, b, low


def inverse_calibrate(pages: list[dict]) -> dict:
    """全册一次标定，输出原书规则与可验收的统计证据。"""
    reconcile_block_lines(pages)
    W, H = pages[0]["width"], pages[0]["height"]
    pw, ph = round(W * SCALE, 2), round(H * SCALE, 2)

    # ---------- 1. 版心宽度与页码带：先标定几何，供后续统一页类/页码识别 ----------
    long_widths = []
    pn_h_raw = []
    for p in pages:
        for l in p["lines"]:
            if (l["channel"] == "ch" and l["block_type"] == "text"
                    and len(l["text"]) >= 22 and (l["bbox"][2] - l["bbox"][0]) > 0.7 * p["width"]):
                long_widths.append(l["bbox"][2] - l["bbox"][0])
            if l["channel"] == "ch" and l["block_type"] == "page_number" and l["text"]:
                pn_h_raw.append(l["bbox"][3] - l["bbox"][1])
    frame_w_scan = round(_q(long_widths, 0.75), 2)
    frame_w = round(frame_w_scan * SCALE, 2)
    geo = {
        "pageno_band_ratio": 0.90,
        "pageno_h_med_scan": st.median(pn_h_raw) if pn_h_raw else 0.02 * H,
    }

    # ---------- 2. 正文档位：由页级字格宽无先验聚成两档 ----------
    profiles = []
    for p in pages:
        if _page_class(p, geo) != "body":
            continue
        L = [l for l in p["lines"] if l["channel"] == "ch"]
        B = [l for l in L if l["block_type"] == "text" and l["text"]
             and not is_page_number_line(p, l, geo)]
        if not B:
            continue
        cl = [_cw(l) for l in B
              if len(l["text"]) >= 22 and (l["bbox"][2] - l["bbox"][0]) > 0.7 * p["width"]]
        if len(cl) < 3:
            continue
        buckets = _block_buckets(p)
        gs = [g for k, b in buckets.items() if k[0] == "text" for g in _intra_gaps(b)]
        if not gs:
            continue
        profiles.append({"page": p["page"], "cw": st.median(cl), "gap": st.median(gs),
                         "lines": len(B)})

    cws = [x["cw"] for x in profiles]
    lo_c, hi_c, lo_idx = _two_means(cws)
    dense_prof = [profiles[i] for i in range(len(profiles)) if i in lo_idx]
    normal_prof = [profiles[i] for i in range(len(profiles)) if i not in lo_idx]

    def tier(prof: list[dict]) -> tuple[float, float, float, int]:
        cw_scan = round(_q([x["cw"] for x in prof], 0.75), 2)
        chars = max(1, round(frame_w_scan / cw_scan))
        font = round(frame_w / chars, 2)
        # 取同块相邻行中心距的 25 分位作真实 baseline 间距，排除跨块/段间大间距
        lh = round(_q([x["gap"] for x in prof], 0.25) * SCALE, 2)
        return cw_scan, chars, font, lh

    d_cw, d_chars, d_font, d_lh = tier(dense_prof)
    n_cw, n_chars, n_font, n_lh = tier(normal_prof)

    # ---------- 3. 小字档（出处 / 落款 / 脚注） ----------
    small_txt = re.compile(r"摘译自|摘译|译组|翻译|整理|讲话|电\)|电）|评论员|季刊|月刊|周刊|时报|《[^》]{1,30}》\s*[)）]|译\s*[)）]")
    small_open = re.compile(r"^\s*[（(\[〔【]")
    small_cws, fn_intra, note_intra = [], [], []
    for p in pages:
        buckets = _block_buckets(p)
        for k, bl in buckets.items():
            if k[0] == "page_footnote":
                fn_intra += _intra_gaps(bl, 60, 200)
                continue
            if k[0] != "text" or not bl:
                continue
            txt = " ".join(l["text"] for l in bl)
            if (small_open.match(bl[0]["text"]) or txt.rstrip().endswith((")", "）", "]", "〕", "】"))) \
                    and small_txt.search(txt) and not re.search(r"[。！？]", txt) and len(bl) <= 4:
                small_cws += [_cw(l) for l in bl if len(l["text"]) >= 4]
                note_intra += _intra_gaps(bl, 80, 180)
        for l in p["lines"]:
            if l["channel"] == "ch" and l["block_type"] == "page_footnote" and len(l["text"]) >= 8:
                small_cws.append(_cw(l))
    small_cw_scan = round(st.median(small_cws), 2) if small_cws else round(d_cw, 2)
    small_chars = max(1, round(frame_w_scan / small_cw_scan))
    small_font = round(frame_w / small_chars, 2)
    fallback_lh = round(n_lh * small_cw_scan / n_cw, 2)
    fn_lh = round(_q(fn_intra, 0.25) * SCALE, 2) if fn_intra else fallback_lh
    note_lh = round(_q(note_intra, 0.25) * SCALE, 2) if note_intra else fn_lh

    # ---------- 4. 天头、页码、两级标题、缩进 ----------
    plain_tops, doc_title_tops, doc_title_h, doc_title_to_body = [], [], [], []
    pt_h_ratios, pt_center_prev, pt_center_next, pt_width_em, pt_cw_ratios = [], [], [], [], []
    pn_y0, pn_y1 = [], []
    side_votes = collections.Counter()
    toc_gaps, fn_gaps = [], []
    indent_ratios, note_indents = [], []
    idx_cws, tbl_cws, hdr_cws, back_cws, fn_cws = [], [], [], [], []

    for p in pages:
        Wp, Hp = p["width"], p["height"]
        cls = _page_class(p, geo)
        L = [l for l in p["lines"] if l["channel"] == "ch" and l["text"]]
        PN = [l for l in L if is_page_number_line(p, l, geo)]
        for pn in PN:
            pn_y0.append(pn["bbox"][1])
            pn_y1.append(pn["bbox"][3])
            side_votes[(p["page"] % 2, pn["bbox"][0] < Wp / 2)] += 1
        L = [l for l in L if l not in PN]
        if cls == "metadata":
            continue
        if cls == "back-matter":
            back_cws += [_cw(l) for l in L if len(l["text"]) >= 3]
            continue
        B = [l for l in L if l["block_type"] == "text"]
        DT = [l for l in L if l["block_type"] == "doc_title" and re.search(r"[\u4e00-\u9fff]", l["text"])]
        PT = [l for l in L if l["block_type"] == "paragraph_title" and re.search(r"[\u4e00-\u9fff]", l["text"])]
        if not B:
            continue
        base_x = st.median(sorted(l["bbox"][0] for l in B)[:max(3, len(B) // 2)])
        b0 = min(l["bbox"][1] for l in B)
        b1 = max(l["bbox"][3] for l in B)
        # 大标题页（文章起始页）：标题顶位置与标题→下一行的间距，全书统计
        if DT:
            t0 = min(t["bbox"][1] for t in DT)
            t1 = max(t["bbox"][3] for t in DT)
            doc_title_tops.append(t0)
            doc_title_h.append(t1 - t0)
            if b0 > t1:
                doc_title_to_body.append(b0 - t1)
        elif cls == "body" and b0 < 0.35 * Hp:
            # 普通正文页天头：严格排除含大标题的页，避免两种起始规则互相污染
            plain_tops.append(b0)
        # 文中标题：与同页正文同字号加粗，上下各留一整行空白
        if PT and cls == "body":
            long_B = [l for l in B if len(l["text"]) >= 18 and (l["bbox"][2] - l["bbox"][0]) > 0.7 * Wp]
            bc = st.median([_cw(l) for l in long_B]) if long_B else n_cw
            bh = st.median([l["bbox"][3] - l["bbox"][1] for l in long_B]) if long_B else n_cw
            ordered = sorted(L, key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2)
            for t in PT:
                tyc = (t["bbox"][1] + t["bbox"][3]) / 2
                pt_h_ratios.append((t["bbox"][3] - t["bbox"][1]) / bh)
                prev = [l for l in ordered if l["block_type"] == "text" and (l["bbox"][1] + l["bbox"][3]) / 2 < tyc]
                nxt = [l for l in ordered if l["block_type"] == "text" and (l["bbox"][1] + l["bbox"][3]) / 2 > tyc]
                if prev:
                    pt_center_prev.append((tyc - (prev[-1]["bbox"][1] + prev[-1]["bbox"][3]) / 2) * SCALE)
                if nxt:
                    pt_center_next.append(((nxt[0]["bbox"][1] + nxt[0]["bbox"][3]) / 2 - tyc) * SCALE)
                if len(t["text"]) <= 8 and bc > 0:
                    pt_width_em.append((t["bbox"][2] - t["bbox"][0]) / bc)
                    pt_cw_ratios.append(_cw(t) / bc)
        if cls == "toc":
            iys = sorted((l["bbox"][1] + l["bbox"][3]) / 2 for l in L if l["block_type"] == "index")
            toc_gaps += [b - a for a, b in zip(iys, iys[1:]) if 60 < b - a < 240]
        for l in L:
            c = _cw(l)
            if c <= 0:
                continue
            if l["block_type"] == "index" and len(l["text"]) >= 10:
                idx_cws.append(c)
            elif l["block_type"] == "page_footnote" and len(l["text"]) >= 8:
                fn_cws.append(c)
            elif l["block_type"] == "table" and len(l["text"]) >= 3 and (l["bbox"][2] - l["bbox"][0]) < 0.8 * Wp:
                tbl_cws.append(c)
            elif l["block_type"] == "header" and len(l["text"]) >= 2:
                hdr_cws.append(c)
        fn_L = [l for l in L if l["block_type"] == "page_footnote"]
        if fn_L:
            fn_gaps.append(min(l["bbox"][1] for l in fn_L) - b1)
        # 段首缩进（相对本页左基线），排除扫描整体漂移与右侧小字块
        for l in B:
            if len(l["text"]) < 18:
                continue
            dx = l["bbox"][0] - base_x
            if 0.8 * n_cw < dx < 3.0 * n_cw:
                indent_ratios.append(dx / n_cw)
        buckets = _block_buckets(p)
        for k, bl in buckets.items():
            if k[0] != "text" or not bl:
                continue
            txt = " ".join(x["text"] for x in bl)
            if (small_open.match(bl[0]["text"]) or txt.rstrip().endswith((")", "）", "]", "〕", "】"))) \
                    and small_txt.search(txt) and not re.search(r"[。！？]", txt) and len(bl) <= 4:
                note_indents.append((bl[0]["bbox"][0] - base_x) / small_cw_scan)

    frame_top = round(st.median(plain_tops) * SCALE, 2)
    pageno_top = round(st.median(pn_y0) * SCALE, 2)
    pageno_bottom = round(ph - st.median(pn_y1) * SCALE, 2)
    # 原书两级标题规则：
    # 一级（doc_title）：文章起始页固定下沉至 title_top，字号大于正文；
    # 二级（paragraph_title）：与正文同字号、仅加粗居中，上下各空一整行。
    title_gap_top = 0.0
    title_top = round(st.median(doc_title_tops) * SCALE, 2) if doc_title_tops else frame_top
    title_font = round(st.median(doc_title_h) * SCALE, 2) if doc_title_h else round(n_font * 1.35, 2)
    title_gap_bottom = round(st.median(doc_title_to_body) * SCALE, 2) if doc_title_to_body else 40.0
    pt_blank = round(st.median(pt_center_prev + pt_center_next) - n_lh, 2) if (pt_center_prev or pt_center_next) else n_lh
    pt_min_width_em = round(st.median(pt_width_em), 2) if pt_width_em else 6.0
    indent_em = round(st.median(indent_ratios), 2) if indent_ratios else 2.0
    note_indent_em = round(st.median(note_indents), 1) if note_indents else 9.5

    def px_from_cw(samples: list[float], default: float) -> float:
        if not samples:
            return default
        c = st.median(samples)
        return round(frame_w / max(1, round(frame_w_scan / c)), 2)

    rule = {
        "scale": SCALE,
        # 版心与页面
        "frame_width_px": frame_w,
        "frame_width_scan_px": frame_w_scan,
        "frame_left_px": round((pw - frame_w) / 2, 2),
        "frame_right_px": round((pw - frame_w) / 2, 2),
        "frame_top_px": frame_top,
        "frame_top_scan_px": round(st.median(plain_tops), 1),
        "frame_bottom_px": round(ph - pageno_top, 2),
        "paper_width_px": pw,
        "paper_height_px": ph,
        "pageno_top_px": pageno_top,
        "pageno_bottom_px": pageno_bottom,
        "pageno_band_ratio": geo["pageno_band_ratio"],
        "pageno_h_med_scan": geo["pageno_h_med_scan"],
        "safe_content_px": round(pageno_top - frame_top, 2),
        # 常规档
        "char_w_px": n_cw,
        "chars_per_line_med": n_chars,
        "font_px": n_font,
        "line_height_px": n_lh,
        "line_gap_px": round(n_lh / SCALE, 1),
        "normal_cw_scan_px": n_cw,
        "normal_chars_per_line": n_chars,
        "normal_font_px": n_font,
        "normal_line_height_px": n_lh,
        # 密排档
        "dense_cw_scan_px": d_cw,
        "dense_chars_per_line": d_chars,
        "dense_font_px": d_font,
        "dense_line_height_px": d_lh,
        "dense_ratio": round(d_cw / n_cw, 3),
        "dense_threshold": round((n_cw + d_cw) / 2, 2),
        "dense_pages": [x["page"] for x in dense_prof],
        # 小字档
        "small_cw_scan_px": small_cw_scan,
        "small_chars_per_line": small_chars,
        "small_font_px": small_font,
        "small_font_ratio": round(small_cw_scan / n_cw, 3),
        "small_line_height_px": fn_lh,
        "note_line_height_px": note_lh,
        "note_font_px": small_font,
        "note_font_ratio": round(small_cw_scan / n_cw, 3),
        "note_indent_em": note_indent_em,
        # 两级标题与缩进
        "title_font_px": title_font,
        "title_font_ratio": round(title_font / n_font, 3),
        "title_top_px": title_top,
        "title_sink_px": round(title_top - frame_top, 2),
        "title_gap_top_px": title_gap_top,
        "title_gap_bottom_px": title_gap_bottom,
        "paragraph_title_font_ratio": 1.0,
        "paragraph_title_blank_px": pt_blank,
        "paragraph_title_min_width_em": pt_min_width_em,
        "indent_px": round(indent_em * n_font, 2),
        "indent_em": indent_em,
        "para_gap_px": 0.0,
        # 渲染层字形倍率：原书印刷字墨迹高 ≈ 19.4px（字格 20.75，比值 0.933）；
        # 默认字体（霞鹜新致宋 @900）在 20.83px 字号下墨迹高 20px（比值 0.960），
        # 初版按 19.4/20 取 0.97；2026-12-31 用户逐页实测滑块默认定为 0.927（92.70%）。
        # 只缩放字形（font-size），字格步进/行高/版心/缩进/换行全部保持 px 固定不变。
        "glyph_scale": 0.927,
        # 附属块
        "footnote_font_px": px_from_cw(fn_cws, small_font),
        "footnote_font_ratio": round(px_from_cw(fn_cws, small_font) / n_font, 3),
        "footnote_gap_px": round(st.median(fn_gaps) * SCALE, 2) if fn_gaps else 20.0,
        "index_font_px": px_from_cw(idx_cws, n_font),
        "index_font_ratio": round(px_from_cw(idx_cws, n_font) / n_font, 3),
        "toc_line_height_px": round(st.median(toc_gaps) * SCALE, 2) if toc_gaps else n_lh,
        "table_font_px": px_from_cw(tbl_cws, round(small_font * 0.96, 2)),
        "table_font_ratio": round(px_from_cw(tbl_cws, round(small_font * 0.96, 2)) / n_font, 3),
        "header_font_ratio": round(px_from_cw(hdr_cws, n_font) / n_font, 3),
        "back_font_ratio": round(px_from_cw(back_cws, n_font) / n_font, 3),
        # 页码奇偶
        "pageno_even_pdf_left": bool(side_votes[(0, True)] > side_votes[(0, False)]),
        "pageno_odd_pdf_left": bool(side_votes[(1, True)] > side_votes[(1, False)]),
        "pageno_side_votes": {f"{k[0]}_{k[1]}": v for k, v in side_votes.items()},
        "col_count": 1,
        # 可验收证据
        "evidence": {
            "long_line_width_samples": len(long_widths),
            "long_line_width_quantiles": [round(_q(long_widths, q), 1) for q in (0.1, 0.5, 0.75, 0.9)],
            "page_profiles": len(profiles),
            "normal_pages": len(normal_prof),
            "dense_pages": len(dense_prof),
            "normal_cw_quantiles": [round(_q([x["cw"] for x in normal_prof], q), 2) for q in (0.1, 0.5, 0.75, 0.9)],
            "dense_cw_quantiles": [round(_q([x["cw"] for x in dense_prof], q), 2) for q in (0.1, 0.5, 0.75, 0.9)],
            "normal_gap_quantiles": [round(_q([x["gap"] for x in normal_prof], q), 1) for q in (0.1, 0.5, 0.9)],
            "dense_gap_quantiles": [round(_q([x["gap"] for x in dense_prof], q), 1) for q in (0.1, 0.5, 0.9)],
            "small_cw_samples": len(small_cws),
            "footnote_gap_samples": len(fn_intra),
            "note_gap_samples": len(note_intra),
            "plain_top_samples": len(plain_tops),
            "doc_title_samples": len(doc_title_tops),
            "doc_title_top_quantiles": [round(_q(doc_title_tops, q) * SCALE, 1)
                                        for q in (0.1, 0.5, 0.9)] if doc_title_tops else [],
            "doc_title_to_body_quantiles": [round(_q(doc_title_to_body, q) * SCALE, 1)
                                            for q in (0.1, 0.5, 0.9)] if doc_title_to_body else [],
            "paragraph_title_samples": len(pt_h_ratios),
            "paragraph_title_h_ratio_quantiles": [round(_q(pt_h_ratios, q), 2)
                                                  for q in (0.1, 0.5, 0.9)] if pt_h_ratios else [],
            "paragraph_title_cw_ratio_quantiles": [round(_q(pt_cw_ratios, q), 2)
                                                   for q in (0.1, 0.5, 0.9)] if pt_cw_ratios else [],
            "pageno_samples": len(pn_y0),
            "indent_samples": len(indent_ratios),
            "block_reconciled": {p["page"]: [l["text"] for l in reconciled_lines(p)]
                                 for p in pages if reconciled_lines(p)},
        },
    }
    return rule


def classify_tier(p: dict, rule: dict) -> str:
    """页级档位判定：整页统一，按满行字格宽到两档中心的最近距离（排除页码行）。"""
    B = [l for l in p["lines"]
         if l["channel"] == "ch" and l["block_type"] == "text" and l["text"]
         and not is_page_number_line(p, l, rule)]
    if not B:
        return "normal"
    cl = [_cw(l) for l in B
          if len(l["text"]) >= 18 and (l["bbox"][2] - l["bbox"][0]) > 0.65 * p["width"]]
    cw = st.median(cl) if cl else rule["char_w_px"]
    return "dense" if abs(cw - rule["dense_cw_scan_px"]) < abs(cw - rule["normal_cw_scan_px"]) else "normal"


def audit_layout(pages: list[dict], rule: dict, stats: list[dict]) -> dict:
    """正向占位校验：按统一规则排完后与原书页码顶比较，偏差反查 OCR 异常。"""
    usable = rule["safe_content_px"]
    rows = []
    for p, s in zip(pages, stats):
        cls = s["class"]
        gap = s.get("gap_to_pageno_px", round(usable - s.get("pred_height_px", 0.0), 1))
        fill = s.get("fill_ratio", round(s.get("pred_height_px", 0.0) / usable, 3)) if usable else 0.0
        reasons = []
        if cls == "body" and gap < 0:
            reasons.append("压页码/越内容区")
        elif cls == "body" and gap < 8:
            reasons.append("紧贴页码（8px 内），建议核对原页末行")
        if cls == "body" and fill < 0.62 and not s.get("natural_end"):
            reasons.append("正文异常稀疏，疑似漏行/漏OCR或插图页")
        if cls == "body" and s.get("tier") == "dense" and s.get("page_cw_ratio", 1) > rule["dense_threshold"] / rule["char_w_px"]:
            reasons.append("档位边界页，需核对OCR行切分")
        if cls == "body" and s.get("short_line_ratio", 0) > 0.45:
            reasons.append("短行/碎片行占比过高，疑似OCR误切")
        # 异常反查证据：把「排不顺」映射回可核对的原生 OCR 线索
        L = [l for l in p["lines"] if l["channel"] == "ch"]
        B = [l for l in L if l["block_type"] == "text" and l["text"]
             and not is_page_number_line(p, l, rule)]
        bt = collections.Counter(b["type"] for b in p["blocks"])
        last_chars = len(B[-1]["text"]) if B else 0
        src_end = any(re.search(r"摘译自|译组|翻译组|整理\)|整理）", l["text"])
                      for l in L if l["text"])
        sentence_end = bool(B and re.search(r"[。！？”」]$", B[-1]["text"].strip()))
        diag = ""
        if reasons:
            if "紧贴页码" in "".join(reasons):
                diag = "密排满页，末行距页码 <8px；核对末行 OCR 字数是否多切/误入噪声行"
            elif "压页码" in "".join(reasons):
                diag = "正文行数或附加块超出原书容量：核对是否 OCR 误拆行、标题占位过大或小字误判为正文"
            elif bt.get("image"):
                diag = "含原生图片/插图块：正文稀疏属原书插图页，非 OCR 漏行"
            elif bt.get("table"):
                diag = "含原生表格块：正文稀疏属原书表格页，非 OCR 漏行"
            elif src_end or (s.get("natural_end") and s.get("short_line_ratio", 0) < 0.2):
                diag = "含文章出处/落款或末行自然收束：文章结束页，下半页留白属原书正常"
            elif sentence_end and len(B) <= 12:
                diag = "末行以完整句末收束且正文 ≤12 行：疑为编后/文章结束页，可核对原扫描确认无漏行"
            else:
                diag = "正文稀疏且无结束信号：重点核对本页是否漏检 OCR 行、块类型错分或插图未建模"
        rows.append({
            "page": s["page"], "class": cls, "tier": s.get("tier"),
            "line_height_px": s.get("line_height_px"),
            "pred_height_px": s.get("pred_height_px"), "gap_to_pageno_px": gap,
            "fill_ratio": fill, "ocr_lines": s["ocr_lines"], "ocr_chars": s["ocr_chars"],
            "anomaly": reasons, "diagnosis": diag,
            "evidence": {
                "text_lines": len(B), "last_line_chars": last_chars,
                "blocks": dict(bt), "natural_end": s.get("natural_end"),
                "short_line_ratio": s.get("short_line_ratio"),
                "page_label": s.get("page_label"),
                "block_reconciled": [l["text"] for l in reconciled_lines(p)],
            },
        })
    body = [r for r in rows if r["class"] == "body"]
    fills = [r["fill_ratio"] for r in body]
    return {
        "rule": {k: v for k, v in rule.items() if k != "evidence"},
        "evidence": rule["evidence"],
        "summary": {
            "body_pages": len(body),
            "tier_normal": sum(1 for r in body if r["tier"] == "normal"),
            "tier_dense": sum(1 for r in body if r["tier"] == "dense"),
            "fill_quantiles": [round(_q(fills, q), 3) for q in (0.05, 0.25, 0.5, 0.75, 0.95)],
            "overflow_pages": [r["page"] for r in rows if "压页码/越内容区" in r["anomaly"]],
            "anomaly_pages": [r["page"] for r in rows if r["anomaly"]],
        },
        "pages": rows,
    }
