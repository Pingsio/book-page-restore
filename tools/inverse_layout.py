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

SCALE = 0.218  # 默认视图尺度（3604×5294 → 786×1154）；实际由 scale_for_pages() 按各册扫描宽度推导
VIEW_W = 786.0  # 视图纸面宽（view px），跨册恒定；SCALE = VIEW_W / 扫描宽
GLYPH_SCALE_DEFAULT = 0.927  # 渲染层字形倍率默认值（用户逐页对照定档，见 WORKLOG v9）


def scale_for_pages(pages: list[dict]) -> float:
    """按本册扫描页宽中位数推导视图尺度：同一册内扫描尺寸一致，跨册自适应。

    第二册扫描 3471×5097 与第一册 3604×5294 不同，写死 0.218 会系统性放大 4%。
    """
    return round(VIEW_W / st.median(p["width"] for p in pages), 6)


def set_scale(v: float) -> None:
    """设本进程的视图尺度（标定与渲染共用同一值，一次设置全局生效）。"""
    global SCALE
    SCALE = float(v)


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
        # 封面页（PDF 第 1 页，含刊头大图/主标题且无页码）：不再要求「无正文行」——
        # 封面本身就带署名行与出版社行（text 块），旧条件会把封面误降级为 back-matter。
        if p.get("page") == 1 and ("doc_title" in bts or "image" in bts):
            return "cover"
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


TOC_LEADER_RE = re.compile(r"[.．…⋯]+")
TOC_PAGE_END_RE = re.compile(r"[（(]\s*\d+\s*[）)]\s*$")


def toc_visual_rows(lines: list[dict]) -> list[list[dict]]:
    """目录碎片 → 视觉行：纵向重叠超过最小行高一半即同一排（容忍同行碎片 bbox 高矮不齐）。"""
    rows: list[list[dict]] = []
    for l in sorted(lines, key=lambda x: (x["bbox"][1] + x["bbox"][3]) / 2):
        for r in rows:
            y0 = min(x["bbox"][1] for x in r)
            y1 = max(x["bbox"][3] for x in r)
            lo, hi = max(y0, l["bbox"][1]), min(y1, l["bbox"][3])
            mh = min(y1 - y0, l["bbox"][3] - l["bbox"][1])
            if mh > 0 and hi - lo > 0.5 * mh:
                r.append(l)
                break
        else:
            rows.append([l])
    for r in rows:
        r.sort(key=lambda x: x["bbox"][0])
    rows.sort(key=lambda r: min(x["bbox"][1] for x in r))
    return rows


def toc_split_row(text: str) -> tuple[str, str]:
    """一级条目文字拆成（左段, 右段）：首个引导点串归左段，其后为作者/页码尾块；无尾块时右段为空。
    OCR 漏识引导点但行末带页码括号时，回退到页码括号前切分。"""
    for m in TOC_LEADER_RE.finditer(text):
        if m.start() > 0 and m.end() < len(text) and text[m.end():].strip():
            return text[:m.end()], text[m.end():]
        break
    m = TOC_PAGE_END_RE.search(text)
    if m and m.start() > 0:
        return text[:m.start()], text[m.start():]
    return text, ""


def _toc_is_label(t: str, x0: float, x1: float, frame_left: float, frame_w: float, cw: float) -> bool:
    """浮动标签候选（如「小资料」）：短字、无数字/引导点、贴版心左缘、窄。"""
    return (0 < len(t.strip()) <= 4 and not re.search(r"[\d.．…⋯]", t)
            and -1.2 * cw <= x0 - frame_left <= 1.2 * cw
            and x1 - frame_left <= 0.45 * frame_w)


def parse_toc(p: dict, frame_left: float, frame_w: float, cw: float) -> dict:
    """目录页结构解析（标定与渲染共用同一份确定性结果）。

    数据层只来自行级 OCR：视觉行成排 → 摘出浮动标签（小资料）与其盒装正文行 →
    其余行按相对版心左缘的缩进分一级条目 / 二级来源行；行内按引导点串拆左右两段。
    扫描坐标在此只参与分类（缩进行/标签），不决定版式位置。
    """
    lines = [l for l in p["lines"] if l.get("channel") == "ch" and l.get("block_type") == "index"]

    def mk_row(frags: list[dict]) -> dict:
        y0 = min(l["bbox"][1] for l in frags)
        y1 = max(l["bbox"][3] for l in frags)
        return {
            "frags": frags, "text": "".join(l["text"] for l in frags),
            "x0": min(l["bbox"][0] for l in frags), "x1": max(l["bbox"][2] for l in frags),
            "y0": y0, "y1": y1, "cy": (y0 + y1) / 2,
        }

    rows = [mk_row(r) for r in toc_visual_rows(lines)]
    # 标签候选可能已与邻行碎片并成一个视觉行（bbox 偏高），先按碎片摘出，稍后按是否离线判定
    labels, kept = [], []
    for r in rows:
        rest = []
        for l in r["frags"]:
            if _toc_is_label(l["text"], l["bbox"][0], l["bbox"][2], frame_left, frame_w, cw):
                labels.append(mk_row([l]))
            else:
                rest.append(l)
        if rest:
            kept.append(mk_row(rest))
    rows = kept

    cys = sorted(r["cy"] for r in rows)
    diffs = [b - a for a, b in zip(cys, cys[1:]) if b - a > 0.25 * cw]
    pitch = st.median(diffs) if diffs else cw

    # 标签判定：中心夹在相邻行中线之间（离线）；与某行同高（同一排碎片）则并回该行
    real_labels = []
    for lb in labels:
        nearest = min(rows, key=lambda r: abs(r["cy"] - lb["cy"]), default=None)
        d = abs(nearest["cy"] - lb["cy"]) if nearest is not None else None
        if d is not None and 0.25 * pitch <= d < 0.65 * pitch:
            real_labels.append(lb)
        elif nearest is not None:
            nearest.update(mk_row(sorted(nearest["frags"] + lb["frags"], key=lambda l: l["bbox"][0])))
        else:
            rows.append(lb)

    # 盒装块：标签 + 中心在 ±0.8 行距内的正文行
    boxes, flowing = [], []
    for lb in real_labels:
        members = sorted([r for r in rows if abs(r["cy"] - lb["cy"]) <= 0.8 * pitch],
                         key=lambda r: r["cy"])
        rows = [r for r in rows if r not in members]
        for k, r in enumerate(members):
            r["kind"] = "boxline"
            r["left"], r["right"] = toc_split_row(r["text"])
            r["wrap"] = k > 0 and (r["x0"] - members[0]["x0"]) > 0.5 * cw
            flowing.append(r)
        boxes.append({"type": "box", "label": lb, "rows": members,
                      "y": min(m["y0"] for m in members + [lb]) if members else lb["y0"]})

    for r in rows:
        if r["x0"] - frame_left > 2.2 * cw:
            r["kind"] = "source"
            r["left"], r["right"] = "", r["text"]
        else:
            r["kind"] = "entry"
            r["left"], r["right"] = toc_split_row(r["text"])
    rows.sort(key=lambda r: r["cy"])
    all_rows = sorted(rows + flowing, key=lambda r: r["cy"])
    units = [{"type": "row", "row": r, "y": r["y0"]} for r in rows] + boxes
    units.sort(key=lambda u: u["y"])
    # 组间距：相邻内容行中心距 ≥ 1.5 倍常规行距 → 新组（额外空一行）
    last_cy = None
    for u in units:
        head = u["rows"][0] if u["type"] == "box" else u["row"]
        tail = u["rows"][-1] if u["type"] == "box" else u["row"]
        u["gap_before"] = bool(last_cy is not None and head["cy"] - last_cy >= 1.5 * pitch)
        last_cy = tail["cy"]
    return {"units": units, "pitch": pitch, "rows": all_rows, "labels": real_labels}


def _toc_heavy_score(gray, l: dict) -> float | None:
    """目录题名粗重分数：墨迹二值化后 9×9 腐蚀存活墨量比（黑体粗字笔画宽，存活率高）。"""
    import numpy as np
    t = l["text"]
    m = TOC_LEADER_RE.search(t) or TOC_PAGE_END_RE.search(t)
    head = t[:m.start()] if m else t
    if len(head) < 2:
        return None
    x0, y0, x1, y1 = l["bbox"]
    cx1 = x0 + (x1 - x0) * len(head) / max(1, len(t))
    crop = gray[max(0, int(y0)):int(y1) + 1, max(0, int(x0)):int(cx1) + 1]
    if crop.size == 0:
        return None
    ink = crop < 150
    n = int(ink.sum())
    if n < 50:
        return None
    pad = 4
    core = ink.copy()
    for dy in range(-pad, pad + 1):
        for dx in range(-pad, pad + 1):
            core &= np.roll(np.roll(ink, dy, axis=0), dx, axis=1)
    core[:pad, :] = False
    core[-pad:, :] = False
    core[:, :pad] = False
    core[:, -pad:] = False
    return float(core.sum()) / n


def _header_label_style(gray, l: dict) -> dict:
    """由扫描墨迹判定 header 块（栏目/辑目标签）的版式类型（只分类不改字）：

    - box  : 文字四周 [0.4h,1.15h] 外带内存在连续深色带（花边框标签）→ 楷体花边框；
    - heavy: 字形笔画粗重（墨迹 3×3 腐蚀存活墨量比高）→ 黑体粗条；
    - kai  : 其余单行 CJK header → 楷体横题。
    """
    import numpy as np
    x0, y0, x1, y1 = [int(round(v)) for v in l["bbox"]]
    h = max(1, y1 - y0)
    w = max(1, x1 - x0)
    H, W = gray.shape
    m = gray[max(0, y0):min(H, y1 + 1), max(0, x0):min(W, x1 + 1)] < 140
    if m.size == 0 or int(m.sum()) < 20:
        return {"style": "kai", "box": False, "erode_ratio": 0.0}
    e = (m[1:-1, 1:-1] & m[:-2, 1:-1] & m[2:, 1:-1] & m[1:-1, :-2] & m[1:-1, 2:]
         & m[:-2, :-2] & m[:-2, 2:] & m[2:, :-2] & m[2:, 2:])
    er = float(e.sum()) / float(m.sum())
    # 花边框：四边外带里各存在一条深色覆盖率高的扫描线（菱形/圆圈连成的花边）
    pad = int(round(1.3 * h))
    ya, yb = max(0, y0 - pad), min(H, y1 + pad)
    xa, xb = max(0, x0 - pad), min(W, x1 + pad)
    sub = gray[ya:yb, xa:xb] < 140
    oy, ox = y0 - ya, x0 - xa
    top_r = slice(max(0, oy - int(1.15 * h)), max(0, oy - int(0.40 * h)))
    bot_r = slice(min(sub.shape[0], oy + (y1 - y0) + int(0.40 * h)),
                  min(sub.shape[0], oy + (y1 - y0) + int(1.15 * h)))
    lef_r = slice(max(0, ox - int(0.95 * h)), max(0, ox - int(0.35 * h)))
    rig_r = slice(min(sub.shape[1], ox + w + int(0.35 * h)),
                  min(sub.shape[1], ox + w + int(0.95 * h)))
    cx = slice(ox, ox + w + 1)
    cy = slice(oy, oy + (y1 - y0) + 1)
    def _mx(block):
        return float(block.any(axis=0).mean()) if block.size else 0.0
    def _my(block):
        return float(block.any(axis=1).mean()) if block.size else 0.0
    cov = {
        "top": _mx(sub[top_r, cx]),
        "bottom": _mx(sub[bot_r, cx]),
        "left": _my(sub[cy, lef_r]),
        "right": _my(sub[cy, rig_r]),
    }
    boxed = all(v >= 0.30 for v in cov.values())
    if boxed:
        style = "box"
    elif er >= 0.73:
        style = "heavy"
    else:
        style = "kai"
    return {"style": style, "box": boxed, "erode_ratio": round(er, 3),
            "border_cov": {k: round(v, 2) for k, v in cov.items()}}


# ---------- 封面（cover）要素分槽与扫描墨迹度量 ----------
def cover_slots(p: dict) -> dict:
    """封面页 ch 行按角色分槽（标定与渲染共用，保证两处看到同一组要素）：
    - mast 刊头大字：image 块内的行（本册「摘」「译」为原生 image 块）；无 image 块时退用页顶 40% 内的 1–2 字短行；
    - title 主标题：doc_title 块行（多行取最长一行，其余并入署名槽按中部行处理）；
    - aff 署名行：非刊头/标题行中 y 中心位于页上部（<0.68H）的行；
    - imp 出版社字标：y 中心位于页底（≥0.68H）的行。
    行级 seal 通道重复识别不进槽（仍按锚点保留）。"""
    blocks = sorted(p["blocks"], key=lambda b: (b["bbox_px"][1], b["bbox_px"][0]))
    L = [l for l in p["lines"] if l.get("channel") == "ch" and str(l.get("text", "")).strip()]
    by_blk: dict[tuple, list[dict]] = collections.defaultdict(list)
    for l in L:
        by_blk[(l["block_type"], l.get("block_index"))].append(l)
    H = p["height"]

    def ymid(l: dict) -> float:
        return (l["bbox"][1] + l["bbox"][3]) / 2.0

    mast: list[dict] = []
    for b in blocks:
        if b["type"] == "image":
            mast += by_blk.get(("image", b.get("index")), [])
    if not mast:
        mast = [l for l in L if len(l["text"].strip()) <= 2 and ymid(l) < 0.4 * H]
    mset = {id(l) for l in mast}
    title = [l for l in L if l["block_type"] == "doc_title" and id(l) not in mset
             and len(l["text"].strip()) >= 2]
    if len(title) > 1:
        main = max(title, key=lambda l: len(l["text"]))
        title = [main]
    tset = {id(l) for l in title}
    rest = [l for l in L if id(l) not in mset and id(l) not in tset]
    return {
        "mast": sorted(mast, key=lambda l: l["bbox"][0]),
        "title": sorted(title, key=ymid),
        "aff": sorted([l for l in rest if ymid(l) < 0.68 * H], key=ymid),
        "imp": sorted([l for l in rest if ymid(l) >= 0.68 * H], key=ymid),
    }


# 封面渲染所选字体的墨迹度量（Chrome 100px 字号实测，room: 系统 KaiTi / SimHei）：
# 「墨迹高 / 字号」「墨迹宽 / 字号」——用于把扫描墨迹尺寸换算成渲染字号，不含任何扫描位置信息
COVER_FONT_METRICS = {
    # h/w 比值为无描边纯字体墨迹比；*_stroke 为匹配原书印刷墨重叠加的描边宽（em），
    # 描边居中于字廓、令墨迹外接框各向扩出 stroke/2，故有效高/宽比 = r + stroke。
    "kai_mast_h": 0.88, "kai_mast_w": (0.88, 0.91), "kai_mast_stroke": 0.03,    # 楷体刊头「摘」「译」
    "hei_title_h": 0.98, "hei_title_w": 0.985, "hei_title_stroke": 0.02,        # 黑体主标题
    "kai_aff_h": 0.89, "kai_aff_w": 0.99, "kai_aff_stroke": 0.02,               # 楷体署名行（长楷：scaleX 压缩）
    "lxgw_imp_h": 0.875, "lxgw_imp_stroke": 0.03,  # 霞鹜文楷（内嵌）出版社字标：整行墨迹高比
    # KaiTi 数字实测（Chrome 100px 纯字体墨迹高/宽比）：汉字高宽比 0.89/0.99 不适用于数字，
    # 直接套用会把期号「2」字号压小约 20%、横压到 0.5（第二册封面教训）
    "kai_digit_h": 0.68, "kai_digit_gap": 0.627,
    "kai_digit_w": {"0": 0.42, "1": 0.21, "2": 0.41, "3": 0.40, "4": 0.47,
                    "5": 0.42, "6": 0.44, "7": 0.42, "8": 0.42, "9": 0.42},
}


def _ink_bbox_scan(gray, x0: float, y0: float, x1: float, y1: float,
                   thr: int = 150, min_row: int = 2):
    """灰度扫描裁剪区内的墨迹外接框（逐行至少 min_row 个墨点，剔除孤立扫描噪点）。"""
    import numpy as np
    H, W = gray.shape
    x0 = max(0, int(round(x0))); y0 = max(0, int(round(y0)))
    x1 = min(W, int(round(x1))); y1 = min(H, int(round(y1)))
    if x1 <= x0 or y1 <= y0:
        return None
    sub = gray[y0:y1, x0:x1] < thr
    rows = sub.sum(axis=1)
    ys = np.where(rows >= min_row)[0]
    xs = np.where(sub.any(axis=0))[0]
    if not len(ys) or not len(xs):
        return None
    return (x0 + int(xs[0]), y0 + int(ys[0]), x0 + int(xs[-1]) + 1, y0 + int(ys[-1]) + 1)


def _calibrate_cover(p: dict, gray, gs: float) -> dict:
    """封面页标定：从原扫描墨迹量出四要素（刊头/主标题/署名/出版社字标+横线）的
    墨迹高、墨迹宽、中心 y、字距与字标步进，再按所选字体墨迹比换算成渲染字号（含默认字形倍率）。
    版面锚点只取纸面中心与纸高（印刷模板），不跟随扫描横向漂移；字形缩放比 scaleX 仅用于
    使字体墨迹宽度与扫描墨迹宽度一致（楷体/黑体字形与原书长楷/粗黑略有出入）。"""
    import numpy as np
    slots = cover_slots(p)
    out: dict = {"cover_page": p["page"]}
    ev: dict = {"cover_page": p["page"]}
    M = COVER_FONT_METRICS

    def ink(l: dict, mx: float, my: float, thr: int = 150):
        x0, y0, x1, y1 = l["bbox"]
        bw, bh = x1 - x0, y1 - y0
        return _ink_bbox_scan(gray, x0 - mx * bw, y0 - my * bh, x1 + mx * bw, y1 + my * bh, thr)

    # 1) 刊头：各字墨迹框（同排共用基线）→ 墨迹带高、带中心、字心距、字形压缩比
    mbbs = [bb for bb in (ink(l, 0.15, 0.15) for l in slots["mast"]) if bb]
    if mbbs:
        mt = min(b[1] for b in mbbs); mbot = max(b[3] for b in mbbs)
        mh = round((mbot - mt) * SCALE, 2)
        mcy = round((mt + mbot) / 2 * SCALE, 2)
        mcx = sorted((b[0] + b[2]) / 2 for b in mbbs)
        mpitch = round(st.median([b - a for a, b in zip(mcx, mcx[1:])]) * SCALE, 2) if len(mcx) >= 2 else 0.0
        mfs = round(mh / ((M["kai_mast_h"] + M["kai_mast_stroke"]) * gs), 2)
        mw = round(st.median([b[2] - b[0] for b in mbbs]) * SCALE, 2)
        nat_w = (sum(M["kai_mast_w"]) / len(M["kai_mast_w"]) + M["kai_mast_stroke"]) * mfs * gs
        mk = round(mw / nat_w, 3) if nat_w else 1.0
        out.update({"cover_mast_font_px": mfs, "cover_mast_cy_px": mcy, "cover_mast_h_px": mh,
                    "cover_mast_pitch_px": mpitch, "cover_mast_k": mk})
        ev.update({"cover_mast_glyphs": len(mbbs), "cover_mast_ink_h_px": mh, "cover_mast_cy_px": mcy,
                   "cover_mast_pitch_px": mpitch, "cover_mast_ink_w_median_px": mw, "cover_mast_k": mk})

    # 2) 主标题（黑体）：整行墨迹高 / 宽，逐字等格步进 = 墨迹宽 / 字数
    if slots["title"]:
        tl = slots["title"][0]
        bb = ink(tl, 0.08, 0.30)
        if bb:
            tw = round((bb[2] - bb[0]) * SCALE, 2); th = round((bb[3] - bb[1]) * SCALE, 2)
            tcy = round((bb[1] + bb[3]) / 2 * SCALE, 2)
            n = len(tl["text"])
            tfs = round(th / ((M["hei_title_h"] + M["hei_title_stroke"]) * gs), 2)
            tadv = round(tw / n, 2)
            nat = (M["hei_title_w"] + M["hei_title_stroke"]) * n * tfs * gs
            out.update({"cover_title_font_px": tfs, "cover_title_cy_px": tcy, "cover_title_h_px": th,
                        "cover_title_adv_px": tadv, "cover_title_k": round(tw / nat, 3) if nat else 1.0})
            ev.update({"cover_title_chars": n, "cover_title_ink_w_px": tw, "cover_title_ink_h_px": th,
                       "cover_title_cy_px": tcy, "cover_title_adv_px": tadv, "cover_title_k": out["cover_title_k"]})

    # 3) 署名/题下各行（长楷）：逐行量墨迹高/宽、字号与 scaleX；多行时按各行实测
    #    相对中心距分布（同封面模板的纸面中心基准，不跟随扫描横向漂移）。单行册与旧标量口径一致
    aff_lines = []
    for al in slots["aff"]:
        bb = ink(al, 0.06, 0.10)
        if not bb:
            continue
        aw = round((bb[2] - bb[0]) * SCALE, 2); ah = round((bb[3] - bb[1]) * SCALE, 2)
        acy = round((bb[1] + bb[3]) / 2 * SCALE, 2)
        txt = al["text"].strip()
        n = len(al["text"])
        is_digit = bool(re.fullmatch(r"[0-9 ]+", txt))
        if is_digit:
            # 纯数字行：字号按数字墨迹高比换算，自然宽按逐字实测宽 + 间隔（含侧边距）求和
            afs = round(ah / ((M["kai_digit_h"] + M["kai_aff_stroke"]) * gs), 2)
            nd = sum(1 for c in txt if c.isdigit())
            nat = (sum(M["kai_digit_w"][c] for c in txt if c.isdigit())
                   + M["kai_digit_gap"] * (n - nd) + M["kai_aff_stroke"] * nd) * afs * gs
        else:
            afs = round(ah / ((M["kai_aff_h"] + M["kai_aff_stroke"]) * gs), 2)
            nat = (M["kai_aff_w"] + M["kai_aff_stroke"]) * n * afs * gs
        aadv = round(aw / n, 2)
        aff_lines.append({"font_px": afs, "cy_px": acy, "h_px": ah, "adv_px": aadv,
                          "k": round(aw / nat, 3) if nat else 1.0, "chars": n})
    if aff_lines:
        a0 = aff_lines[0]
        out.update({"cover_aff_font_px": a0["font_px"], "cover_aff_cy_px": a0["cy_px"],
                    "cover_aff_h_px": a0["h_px"], "cover_aff_adv_px": a0["adv_px"],
                    "cover_aff_k": a0["k"], "cover_aff_lines": aff_lines})
        ev.update({"cover_aff_chars": a0["chars"], "cover_aff_ink_w_px": a0["adv_px"] * a0["chars"],
                   "cover_aff_ink_h_px": a0["h_px"], "cover_aff_cy_px": a0["cy_px"],
                   "cover_aff_adv_px": a0["adv_px"], "cover_aff_k": a0["k"],
                   "cover_aff_line_count": len(aff_lines)})


    # 4) 出版社字标：上部通长横线（行墨量 ≥0.6 峰值的顶段）+ 横线下逐字行草字标
    if slots["imp"]:
        il = slots["imp"][0]
        x0, y0, x1, y1 = il["bbox"]
        bw, bh = x1 - x0, y1 - y0
        cx0 = max(0, int(x0 - 0.15 * bw)); cx1 = min(gray.shape[1], int(x1 + 0.15 * bw))
        cy0 = max(0, int(y0 - 0.5 * bh)); cy1 = min(gray.shape[0], int(y1 + 0.5 * bh))
        sub = gray[cy0:cy1, cx0:cx1] < 150
        rows = sub.sum(axis=1)
        mx = int(rows.max()) if rows.size else 0
        if mx > 0:
            rmask = rows >= 0.6 * mx
            first = int(np.argmax(rmask)); last = first
            while last + 1 < len(rows) and rmask[last + 1]:
                last += 1
            rcols = np.where(sub[first:last + 1].any(axis=0))[0]
            rx0 = cx0 + int(rcols[0]); rx1 = cx0 + int(rcols[-1]) + 1
            rw = rx1 - rx0
            rthick = float(rows[first:last + 1].sum()) / max(1, rw)
            rtop = cy0 + first
            g = sub[last + 3:]                    # 跳过横线斜尾 2 行
            grows = np.where(g.sum(axis=1) >= 2)[0]
            gcols = np.where(g.any(axis=0))[0]
            n = len(il["text"])
            if len(grows) and len(gcols):
                gtop = cy0 + last + 3 + int(grows[0]); gbot = cy0 + last + 3 + int(grows[-1]) + 1
                gh = round((gbot - gtop) * SCALE, 2)
                gcy = round((gtop + gbot) / 2 * SCALE, 2)
                ifs = round(gh / ((M["lxgw_imp_h"] + M["lxgw_imp_stroke"]) * gs), 2)
                # 字标步进：列投影按 ≥6px 间隔聚成字簇（剔除 1px 宽噪点簇），簇数=字数时取簇心均差
                col = g.sum(axis=0) >= 2
                xs = np.where(col)[0]
                clusters: list[tuple[int, int]] = []
                if len(xs):
                    s0 = int(xs[0]); pv = int(xs[0])
                    for x in xs[1:]:
                        if x - pv > 6:
                            clusters.append((s0, pv + 1)); s0 = int(x)
                        pv = int(x)
                    clusters.append((s0, pv + 1))
                clusters = [c for c in clusters if c[1] - c[0] >= 5]
                if len(clusters) == n and n >= 2:
                    ccs = [(a + b) / 2 for a, b in clusters]
                    ipitch = round(float(np.mean(np.diff(ccs))) * SCALE, 2)
                else:
                    ipitch = round(rw / max(1, n) * SCALE, 2)
                out.update({"cover_imp_font_px": ifs, "cover_imp_cy_px": gcy, "cover_imp_h_px": gh,
                            "cover_imp_pitch_px": ipitch,
                            "cover_rule_top_px": round(rtop * SCALE, 2),
                            "cover_rule_h_px": round(rthick * SCALE, 2),
                            "cover_rule_w_px": round(rw * SCALE, 2)})
                ev.update({"cover_imp_chars": n, "cover_imp_ink_h_px": gh, "cover_imp_cy_px": gcy,
                           "cover_imp_pitch_px": ipitch, "cover_imp_clusters": len(clusters),
                           "cover_rule_top_px": out["cover_rule_top_px"],
                           "cover_rule_h_px": out["cover_rule_h_px"],
                           "cover_rule_w_px": out["cover_rule_w_px"],
                           "cover_imp_ink_w_px": round((int(gcols[-1]) + 1 - int(gcols[0])) * SCALE, 2)})
    out["cover_evidence"] = ev
    return out


ORPHAN_CONF_MIN = 0.90  # 未归属原生块的行：置信度低于此值视为扫描噪声锚点（不上正文）


def nontext_orphan_lines(p: dict) -> list[dict]:
    """未归属任何 MinerU 原生块（block_type is None）的 ch 行中，筛出真正的内容行。

    行级 PP-OCR 会检出 MinerU 版式模型未覆盖的正文（图注、表头、无框表格整表等），
    这些行过去被当成噪声锚点藏起来，造成内容缺失。判据只依赖行自身质量与内容特征：
    非空、至少 2 个有效字符、OCR 置信度 >= ORPHAN_CONF_MIN；低置信度边缘碎片仍作噪声锚点。
    同一种判据对全册所有页一致，不针对具体页码。"""
    out = []
    for l in p["lines"]:
        if l.get("channel") != "ch" or l.get("block_type") is not None:
            continue
        t = str(l.get("text") or "").strip()
        if len(t) < 2:
            continue
        if (l.get("conf") or 0.0) < ORPHAN_CONF_MIN:
            continue
        if not any(("\u4e00" <= c <= "\u9fff") or c.isalnum() for c in t):
            continue
        out.append(l)
    return out


def inverse_calibrate(pages: list[dict], scan_loader=None) -> dict:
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
    frame_left_scan = (W - frame_w_scan) / 2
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
    toc_infos, fn_gaps = [], []
    cover_pages: list[dict] = []
    indent_ratios, note_indents = [], []
    tbl_cws, hdr_cws, back_cws, fn_cws = [], [], [], []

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
        if cls == "toc":
            toc_infos.append((p, parse_toc(p, frame_left_scan, frame_w_scan, n_cw)))
            continue
        if cls == "cover":
            cover_pages.append(p)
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
        for l in L:
            c = _cw(l)
            if c <= 0:
                continue
            if l["block_type"] == "index":
                continue
            elif l["block_type"] == "page_footnote" and len(l["text"]) >= 8:
                fn_cws.append(c)
            elif l["block_type"] == "table" and len(l["text"]) >= 3 and (l["bbox"][2] - l["bbox"][0]) < 0.8 * Wp:
                # 只用纯汉字表格行标定字号：含数字/百分号/标点的值列与分散对齐的行会系统性偏小
                tt = l["text"].strip()
                if all("\u4e00" <= ch <= "\u9fff" for ch in tt):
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
    # 文中标题上/下空白分别标定：同一册里上距与下距常常不对称（池化取中位再双侧各放一次
    # 会系统性多占半行，混排页累计溢出——第二册 P61/64/70 教训）。
    pt_blank_top = round(max(0.0, st.median(pt_center_prev) - n_lh), 2) if pt_center_prev else n_lh
    pt_blank_bottom = round(max(0.0, st.median(pt_center_next) - n_lh), 2) if pt_center_next else n_lh
    pt_min_width_em = round(st.median(pt_width_em), 2) if pt_width_em else 6.0
    indent_em = round(st.median(indent_ratios), 2) if indent_ratios else 2.0
    note_indent_em = round(st.median(note_indents), 1) if note_indents else 9.5

    # ---------- 4b. 目录页（TOC）标定：视觉行行距 / 组间空行 / 两级字号 / 盒装缩进 / 大标题字距 ----------
    toc_all_gaps, toc_l1_cws, toc_l2_cws, toc_heavy_scores = [], [], [], []
    toc_box_ind, toc_box_wraps, toc_head_pitch = [], [], []
    for p, ti in toc_infos:
        rows = sorted(ti["rows"], key=lambda r: r["cy"])
        cys = [r["cy"] for r in rows]
        toc_all_gaps += [b - a for a, b in zip(cys, cys[1:]) if b - a > 0.25 * n_cw]
        entries = [r for r in rows if r["kind"] == "entry"]
        page_left = min((r["x0"] for r in entries), default=None)
        for r in rows:
            if r["kind"] == "entry" and len(r["frags"]) == 1 and re.fullmatch(r"[\u4e00-\u9fff]{4,}", r["text"]):
                toc_l1_cws.append((r["x1"] - r["x0"]) / len(r["text"]))
            elif r["kind"] in {"source", "boxline"} and len(r["text"]) >= 6:
                toc_l2_cws.append((r["x1"] - r["x0"]) / len(r["text"]))
        for u in ti["units"]:
            if u["type"] == "box" and u["rows"] and page_left is not None:
                toc_box_ind.append(u["rows"][0]["x0"] - page_left)
                for r in u["rows"][1:]:
                    toc_box_wraps.append(r["x0"] - u["rows"][0]["x0"])
        # 目录大标题（如「目　录」）字距：同排骨架碎片中心距 = 2 个字格步进（中间夹一个全角空格）
        hl = [l for l in p["lines"] if l.get("channel") == "ch"
              and l.get("block_type") == "paragraph_title" and l["text"].strip()]
        for hr in toc_visual_rows(hl):
            if len(hr) >= 2 and sum(1 for l in hr if re.search(r"[\u4e00-\u9fff]", l["text"])) >= 2:
                cs = sorted((l["bbox"][0] + l["bbox"][2]) / 2 for l in hr)
                toc_head_pitch.append(st.median([b - a for a, b in zip(cs, cs[1:])]) / 2.0)

    # 目录行距三層口径：条目行距（同组相邻单元）/ 篇间空隙 / 大节空隙。
    # 旧口径对全部行间距取中位，第二册「条目 28 / 篇间 40 / 节间 72」三峰混测出 36-40 的假行距。
    # 现按 parse_toc 单元的同组相邻间距（gap_before 之外）为主观测：
    # 双峰显著（低簇≥4 且 ≥25%、分离度>20%）时 2-means 拆成条目行距 + 篇间附加；
    # 单峰（第一册）沿用旧的全行距中位口径，不动已验收值。
    toc_run_gaps: list[float] = []
    toc_grp_gaps: list[float] = []
    if toc_infos:
        for p, ti in toc_infos:
            last_cy = None
            for u in ti["units"]:
                cy = u["row"]["cy"] if u["type"] == "row" else u["label"]["cy"]
                if last_cy is not None and cy - last_cy > 0.25 * n_cw:
                    (toc_grp_gaps if u["gap_before"] else toc_run_gaps).append(cy - last_cy)
                last_cy = cy
    toc_pitch_small = toc_pitch_big = []
    if toc_infos and toc_all_gaps:
        p0 = st.median(toc_all_gaps)
        lo = hi = 0.0
        low_idx: set[int] = set()
        if len(toc_run_gaps) >= 8:
            lo, hi, low_idx = _two_means(toc_run_gaps)
        if (hi - lo > 0.2 * lo and lo > 0
                and 4 <= len(low_idx) < len(toc_run_gaps)
                and len(low_idx) >= 0.25 * len(toc_run_gaps)):
            cut = sorted(toc_run_gaps)[len(low_idx)]
            lo_m = st.median([g for g in toc_run_gaps if g < cut])
            # 行距取低簇（条目内）；组起附加 = 实测组起距 − 行距（夹在 [0, 2×行距]）
            toc_pitch = round(lo_m * SCALE, 2)
            base = st.median(toc_grp_gaps) if toc_grp_gaps else hi_m
            toc_group_gap = round(min(max(0.0, base - lo_m), 2.0 * lo_m) * SCALE, 2)
        elif toc_grp_gaps:
            toc_group_gap = round(min(max(0.0, st.median(toc_grp_gaps) - st.median(toc_run_gaps)) * SCALE, 2.0 * st.median(toc_run_gaps) * SCALE), 2)
        else:
            toc_pitch_small = [g for g in toc_all_gaps if g < 1.5 * p0]
            toc_pitch_big = [g for g in toc_all_gaps if g >= 1.5 * p0]
            toc_pitch_scan = st.median(toc_pitch_small) if toc_pitch_small else p0
            toc_gap_scan = max(0.0, st.median(toc_pitch_big) - toc_pitch_scan) if toc_pitch_big else 0.0
            toc_pitch = round(toc_pitch_scan * SCALE, 2)
            toc_group_gap = round(toc_gap_scan * SCALE, 2)
    else:
        toc_pitch, toc_group_gap = n_lh, 0.0
    toc_l1_font = round(st.median(toc_l1_cws) * SCALE, 2) if toc_l1_cws else n_font
    toc_l2_font = round(st.median(toc_l2_cws) * SCALE, 2) if toc_l2_cws else round(n_font * 0.96, 2)
    toc_box_indent = round(st.median(toc_box_ind) * SCALE, 2) if toc_box_ind else round(5.7 * toc_l1_font, 2)
    toc_box_wrap = round(st.median(toc_box_wraps) * SCALE, 2) if toc_box_wraps else round(0.9 * toc_l1_font, 2)
    toc_head_pitch_px = round(st.median(toc_head_pitch) * SCALE, 2) if toc_head_pitch else round(1.7 * title_font, 2)
    # 二级来源行引导点起点（相对本页文字左缘）：仅能从扫描墨迹量得，无扫描时按 1.92 个一级字格退用
    toc_src_indent = round(1.92 * toc_l1_font, 2)
    toc_heavy_rows: dict[str, list[str]] = {}
    toc_scan_evidence: dict = {}
    # 引导点几何（扫描实测：点距/点宽/相对行中心高低）；无扫描时用排版常用近似值
    toc_dot_pitch, toc_dot_width, toc_dot_dy = 6.5, 2.8, 0.0
    dot_pitches: list[float] = []
    dot_widths: list[float] = []
    dot_dys: list[float] = []
    if scan_loader is not None and toc_infos:
        import numpy as np
        src_dxs = []
        for p, ti in toc_infos:
            gray = scan_loader(p)
            rows = sorted(ti["rows"], key=lambda r: r["cy"])
            entries = [r for r in rows if r["kind"] == "entry"]
            page_left = min((r["x0"] for r in entries), default=None)
            for r in rows:
                # 引导点：行带内「孤立矮小墨迹块」（宽 1.5–5px、高 ≤6px）的相邻中心距 / 宽度 / 相对行中心高低
                cy_v = r["cy"] * SCALE
                by0 = max(0, int((cy_v - 0.45 * toc_pitch) / SCALE))
                by1 = min(gray.shape[0], int((cy_v + 0.45 * toc_pitch) / SCALE))
                bx0 = max(0, int(frame_left_scan + 0.5 * n_cw))
                bx1 = min(gray.shape[1], int(frame_left_scan + frame_w_scan - 0.5 * n_cw))
                band = gray[by0:by1, bx0:bx1] < 150
                cols = band.sum(axis=0)
                blobs: list[tuple[float, float, float]] = []
                run0 = None
                for i in range(len(cols) + 1):
                    c = cols[i] if i < len(cols) else 0
                    if c > 0 and run0 is None:
                        run0 = i
                    elif c == 0 and run0 is not None:
                        w_v = (i - run0) * SCALE
                        if 1.5 <= w_v <= 5.0:
                            sub = band[:, run0:i]
                            yy = np.where(sub.sum(axis=1) > 0)[0]
                            if len(yy) and (yy[-1] - yy[0] + 1) * SCALE <= 6.0:
                                blobs.append(((bx0 + (run0 + i - 1) / 2.0) * SCALE, w_v,
                                              (by0 + (yy[0] + yy[-1]) / 2.0) * SCALE - cy_v))
                        run0 = None
                for i in range(len(blobs) - 1):
                    d = blobs[i + 1][0] - blobs[i][0]
                    if 4.5 <= d <= 10.5:
                        dot_pitches.append(d)
                        dot_widths.append(blobs[i][1])
                        dot_dys.append(blobs[i][2])
                if r["kind"] == "source" and page_left is not None:
                    y0, y1 = int(r["y0"]), int(r["y1"])
                    xa = max(0, int(page_left - 2 * n_cw))
                    xb = min(gray.shape[1], int(r["x1"]) + 1)
                    crop = gray[max(0, y0):y1 + 1, xa:xb] < 150
                    cols = crop.sum(axis=0)
                    xs = np.where(cols > 1)[0]
                    if len(xs):
                        dx = (xa + int(xs[0])) - page_left
                        if 0 < dx < 0.35 * frame_w_scan:
                            src_dxs.append(dx)
                if r["kind"] == "entry":
                    sc = _toc_heavy_score(gray, r["frags"][0])
                    if sc is not None:
                        toc_heavy_scores.append((p["page"], r["text"], sc))
        if src_dxs:
            toc_src_indent = round(st.median(src_dxs) * SCALE, 2)
        if len(toc_heavy_scores) >= 4:
            lo, hi, low = _two_means([s for _, _, s in toc_heavy_scores])
            if lo > 1e-6 and hi >= 2.2 * lo and 0 < len(low) < len(toc_heavy_scores):
                for i, (pg, txt, sc) in enumerate(toc_heavy_scores):
                    if i not in low:
                        toc_heavy_rows.setdefault(str(pg), []).append(txt)
                toc_scan_evidence = {
                    "toc_heavy_lo": round(lo, 3), "toc_heavy_hi": round(hi, 3),
                    "toc_heavy_scores": [[t[:14], round(s, 3)] for _, t, s in toc_heavy_scores],
                    "toc_source_indent_samples": len(src_dxs),
                }
        if dot_pitches:
            toc_dot_pitch = round(st.median(dot_pitches), 2)
            toc_dot_width = round(st.median(dot_widths), 2)
            toc_dot_dy = round(st.median(dot_dys), 2)
            toc_scan_evidence.update({"toc_dot_samples": len(dot_pitches),
                                      "toc_dot_pitch_px": toc_dot_pitch,
                                      "toc_dot_width_px": toc_dot_width,
                                      "toc_dot_dy_px": toc_dot_dy})
        if src_dxs:
            toc_scan_evidence["toc_source_indent_samples"] = len(src_dxs)

    # ---------- 4c. 封面（cover）标定：四要素（刊头 / 主标题 / 署名 / 出版社字标+横线） ----------
    # 封面是唯一一页的展示版式，没有同页多行样本可统计；版面模板常量由该页扫描墨迹一次标定，
    # 横向一律锚定纸面中心（不跟随扫描漂移）。同系列 27 册封面核对过模板比例一致（见 analysis 记录），
    # 故这些常量是「该系列封面模板」而非单页偶然坐标。无扫描时不出封面模板（渲染退用旧堆叠流）。
    cover_rule: dict = {"cover_page": None}
    if cover_pages:
        if scan_loader is not None:
            cover_rule = _calibrate_cover(cover_pages[0], scan_loader(cover_pages[0]), GLYPH_SCALE_DEFAULT)
        else:
            cover_rule = {"cover_page": cover_pages[0]["page"]}
    cover_evidence = cover_rule.pop("cover_evidence", {"cover_page": None})

    # ---------- 4d. 表格排版标定（无框表：字号 / 行距；列结构由原生 Table HTML + 行几何决定） ----------
    # 字号用纯汉字表格行的字宽中位（值列数字/分散对齐行不参与，避免把表格压小 10%）；
    # 行距用每个 Table 块内表格行的 y 中心聚类后的相邻行距中位（行内左右两列视为同一行）。
    table_font_px = round(st.median(tbl_cws) * SCALE, 2) if tbl_cws else round(small_font * 0.96, 2)
    tbl_row_gaps: list[float] = []
    table_block_line_height: dict[str, float] = {}
    for p in pages:
        by_tb: dict[int, list[float]] = collections.defaultdict(list)
        for l in p["lines"]:
            if l.get("channel") == "ch" and l.get("block_type") == "table":
                by_tb[l.get("block_index") or 0].append((l["bbox"][1] + l["bbox"][3]) / 2.0)
        for tb_idx, cs in by_tb.items():
            cs.sort()
            if not cs:
                continue
            clusters = [[cs[0]]]
            for c in cs[1:]:
                if c - clusters[-1][-1] < 0.35 * n_cw:
                    clusters[-1].append(c)
                else:
                    clusters.append([c])
            meds = [st.median(cl) for cl in clusters]
            blk_gaps = []
            for a, b in zip(meds, meds[1:]):
                d = b - a
                if 0.8 * n_cw < d < 1.8 * n_cw:
                    tbl_row_gaps.append(d)
                    blk_gaps.append(d)
            # 每张表自己的行距（多行折行的表如 p59 行距 26.7px，单行表 29.4px），逐表记入规则
            if len(blk_gaps) >= 2:
                table_block_line_height[f"{p['page']}:{tb_idx}"] = round(st.median(blk_gaps) * SCALE, 2)
    table_line_height_px = round(st.median(tbl_row_gaps) * SCALE, 2) if tbl_row_gaps else round(n_lh * 0.9, 2)

    # ---------- 4d2. 电子档元数据代码块（code 块）字号 / 行距 / 页内锚点 ----------
    # 全书仅电子版附加的元数据页（code 块）用：行距 = 同块相邻视觉行中心距中位，
    # 字号 = 0.83 × 行距（等宽小字行距≈1.2em）；左上锚点取该块行级观测的墨迹左上角。
    code_rows: list[list[float]] = []
    code_ys: list[float] = []
    code_xs: list[float] = []
    for p in pages:
        by_cb: dict[int, list[float]] = collections.defaultdict(list)
        for l in p["lines"]:
            if l.get("channel") == "ch" and l.get("block_type") == "code" and l["text"].strip():
                by_cb[l.get("block_index") or 0].append((l["bbox"][1] + l["bbox"][3]) / 2.0)
                code_xs.append(l["bbox"][0] * SCALE)
                code_ys.append(l["bbox"][1] * SCALE)
        for cs in by_cb.values():
            cs = sorted(cs)
            rows_c: list[list[float]] = []
            for c in cs:
                if rows_c and abs(c - rows_c[-1][-1]) < 0.35 * n_cw:
                    rows_c[-1].append(c)
                else:
                    rows_c.append([c])
            meds = [st.median(r) for r in rows_c]
            for a, b in zip(meds, meds[1:]):
                if 0.6 * n_cw < b - a < 1.6 * n_cw:
                    code_rows.append([b - a])
    code_pitches = [x[0] for x in code_rows]
    code_line_height_px = round(st.median(code_pitches) * SCALE, 2) if code_pitches else round(n_lh * 0.63, 2)
    code_font_px = round(0.83 * code_line_height_px, 2)
    code_evidence = {
        "code_row_samples": len(code_pitches),
        "code_pitch_scan_median": round(st.median(code_pitches), 2) if code_pitches else None,
        "code_font_px": code_font_px,
        "code_line_height_px": code_line_height_px,
        "code_left_px": round(st.median(code_xs), 2) if code_xs else None,
        "code_top_px": round(min(code_ys), 2) if code_ys else None,
    }

    # ---------- 4e. 栏目标签（header 块）版式分类：花边框楷体标签 / 黑体粗条 / 楷体横题 ----------
    # 分类只依赖该行自身扫描墨迹（四边花边带覆盖率、字形笔画腐蚀存活率），逐页记入规则；
    # 无 CJK 的 header 行（公式噪声）不参与分类，仍按原样留作锚点。
    header_styles: dict[str, dict] = {}
    if scan_loader is not None:
        for p in pages:
            for b in p["blocks"]:
                if b["type"] != "header":
                    continue
                cj = [l for l in p["lines"] if l.get("channel") == "ch" and l.get("block_type") == "header"
                      and l.get("block_index") == b.get("index") and re.search(r"[\u4e00-\u9fff]", l["text"])]
                if not cj:
                    continue
                l = max(cj, key=lambda x: len(x["text"]))
                header_styles[str(p["page"])] = _header_label_style(scan_loader(p), l)
    header_label_evidence = {
        "header_labels": len(header_styles),
        "header_box": sorted(int(k) for k, v in header_styles.items() if v["style"] == "box"),
        "header_heavy": sorted(int(k) for k, v in header_styles.items() if v["style"] == "heavy"),
        "header_kai": sorted(int(k) for k, v in header_styles.items() if v["style"] == "kai"),
    }
    table_evidence = {
        "table_cjk_samples": len(tbl_cws),
        "table_cjk_cw_scan_median": round(st.median(tbl_cws), 2) if tbl_cws else None,
        "table_row_gap_samples": len(tbl_row_gaps),
        "table_row_gap_scan_median": round(st.median(tbl_row_gaps), 2) if tbl_row_gaps else None,
        "table_font_px": table_font_px,
        "table_line_height_px": table_line_height_px,
        "orphan_conf_min": ORPHAN_CONF_MIN,
        **header_label_evidence,
        **code_evidence,
    }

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
        "paragraph_title_blank_top_px": pt_blank_top,
        "paragraph_title_blank_bottom_px": pt_blank_bottom,
        "paragraph_title_min_width_em": pt_min_width_em,
        "indent_px": round(indent_em * n_font, 2),
        "indent_em": indent_em,
        "para_gap_px": 0.0,
        # 渲染层字形倍率：原书印刷字墨迹高 ≈ 19.4px（字格 20.75，比值 0.933）；
        # 默认字体（霞鹜新致宋 @900）在 20.83px 字号下墨迹高 20px（比值 0.960），
        # 初版按 19.4/20 取 0.97；2026-12-31 用户逐页实测滑块默认定为 0.927（92.70%）。
        # 只缩放字形（font-size），字格步进/行高/版心/缩进/换行全部保持 px 固定不变。
        "glyph_scale": GLYPH_SCALE_DEFAULT,
        # 附属块
        "footnote_font_px": px_from_cw(fn_cws, small_font),
        "footnote_font_ratio": round(px_from_cw(fn_cws, small_font) / n_font, 3),
        "footnote_gap_px": round(st.median(fn_gaps) * SCALE, 2) if fn_gaps else 20.0,
        # 目录页（按视觉行标定：行距/组间空行/两级字号/盒装缩进/大标题字距/粗重题名）
        "index_font_px": toc_l1_font,
        "index_font_ratio": round(toc_l1_font / n_font, 3),
        "toc_line_height_px": toc_pitch,
        "toc_l1_font_px": toc_l1_font,
        "toc_l1_font_ratio": round(toc_l1_font / n_font, 3),
        "toc_l2_font_px": toc_l2_font,
        "toc_l2_font_ratio": round(toc_l2_font / n_font, 3),
        "toc_group_gap_px": toc_group_gap,
        "toc_box_indent_px": toc_box_indent,
        "toc_box_wrap_px": toc_box_wrap,
        "toc_source_indent_px": toc_src_indent,
        "toc_heading_pitch_px": toc_head_pitch_px,
        "toc_heavy_rows": toc_heavy_rows,
        "toc_dot_pitch_px": toc_dot_pitch,
        "toc_dot_width_px": toc_dot_width,
        "toc_dot_dy_px": toc_dot_dy,
        # 封面模板（扫描墨迹一次标定；字号已按默认字形倍率折算，渲染时仍统一乘 --gs）
        **cover_rule,
        "table_font_px": table_font_px,
        "table_font_ratio": round(table_font_px / n_font, 3),
        "table_line_height_px": table_line_height_px,
        "table_block_line_height_px": table_block_line_height,
        "code_font_px": code_font_px,
        "code_line_height_px": code_line_height_px,
        "code_left_px": code_evidence["code_left_px"] or 0.0,
        "code_top_px": code_evidence["code_top_px"] or 0.0,
        "header_font_ratio": round(px_from_cw(hdr_cws, n_font) / n_font, 3),
        "header_styles": header_styles,
        "back_font_ratio": round(px_from_cw(back_cws, n_font) / n_font, 3),
        # 页码奇偶
        "pageno_even_pdf_left": bool(side_votes[(0, True)] > side_votes[(0, False)]),
        "pageno_odd_pdf_left": bool(side_votes[(1, True)] > side_votes[(1, False)]),
        "pageno_side_votes": {f"{k[0]}_{k[1]}": v for k, v in side_votes.items()},
        "col_count": 1,
        **table_evidence,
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
            "toc_pages": [p["page"] for p, _ in toc_infos],
            "toc_gap_samples": len(toc_all_gaps),
            "toc_gap_quantiles": [round(_q(toc_all_gaps, q) * SCALE, 1)
                                  for q in (0.1, 0.5, 0.9)] if toc_all_gaps else [],
            "toc_group_gap_samples": len(toc_pitch_big),
            "toc_group_gap_quantiles": [round(_q(toc_pitch_big, q) * SCALE, 1)
                                        for q in (0.1, 0.5, 0.9)] if toc_pitch_big else [],
            "toc_l1_cw_samples": len(toc_l1_cws),
            "toc_l2_cw_samples": len(toc_l2_cws),
            "toc_box_indent_samples": len(toc_box_ind),
            "toc_box_wrap_samples": len(toc_box_wraps),
            "toc_heading_samples": len(toc_head_pitch),
            **toc_scan_evidence,
            "cover_evidence": cover_evidence,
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
