"""完整册页级 1:1 确定性还原工作台：摘译 外国哲学历史经济 1975第1期（总第一期，168p）。

口径（与实验基线一致）：
- 输入 = MinerU standard 全功能扫描原生 middle_json 块（含 Table 模型结构化 HTML）
        + 同套 PP-OCRv6 ch / seal 行级原始输出；扫描后零新增模型、零纠错、零剔噪。
- 版心/字号/行距/标题/脚注/目录/表格/页码等全书唯一一套规则，一次标定、所有页共用；
  扫描坐标只用于跨源对齐、结构分类与溯源锚点，不逐页跟随扫描漂移。
- 表格由原生 table 块 HTML 渲染；seal 通道与未归属行脱流为溯源锚点（保留原始数据，可切换显示）。
- 一页原图对应一页处理页，点击任一行/锚点高亮原图 quad。
"""
from __future__ import annotations

import argparse
import collections
import html
import json
import re
import statistics as st
import sys
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402
from inverse_layout import (  # noqa: E402
    TOC_LEADER_RE,
    _page_class as page_class,
    classify_tier,
    cover_slots,
    inverse_calibrate,
    is_page_number_line,
    nontext_orphan_lines,
    parse_toc,
    reconcile_block_lines,
    reconciled_lines,
    _two_means,
    scale_for_pages,
    set_scale as il_set_scale,
)

# ---------- 按册配置：默认第一册（历史路径兼容），其他册写到独立子目录 ----------
LEGACY_RUN_ID = "O_1975_1_8dd9a93f"   # 第一册：沿用 notes/ 与 analysis/ 根目录（历史工作台/快照路径不变）
RUN_ID = LEGACY_RUN_ID
TITLE = "摘译·外国哲学历史经济 1975第1期（总第一期）"  # 由 main() configure() 按命令行/数据源覆盖
DATA = LAB / "exp_overnight" / RUN_ID / "full_ocr.json"
OUT_DIR = LAB / "notes"
IMG_DIR = OUT_DIR / "full_book_img"
HI_DIR = OUT_DIR / "full_book_hi"
FIG_DIR = OUT_DIR / "full_book_fig"
HI_WIDTH = 1600  # 原件高清放大视图宽度（仅弹窗按需加载，不进入并排对照）
OUT_HTML = OUT_DIR / "full_book_compare.html"
OUT_CHECK = LAB / "analysis" / "full_book_check.json"
OUT_INVERSE = LAB / "analysis" / "inverse_layout.json"


def _derive_title(pdf_rel: str) -> str:
    """从 PDF 相对路径推导册标题：顶层系列名 + 主文件名（去掉编者/网站后缀）。"""
    stem = Path(pdf_rel).stem
    stem = re.sub(r"\s*[([].*?[)]]\s*", " ", stem)
    parts = [x for x in re.split(r"/", pdf_rel) if x][:-1]
    return (parts[0] + "·" + re.sub(r"\s{2,}", " ", stem).strip()) if parts else stem.strip()


def configure(run_id: str, title: str | None = None) -> None:
    """按册号设置全部输入/输出路径（一次调用，全局生效；多册互不覆盖）。"""
    global RUN_ID, TITLE, DATA, OUT_DIR, IMG_DIR, HI_DIR, FIG_DIR, OUT_HTML, OUT_CHECK, OUT_INVERSE
    RUN_ID = run_id
    DATA = LAB / "exp_overnight" / run_id / "full_ocr.json"
    if not DATA.is_file():
        raise SystemExit(f"[run {run_id}] full_ocr.json 不存在：{DATA}（先跑 overnight_precompute + extract_full_ocr_batch）")
    if title:
        TITLE = title
    elif RUN_ID != LEGACY_RUN_ID:
        full = json.loads(DATA.read_text(encoding="utf-8"))
        TITLE = _derive_title(str(full.get("pdf") or run_id))
    if run_id == LEGACY_RUN_ID:
        OUT_DIR = LAB / "notes"
        OUT_CHECK = LAB / "analysis" / "full_book_check.json"
        OUT_INVERSE = LAB / "analysis" / "inverse_layout.json"
    else:
        OUT_DIR = LAB / "notes" / run_id
        OUT_CHECK = LAB / "analysis" / run_id / "full_book_check.json"
        OUT_INVERSE = LAB / "analysis" / run_id / "inverse_layout.json"
    IMG_DIR = OUT_DIR / "full_book_img"
    HI_DIR = OUT_DIR / "full_book_hi"
    FIG_DIR = OUT_DIR / "full_book_fig"
    OUT_HTML = OUT_DIR / "full_book_compare.html"
    for d in (IMG_DIR, HI_DIR, FIG_DIR, OUT_CHECK.parent):
        d.mkdir(parents=True, exist_ok=True)


def set_scale(v: float) -> None:
    """设本册视图尺度（与 inverse_layout 标定同值；由 main() 按扫描页宽推导）。"""
    global SCALE
    SCALE = float(v)

SCALE = 0.218  # 3604×5294 高分辨率扫描 → 786×1154 视图，与 10 页基线册 784×1152 同尺度

DEFAULT_FONT_KEY = "neozhisong"      # 默认预览预设：霞鹜新致宋（书刊正文宋体）
DEFAULT_FONT_WEIGHT = "900"          # 默认字重覆盖：900（与用户确认的预览预设一致）

FONT_PRESETS = [
    # 内嵌开源书刊/阅读字体（随 HTML 走，跨机一致）
    {"key": "fandolbold", "label": "1. FandolSong Bold 粗书宋（现行基线）", "short": "FandolSong Bold",
     "family": "FandolSongBold,serif", "weight": 400, "stroke": "0px", "src": "内嵌"},
    {"key": "neozhisong", "label": "2. 霞鹜新致宋（书刊正文宋体）", "short": "霞鹜新致宋",
     "family": "LXGWNeoZhiSong,serif", "weight": 400, "stroke": "0px", "src": "内嵌"},
    {"key": "notoserif700", "label": "3. 思源宋体 Noto Serif SC 700（可变真粗）", "short": "思源宋体 700",
     "family": "'Noto Serif SC',serif", "weight": 700, "stroke": "0px", "src": "内嵌"},
    {"key": "wenkaigb", "label": "4. 霞鹜文楷 GB Medium（长文屏幕阅读）", "short": "霞鹜文楷 GB",
     "family": "LXGWWenKaiGB,serif", "weight": 400, "stroke": "0px", "src": "内嵌"},
    {"key": "fandolreg", "label": "5. FandolSong Regular 常规书宋", "short": "FandolSong Reg",
     "family": "FandolSongReg,serif", "weight": 400, "stroke": "0px", "src": "内嵌"},
    {"key": "notoserif400", "label": "6. 思源宋体 Noto Serif SC 400（可变常规）", "short": "思源宋体 400",
     "family": "'Noto Serif SC',serif", "weight": 400, "stroke": "0px", "src": "内嵌"},
    {"key": "noto700s", "label": "7. 思源宋体 700 + 描边 .3px（旧对照）", "short": "思源宋体 700 + .3px",
     "family": "'Noto Serif SC',serif", "weight": 700, "stroke": "0.3px", "src": "内嵌"},
    # Windows 系统自带书刊字体（零体积，但依赖本机安装）
    {"key": "simsun700", "label": "8. 中易粗宋 SimSun 700（系统）", "short": "中易粗宋 700",
     "family": 'SimSun,"宋体",serif', "weight": 700, "stroke": "0px", "src": "系统"},
    {"key": "simsun400", "label": "9. 中易宋体 SimSun 400（系统）", "short": "中易宋体 400",
     "family": 'SimSun,"宋体",serif', "weight": 400, "stroke": "0px", "src": "系统"},
    {"key": "kaiti", "label": "10. 楷体 KaiTi（系统·古籍/引文）", "short": "楷体 KaiTi",
     "family": 'KaiTi,"楷体",serif', "weight": 400, "stroke": "0px", "src": "系统"},
    {"key": "fangsong", "label": "11. 仿宋 FangSong（系统·注释/公文）", "short": "仿宋 FangSong",
     "family": 'FangSong,"仿宋",serif', "weight": 400, "stroke": "0px", "src": "系统"},
    {"key": "pmingliu", "label": "12. 新细明体 PMingLiU（系统·港台书刊）", "short": "新细明体",
     "family": 'PMingLiU,"新细明体",serif', "weight": 400, "stroke": "0px", "src": "系统"},
]

class TableSanitizer(HTMLParser):
    """只保留原生 Table 模型输出的表格骨架与 colspan/rowspan，剔除样式/脚本。"""
    ALLOWED = {"table", "tr", "td", "th"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.text_chars = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.ALLOWED:
            a = "".join(f' {k}="{int(v)}"' for k, v in attrs
                        if k in {"colspan", "rowspan"} and str(v).isdigit())
            self.out.append(f"<{tag}{a}>")

    def handle_endtag(self, tag):
        if tag in self.ALLOWED:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        self.out.append(html.escape(data))
        self.text_chars += len(data)


def sanitize_table(raw: str) -> tuple[str, int]:
    s = TableSanitizer()
    s.feed(raw or "")
    s.close()
    return "".join(s.out), s.text_chars


def _strip_tags(inner: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()


_CJK_WRAP_SP = re.compile(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])")


def parse_table_rows(clean_html: str) -> list[list[dict]]:
    """把 sanitize_table 后的 <table> 拆成行/单元格（仅含文本与 colspan/rowspan）。"""
    rows = []
    for rm in re.finditer(r"<tr[^>]*>(.*?)</tr>", clean_html or "", re.I | re.S):
        cells = []
        for cm in re.finditer(r"<(t[dh])\b([^>]*)>(.*?)</\1>", rm.group(1), re.I | re.S):
            attrs = cm.group(2)

            def _span(name: str) -> int:
                m = re.search(name + r'="(\d+)"', attrs)
                return int(m.group(1)) if m else 1
            inner = _CJK_WRAP_SP.sub("", cm.group(3))
            cells.append({"tag": cm.group(1).lower(), "inner": inner,
                          "text": _strip_tags(inner),
                          "colspan": max(1, _span("colspan")), "rowspan": max(1, _span("rowspan"))})
        if cells:
            rows.append(cells)
    return rows


def _grid_place(rows: list[list[dict]]) -> tuple[list[list[tuple[int, dict]]], int]:
    occ: set[tuple[int, int]] = set()
    laid: list[list[tuple[int, dict]]] = []
    maxc = 0
    for r, row in enumerate(rows):
        c = 0
        placed: list[tuple[int, dict]] = []
        for cell in row:
            while (r, c) in occ:
                c += 1
            placed.append((c, cell))
            for dr in range(cell.get("rowspan", 1)):
                for dc in range(cell.get("colspan", 1)):
                    if dr or dc:
                        occ.add((r + dr, c + dc))
            c += cell.get("colspan", 1)
            maxc = max(maxc, c)
        laid.append(placed)
    return laid, maxc


def _repair_side_by_side(rows: list[list[dict]], ncols: int) -> tuple[list[list[dict]], bool]:
    """4 列「左右并排两张两列清单」表格的行修复。

    MinerU Table 模型对跨行/折行单元格的行归属会错位（值列整体错一行），但 4 个列序列本身
    按阅读顺序是完整正确的；当 4 列序列等长且两列值列以数字为主、两列题名列以汉字为主时，
    按列序号重新配对成行。普通 4 列等长表按列配对与原行一致，不受影响；列长不等则不修。"""
    if ncols != 4:
        return rows, False
    laid, maxc = _grid_place(rows)
    if maxc != 4:
        return rows, False
    seqs: list[list[dict]] = [[] for _ in range(4)]
    for placed in laid:
        for c, cell in placed:
            if c < 4 and cell["text"]:
                seqs[c].append(cell)
    if len({len(x) for x in seqs}) != 1 or len(seqs[0]) < 2:
        return rows, False

    def numish(cs: list[dict]) -> bool:
        return sum(1 for x in cs if re.search(r"[0-9]", x["text"])) >= 0.6 * len(cs)

    def cjkish(cs: list[dict]) -> bool:
        return sum(1 for x in cs if re.search(r"[\u4e00-\u9fff]", x["text"])) >= 0.6 * len(cs)
    if not (numish(seqs[1]) and numish(seqs[3]) and cjkish(seqs[0]) and cjkish(seqs[2])):
        return rows, False
    # 重新配对后的单元格独立成行：原表里错位的 rowspan/colspan 不再适用，一律复位为 1
    return [[{"tag": seqs[c][k]["tag"], "inner": seqs[c][k]["inner"], "text": seqs[c][k]["text"],
              "colspan": 1, "rowspan": 1} for c in range(4)] for k in range(len(seqs[0]))], True


def _mk_cell(text: str) -> dict:
    return {"tag": "td", "inner": html.escape(text), "text": text, "colspan": 1, "rowspan": 1}


def table_spread_col0(bl_lines: list[dict], rule: dict) -> bool:
    """表格首列（题名列）是否分散对齐：单行比值 = OCR 墨迹跨度 / (字数 × 标定表格字宽)。

    题名被均匀拉开排满列宽（2 字词拉成 4 字宽、独字居中）时比值 ≥1.3，普通左对齐行
    ≈0.85~1.05。≥75% 的纯汉字行被拉开才判整列分散对齐（个别「总计」等短词在宽列里被
    拉开、或个别 2 字词被拉开，不足以判整列）。只依赖该表自身行级观测，不按页码特判。"""
    cw = rule.get("table_cjk_cw_scan_median") or (rule["table_font_px"] / SCALE)
    rs = []
    for l in bl_lines:
        t = str(l.get("text") or "").strip()
        if not t or not all("\u4e00" <= c <= "\u9fff" for c in t):
            continue
        rs.append((l["bbox"][2] - l["bbox"][0]) / (len(t) * cw))
    if len(rs) < 3:
        return False
    return sum(1 for r in rs if r >= 1.30) >= 0.75 * len(rs)


def table_width_from_lines(bl_lines: list[dict], rule: dict, cw_raw: float = 0.0) -> float:
    """表格宽度由该表数据行的扫描墨迹横向跨度一次量出（无行数据时的兜底）。"""
    cand = []
    for l in bl_lines:
        t = str(l.get("text") or "").strip()
        if not t or t.startswith(("(", "（")) or t.endswith((":", "：")):
            continue
        cand.append(l)
    if not cand:
        cand = list(bl_lines)
    if not cand:
        return rule["frame_width_px"]
    x0 = min(l["bbox"][0] for l in cand)
    x1 = max(l["bbox"][2] for l in cand)
    return round(min((x1 - x0) * SCALE, rule["frame_width_px"]), 1)


def _norm_alnum(t: str) -> str:
    return "".join(c for c in t if ("\u4e00" <= c <= "\u9fff") or c.isalnum())


def _text_est_em(t: str) -> float:
    """单元格文本的宽度估计（em）：CJK/全角 1.0，数字/字母 0.56，%、+-、,.; 按字体比例。"""
    w = 0.0
    for ch in t:
        if ("\u4e00" <= ch <= "\u9fff") or ("\u3000" <= ch <= "\u303f") or ("\uff00" <= ch <= "\uffef"):
            w += 1.0
        elif ch in ",.":
            w += 0.28
        elif ch in "+-":
            w += 0.55
        elif ch == "%":
            w += 0.78
        elif ch.isalnum():
            w += 0.56
        else:
            w += 0.5
    return w


def build_table_fragment(raw_rows: list[list[dict]], bl_lines: list[dict], rule: dict,
                         spread_col0: bool = False) -> tuple[str, str, str, int, float]:
    """把逻辑表格行渲染成无框表格（无框线、值列右对齐、题名列可分散对齐、说明/表注/引入行剥离）。

    返回 (leading_html, table_html, trailing_html, ncols, width_px)。列宽由该表自身观测一次定出：
    - 值列宽 = 该列数值文本宽度上界 + 左右内边距；值列右对齐，值列里的非数值表头（跨列长题头）
      左对齐并溢出到列右侧（原书即如此）；
    - 分散对齐表的题名列 = (最长题名字数 + 1.8) 字宽，其余宽度并进值列（值列右锚贴表右缘）；
    - 其余题的列名宽 = 表数据总宽 − 各值列宽（4 列并排表：两题名列平分）；
    - 表数据总宽 = 数据行左右墨迹跨度（含两端内边距），上限版心宽；引入行/表注不参与定宽。
    左右并排的两张两列清单（MinerU 行归属错位）在剔除说明行后按列序号重新配对修复。"""
    n = len(raw_rows)
    em = rule["table_font_px"]
    pad = 0.22 * em
    laid_all, maxc_all = _grid_place(raw_rows)
    ncols = max(1, maxc_all)
    special: dict[int, tuple[str, str, str, str]] = {}  # row -> (kind, inner, align, text)
    for r, row in enumerate(raw_rows):
        nonempty = [c for c in row if c["text"]]
        if ncols >= 2 and len(nonempty) == 1:
            cell = nonempty[0]
            txt = cell["text"].strip()
            if (cell.get("colspan", 1) >= 2 or len(row) == 1
                    or txt.startswith(("(", "（")) or txt.endswith((":", "："))):
                kind = "note" if txt.startswith(("(", "（")) else "head"
                c0 = next((c for c, cl in laid_all[r] if cl is cell), 0)
                align = "left" if kind == "head" else "center"
                if kind == "note" and c0 >= 1 and cell.get("colspan", 1) == 1:
                    align = "right"  # 单列落在值列上的表注随值列右对齐
                special[r] = (kind, cell["inner"], align, cell["text"])

    def special_html(i: int) -> str:
        kind, inner, align, _ = special[i]
        cls = "tbl-noteline" if kind == "note" else "tbl-headline"
        if kind == "note" and align == "right":
            cls += " tbl-nr"
        return f'<div class="{cls}">{inner}</div>'

    data_idx = [i for i in range(n) if i not in special]
    if not data_idx:
        return "".join(special_html(i) for i in range(n)), "", "", ncols, 0.0
    leading_rows = [i for i in range(0, data_idx[0]) if i in special]
    trailing_rows = sorted(set(i for i in range(data_idx[-1] + 1, n) if i in special)
                           | set(i for i in range(data_idx[0], data_idx[-1] + 1) if i in special))
    lead_html = "".join(special_html(i) for i in leading_rows)
    trail_html = "".join(special_html(i) for i in trailing_rows)
    data_rows = [raw_rows[i] for i in data_idx]

    repaired, did = _repair_side_by_side(data_rows, ncols)
    if did:
        data_rows = repaired
    dlaid, dmaxc = _grid_place(data_rows)
    ncols = max(1, dmaxc)
    col_texts: dict[int, list[str]] = collections.defaultdict(list)
    for placed in dlaid:
        for c, cell in placed:
            if cell["text"]:
                col_texts[c].append(cell["text"])
    value_cols: set[int] = set()
    for c, ts in col_texts.items():
        if c == 0:
            continue
        num = sum(1 for t in ts if re.search(r"[0-9]", t))
        if num >= 0.6 * len(ts) and st.median([len(t) for t in ts]) <= 14:
            value_cols.add(c)

    # 数据列宽：只用数据行的扫描观测（说明行/表注按文本归属剔除，不参与定宽）
    spec_nms = [_norm_alnum(v[3]) for v in special.values() if _norm_alnum(v[3])]
    data_lines = []
    for l in bl_lines:
        nm = _norm_alnum(str(l.get("text") or ""))
        if any(nm == s0 or (len(s0) >= 4 and (nm in s0 or s0 in nm)) for s0 in spec_nms):
            continue
        data_lines.append(l)
    widths: dict[int, float] | None = None
    if data_lines and ncols >= 2 and value_cols:
        left = min(l["bbox"][0] for l in data_lines)
        num_lines = [l for l in data_lines if re.search(r"\d", str(l.get("text") or ""))]
        right = max(l["bbox"][2] for l in (num_lines or data_lines))
        w_total = (right - left) * SCALE + 2 * pad
        wv: dict[int, float] = {}
        for c in value_cols:
            ts = col_texts.get(c, [])
            num_ts = [t for t in ts if re.search(r"\d", t)] or ts
            wv[c] = (max(_text_est_em(t) for t in num_ts) * em + 2 * pad) if num_ts else 4 * em
        name_cols = [c for c in range(ncols) if c not in value_cols]
        w: dict[int, float] = dict(wv)
        if len(name_cols) == 1 and name_cols[0] == 0:
            if spread_col0:
                maxlen = max((len(t) for t in col_texts.get(0, [])), default=2)
                wn = (maxlen + 1.8) * em
                # 值列起始处若另有非数值长题头，题名列宽至少让出该题头在扫描中的起点
                col0n = {_norm_alnum(t) for t in col_texts.get(0, [])}
                hdrxs = [l["bbox"][0] for l in data_lines
                         if not re.search(r"\d", str(l.get("text") or ""))
                         and _norm_alnum(str(l.get("text") or "")) not in col0n]
                if hdrxs:
                    wn = max(wn, (min(hdrxs) - left) * SCALE + pad)
                base = sum(wv.values())
                first_v = sorted(value_cols)[0]
                extra = w_total - wn - base
                if extra > 0:
                    w[first_v] += extra  # 分散对齐表：余量并进首个值列，值列右锚贴表右缘
                w[0] = wn
            else:
                w[0] = max(4.0 * em, w_total - sum(wv.values()))
        elif len(name_cols) >= 2:
            per = max(3.0 * em, (w_total - sum(wv.values())) / len(name_cols))
            for c in name_cols:
                w[c] = per
        widths = {c: max(1.5 * em, v) for c, v in w.items()}
        tot = sum(widths.values())
        if tot > rule["frame_width_px"]:
            k = rule["frame_width_px"] / tot
            widths = {c: v * k for c, v in widths.items()}
    if not widths:
        wd = table_width_from_lines(bl_lines, rule)
        widths = {c: wd / ncols for c in range(ncols)}
    width_px = round(min(sum(widths.values()), rule["frame_width_px"]), 1)

    tr_html = []
    name0 = col_texts.get(0, [])
    wide_name = max((len(t.strip()) for t in name0), default=0) >= 4
    # 短词拉开惯例（原书表格把 2 字词两端拉开到约 3.6 字宽）：仅当该表自身观测到 2 字题名
    # 扫描墨迹宽度 ≥ 3 字宽时才启用，避免把左对齐紧凑表的 2 字词误拉开。
    lab2 = {t.strip() for t in name0 if re.fullmatch(r"[\u4e00-\u9fff]{2}", t.strip())}
    spread2 = False
    if wide_name and lab2 and not spread_col0:
        lab2n = {_norm_alnum(x) for x in lab2}
        for l in bl_lines:
            if _norm_alnum(str(l.get("text") or "")) in lab2n and (l["bbox"][2] - l["bbox"][0]) * SCALE >= 3.0 * em:
                spread2 = True
                break
    for placed in dlaid:
        tds = []
        for c, cell in placed:
            inner = cell["inner"]
            if c in value_cols:
                cls = "tbl-r" if re.search(r"\d", cell["text"]) else "tbl-lh"
            elif c == 0 and spread_col0:
                cls = "tbl-c"
            elif (c == 0 and spread2 and cell.get("colspan", 1) == 1
                  and re.fullmatch(r"[\u4e00-\u9fff]{2}", cell["text"].strip())):
                cls = "tbl-l tbl-c2"
                t0 = cell["text"].strip()
                inner = f'<span class="lbl2"><i>{html.escape(t0[0])}</i><i>{html.escape(t0[1])}</i></span>'
            else:
                cls = "tbl-l"
            attrs = ""
            if cell.get("colspan", 1) > 1:
                attrs += f' colspan="{cell["colspan"]}"'
            if cell.get("rowspan", 1) > 1:
                attrs += f' rowspan="{cell["rowspan"]}"'
            tds.append(f'<td class="{cls}"{attrs}>{inner}</td>')
        tr_html.append("<tr>" + "".join(tds) + "</tr>")
    colgroup = "".join(f'<col style="width:{widths.get(c, width_px / ncols):.1f}px">' for c in range(ncols))
    table_html = (f'<table class="tbl" style="width:{width_px:.1f}px"><colgroup>{colgroup}</colgroup>'
                  f'<tbody>{"".join(tr_html)}</tbody></table>')
    return lead_html, table_html, trail_html, ncols, width_px


def group_orphan_table(lines: list[dict], rule: dict, cw_raw: float) -> dict | None:
    """未归属原生块的内容行若构成两列「条目 → 数值」表，则组装为合成表格（行对按 y 对齐）。"""
    if len(lines) < 4:
        return None
    ivs = sorted((l["bbox"][0], l["bbox"][2]) for l in lines)
    best_gap, cut = 0.0, None
    run_end = ivs[0][1]
    for x0, x1 in ivs[1:]:
        if x0 - run_end > best_gap:
            best_gap, cut = x0 - run_end, (run_end + x0) / 2.0
        run_end = max(run_end, x1)
    if cut is None or best_gap < 1.0 * cw_raw:
        return None
    left = [l for l in lines if (l["bbox"][0] + l["bbox"][2]) / 2 < cut]
    right = [l for l in lines if (l["bbox"][0] + l["bbox"][2]) / 2 >= cut]
    if not left or not right:
        return None
    used: set[int] = set()
    rows = []
    for a in sorted(left, key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2):
        cy = (a["bbox"][1] + a["bbox"][3]) / 2
        best, bd = None, None
        for b in right:
            if id(b) in used:
                continue
            c2 = (b["bbox"][1] + b["bbox"][3]) / 2
            d = abs(c2 - cy)
            if best is None or d < bd:
                best, bd = b, d
        if best is not None and bd is not None and bd <= 0.6 * cw_raw:
            used.add(id(best))
            rows.append([_mk_cell(a["text"]), _mk_cell(best["text"])])
        else:
            rows.append([_mk_cell(a["text"]), _mk_cell("")])
    for b in sorted(right, key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2):
        if id(b) not in used:
            rows.append([_mk_cell(""), _mk_cell(b["text"])])
    if len(rows) < 2:
        return None
    rows.sort(key=lambda r: 0)  # preserve y order from left scan + appended; fine
    bbox = [min(l["bbox"][0] for l in lines), min(l["bbox"][1] for l in lines),
            max(l["bbox"][2] for l in lines), max(l["bbox"][3] for l in lines)]
    return {"type": "table", "index": -1, "synthetic": True, "rows": rows,
            "source_lines": lines, "bbox_px": bbox, "text": ""}


def ensure_figure_asset(p: dict, b: dict) -> str:
    """按原生 image 块 bbox 从原扫描裁剪图版存独立图片文件，返回工作台相对 URL。"""
    stem = Path(p["scan"]).stem
    out = FIG_DIR / f"{stem}_img{b.get('index', 0)}.jpg"
    x0, y0, x1, y1 = [int(round(v)) for v in b["bbox_px"]]
    need = not out.exists()
    if not need:
        try:
            with Image.open(out) as im:
                need = im.size != (x1 - x0, y1 - y0)
        except Exception:
            need = True
    if need:
        with Image.open(LAB / p["scan"]) as im:
            im.convert("RGB").crop((x0, y0, x1, y1)).save(out, quality=88, optimize=True)
    return f"full_book_fig/{out.name}"


def sort_reading(lines: list[dict], band: float) -> list[dict]:
    """同一视觉行按 x 排序、行间按 y 排序：修正 OCR 行序中同排左右碎片颠倒。"""
    if len(lines) <= 1:
        return list(lines)
    ordered = sorted(lines, key=lambda l: (l["bbox"][1] + l["bbox"][3]) / 2)
    rows: list[list[dict]] = []
    for l in ordered:
        yc = (l["bbox"][1] + l["bbox"][3]) / 2
        if rows and abs(yc - (rows[-1][0]["bbox"][1] + rows[-1][0]["bbox"][3]) / 2) <= band:
            rows[-1].append(l)
        else:
            rows.append([l])
    return [l for row in rows for l in sorted(row, key=lambda x: x["bbox"][0])]


def table_colgroup(clean_html: str) -> tuple[int, str]:
    """由原生表格单元格文本长度确定列宽比例（内容驱动，不取扫描坐标）。"""
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", clean_html, re.I | re.S)
    ncols = max((len(re.findall(r"<t[dh]\b", r, re.I)) for r in rows), default=0)
    if ncols < 2:
        return ncols, ""
    weights = [1.0] * ncols
    for r in rows:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, re.I | re.S)
        for k, c in enumerate(cells[:ncols]):
            txt = re.sub(r"<[^>]+>", "", c).strip()
            weights[k] = max(weights[k], min(24.0, len(txt)))
    total = sum(weights)
    widths = [max(10.0, w / total * 100) for w in weights]
    s = sum(widths)
    widths = [w / s * 100 for w in widths]
    return ncols, "<colgroup>" + "".join(f'<col style="width:{w:.1f}%">' for w in widths) + "</colgroup>"


def cell_widths(text: str, target_em: float, fill: bool = True) -> list[float]:
    """汉字固定 1em；超出内容框的行从标点占格（0.5–1em）扣减，字距恒定。"""
    import unicodedata as ud
    n = len(text)
    pidx = [i for i, c in enumerate(text) if ud.category(c).startswith("P")]
    widths = [1.0] * n
    excess = n - target_em
    if excess > 0:
        cut = min(excess, 0.5 * len(pidx))
        if pidx:
            for i in pidx:
                widths[i] -= cut / len(pidx)
        rem = excess - cut
        if rem > 0:
            denom = n - cut
            widths = [w * target_em / denom for w in widths]
    elif excess < 0 and fill:
        add = -excess / n
        widths = [w + add for w in widths]
    return widths


def normalize_page_no(text: str) -> tuple[str, str | None]:
    """统一为 ·NN·；返回 (显示文本, 识别数字或 None)。"""
    digits = re.sub(r"\D", "", text)
    return (f"·{digits}·", digits) if digits else (text.strip(), None)


def _legacy_calibrate(pages: list[dict]) -> dict:
    """历史标定实现（仅作对照保留，不参与渲染）。"""
    body, base_xs, x1s, ws, gaps = [], [], [], [], []
    plain_first_y0, pageno_y1, title_y0, title_h, title_to_body = [], [], [], [], []
    fn_ratios, fn_gaps, idx_ratios, tbl_ratios, back_ratios, hdr_ratios, toc_gaps = [], [], [], [], [], [], []
    side_votes = collections.Counter()
    note_indents, note_ratios = [], []
    page_cw_ratios: list[tuple[int, float]] = []

    for p in pages:
        W, H = p["width"], p["height"]
        cls = page_class(p)
        L = [l for l in p["lines"] if l["channel"] == "ch"]
        T = [l for l in L if "title" in (l["block_type"] or "")]
        PN = [l for l in L if l["block_type"] == "page_number"]
        for pn in PN:
            pageno_y1.append(pn["bbox"][3])
            side_votes[(p["page"] % 2, pn["bbox"][0] < W / 2)] += 1
        if cls == "metadata":
            continue
        if cls == "back-matter":
            for l in L:
                if l["text"] and len(l["text"]) >= 3:
                    back_ratios.append((l["bbox"][2] - l["bbox"][0]) / len(l["text"]))
            continue
        body_L = [l for l in L if l["block_type"] == "text"]
        if not body_L:
            continue
        base_x = st.median(sorted(l["bbox"][0] for l in body_L)[:max(3, len(body_L) // 2)])
        ys = []
        long_r = []
        for l in L:
            x0, y0, x1, y1 = l["bbox"]
            ww, hh, c = x1 - x0, y1 - y0, len(l["text"])
            cw = ww / c if c else 0
            if l["block_type"] == "text" and cls != "toc" and c >= 18 and ww > 0.5 * W and 0.05 * H < y0 < 0.9 * H:
                body.append((ww, hh, c))
                base_xs.append(base_x)
                x1s.append(x1)
                ws.append(cw)
                ys.append((y0 + y1) / 2)
                long_r.append(cw)
            if cw > 0:
                if l["block_type"] == "page_footnote" and len(l["text"]) >= 10:
                    fn_ratios.append(cw)
                elif l["block_type"] == "index" and len(l["text"]) >= 10:
                    idx_ratios.append(cw)
                elif l["block_type"] == "table" and len(l["text"]) >= 3 and ww < 0.8 * W:
                    tbl_ratios.append(cw)
                elif l["block_type"] == "header" and len(l["text"]) >= 2:
                    hdr_ratios.append(cw)
        ys.sort()
        gaps += [b - a for a, b in zip(ys, ys[1:]) if 0.015 * H < b - a < 0.06 * H]
        if cls == "toc":
            iys = sorted((l["bbox"][1] + l["bbox"][3]) / 2 for l in L if l["block_type"] == "index")
            toc_gaps += [b - a for a, b in zip(iys, iys[1:]) if 0.015 * H < b - a < 0.06 * H]
        if long_r and cls == "body":
            page_cw_ratios.append((p["page"], st.median(long_r) / st.median(ws)))
        b0, b1 = min(l["bbox"][1] for l in body_L), max(l["bbox"][3] for l in body_L)
        # 只取页顶主标题（上 28% 纸面）标定标题间距，避免页中小标题污染天头与正文起点
        top_titles = [t for t in T if t["bbox"][1] < 0.28 * H and t["bbox"][1] < b0]
        if top_titles:
            t0, t1 = min(t["bbox"][1] for t in top_titles), max(t["bbox"][3] for t in top_titles)
            title_y0.append(t0)
            title_h.append(t1 - t0)
            if b0 > t1:
                title_to_body.append(b0 - t1)
        elif cls == "body" and b0 < 0.35 * H:
            plain_first_y0.append(b0)
        fn_L = [l for l in L if l["block_type"] == "page_footnote"]
        if fn_L:
            fn_gaps.append(min(l["bbox"][1] for l in fn_L) - b1)
        if cls == "body":
            seen = set()
            for l in body_L:
                k = l.get("block_index")
                if k in seen:
                    continue
                seen.add(k)
                dx = l["bbox"][0] - base_x
                if dx > 3 * st.median(ws) and l["text"]:
                    bw = (l["bbox"][2] - l["bbox"][0]) / len(l["text"])
                    if bw > 0:
                        note_indents.append(dx / bw)
                        note_ratios.append(bw / st.median(ws))

    pw, ph = round(pages[0]["width"] * SCALE, 2), round(pages[0]["height"] * SCALE, 2)
    cw_raw = st.median(ws)
    frame_w = round((st.median(x1s) - st.median(base_xs)) * SCALE, 2)
    font = round(frame_w / st.median([b[2] for b in body]), 2)
    title_ratio = round(st.median(title_h) / cw_raw, 3)
    title_font = round(font * title_ratio, 2)
    # 页级两档正文：全书绝大多数页字宽比≈1.0，少数密排页≈0.86（原书真实差异）
    dense_ratios = [r for _, r in page_cw_ratios if r < 0.92]
    dense_ratio = round(st.median(dense_ratios), 3) if dense_ratios else 1.0
    dense_font = round(font * dense_ratio, 2)
    # 小字档（出处/落款/脚注）全书唯一；由原生 page_footnote 与缩进出处的字宽比联合标定
    small_samples = [v / cw_raw for v in fn_ratios] + note_ratios
    small_ratio = round(st.median(small_samples), 3) if small_samples else 0.86
    small_font = round(font * small_ratio, 2)
    # 页面文字安全框：正文最低不得压过页码顶；全书一次标定唯一行距上限
    frame_top = st.median(plain_first_y0) * SCALE
    safe_h = st.median(pageno_y1) * SCALE - frame_top - 0.72 * font - 12.0
    lh_candidates = []
    for p in pages:
        if page_class(p) in {"cover", "metadata", "back-matter"}:
            continue
        L = [l for l in p["lines"] if l["channel"] == "ch"]
        nb = sum(1 for l in L if l["block_type"] in {"text", "header"})
        ni = sum(1 for l in L if l["block_type"] == "index")
        nt = sum(1 for l in L if l["block_type"] in {"doc_title", "paragraph_title"})
        tbls = [b for b in p["blocks"] if b["type"] == "table" and str(b.get("text") or "").startswith("<table")]
        ntr = sum(len(re.findall(r"<tr", str(b.get("text") or ""))) for b in tbls)
        units = nb + ni + 0.75 * ntr
        fixed = nt * (title_font + (st.median(title_to_body) * SCALE if title_to_body else 20.0)) + len(tbls) * 12.0
        if units > 0:
            lh_candidates.append((safe_h - fixed) / units)
    lh_scan = st.median(gaps) * SCALE
    lh_cap = min(lh_candidates) * 0.96 if lh_candidates else lh_scan
    line_height = round(min(lh_scan, lh_cap), 2)
    rule = {
        "scale": SCALE,
        "body_samples": len(body),
        "chars_per_line_med": st.median([b[2] for b in body]),
        "char_w_px": round(cw_raw, 2),
        "line_gap_px": round(st.median(gaps), 2),
        "font_px": font,
        "dense_font_px": dense_font,
        "dense_ratio": dense_ratio,
        "dense_threshold": 0.92,
        "dense_pages": [pg for pg, r in page_cw_ratios if r < 0.92],
        "small_font_px": small_font,
        "small_font_ratio": small_ratio,
        "line_height_px": line_height,
        "safe_content_px": round(safe_h, 2),
        "frame_width_px": frame_w,
        "paper_width_px": pw,
        "paper_height_px": ph,
        "frame_left_px": round((pw - frame_w) / 2, 2),
        "frame_right_px": round((pw - frame_w) / 2, 2),
        "frame_top_px": round(st.median(plain_first_y0) * SCALE, 2),
        "frame_bottom_px": round(ph - st.median(pageno_y1) * SCALE, 2),
        "indent_px": round(2 * font, 2),
        "para_gap_px": 0.0,
        "title_font_ratio": title_ratio,
        "title_font_px": title_font,
        # 统一天头：有标题页同样从版心顶部起排，避免标题绝对 y 重复下推整页压页码
        "title_gap_top_px": 0.0,
        "title_gap_bottom_px": round(st.median(title_to_body) * SCALE, 2) if title_to_body else 20.0,
        "pageno_bottom_px": 0.0,
        "footnote_font_ratio": round(st.median(fn_ratios) / cw_raw, 3) if fn_ratios else 1.0,
        "footnote_font_px": round(font * (st.median(fn_ratios) / cw_raw), 2) if fn_ratios else font,
        "footnote_gap_px": round(st.median(fn_gaps) * SCALE, 2) if fn_gaps else 20.0,
        "index_font_ratio": round(st.median(idx_ratios) / cw_raw, 3) if idx_ratios else 1.0,
        "index_font_px": round(font * (st.median(idx_ratios) / cw_raw), 2) if idx_ratios else font,
        "toc_line_height_px": line_height,
        "table_font_ratio": round(st.median(tbl_ratios) / cw_raw, 3) if tbl_ratios else 1.0,
        "table_font_px": round(font * (st.median(tbl_ratios) / cw_raw), 2) if tbl_ratios else font,
        "header_font_ratio": round(st.median(hdr_ratios) / cw_raw, 3) if hdr_ratios else 1.0,
        "back_font_ratio": round(st.median(back_ratios) / cw_raw, 3) if back_ratios else 1.0,
        "note_blocks": len(note_indents),
        "note_indent_em": round(st.median(note_indents), 1) if note_indents else 8.0,
        "note_font_ratio": round(st.median(note_ratios), 3) if note_ratios else 1.0,
        "note_font_px": round(font * (st.median(note_ratios) if note_ratios else 1.0), 2),
        # 页码位置奇偶规则：由原生 page_number 行相对页宽中线投票标定
        "pageno_even_pdf_left": bool(side_votes[(0, True)] > side_votes[(0, False)]),
        "pageno_odd_pdf_left": bool(side_votes[(1, True)] > side_votes[(1, False)]),
        "pageno_side_votes": {f"{k[0]}_{k[1]}": v for k, v in side_votes.items()},
        "col_count": 1,
    }
    return rule


def line_meta(l: dict, j: int) -> str:
    quad = ",".join(f"{q[0]:.0f},{q[1]:.0f}" for q in l["quad"])
    is_blk = l.get("origin") == "block"
    title = (f'原生块补行（行级 OCR 漏检）: {l["block_type"] or "未归属"} · {len(l["text"])} 字'
             if is_blk else
             f'原生: {l["block_type"] or "未归属"} / {l["channel"]} · {len(l["text"])} 字 · 置信度 {l["conf"]}')
    return (
        f'data-i="{j}" data-chars="{len(l["text"])}" '
        f'data-bbox="{",".join(str(round(v)) for v in l["bbox"])}" '
        f'data-quad="{quad}" data-ch="{l["channel"]}" '
        f'data-bt="{l["block_type"] or "unlabeled"}"'
        + (f' data-origin="block"' if is_blk else '')
        + f' data-txt="{html.escape(l["text"], quote=True)}" title="{title}"'
    )


def merged_line_meta(group: list[tuple[dict, int]]) -> str:
    """合并同一视觉行的多个 OCR 行，只输出一组规范属性，额外 quad 供多选高亮。"""
    first, j0 = group[0]
    quad = ",".join(f"{q[0]:.0f},{q[1]:.0f}" for q in first["quad"])
    extra = [";".join(",".join(f"{q[0]:.0f},{q[1]:.0f}" for q in l["quad"])
                      for l, _ in group[1:])] if len(group) > 1 else []
    txt = "  ".join(l["text"] for l, _ in group)
    return (
        f'data-i="{",".join(str(j) for _, j in group)}" data-chars="{sum(len(l["text"]) for l, _ in group)}" '
        f'data-bbox="{",".join(str(round(v)) for v in first["bbox"])}" '
        f'data-quad="{quad}"'
        + (f' data-extra-quads="{extra[0]}"' if extra else "")
        + f' data-ch="{first["channel"]}" data-bt="{first["block_type"] or "unlabeled"}"'
        f' data-txt="{html.escape(txt, quote=True)}"'
        f' title="原生合并 {len(group)} 行 · {sum(len(l["text"]) for l, _ in group)} 字 · 点击高亮全部原字框"'
    )


def render_body_line(l: dict, j: int, rule: dict, classes: list[str],
                     font_em: float = 1.0, target_em: float | None = None,
                     fill: bool = False) -> str:
    tgt = target_em if target_em is not None else rule["frame_width_px"] / rule["font_px"] / font_em
    ws = cell_widths(l["text"], tgt - (2.0 / font_em if "para-start" in classes else 0.0), fill=fill)
    txt = "".join(
        f'<span style="width:{w:.4f}em;flex:0 0 {w:.4f}em">{html.escape(ch)}</span>'
        for ch, w in zip(l["text"], ws)
    )
    return f'<div class="line cells {" ".join(classes)}" {line_meta(l, j)}>{txt}</div>'


def toc_dots_html(run: str, dot_pitch: float) -> str:
    """引导点串转 DOM：字符原样保留（可选中/复制/守恒），宽度按点数×标定点距定死，
    底色透明、由同一套点阵背景绘制（与 .toc-fill 完全同点距同相位），只改样式不改字。"""
    nd = sum(3 if c in "…⋯" else (1 if c in ".．" else 0) for c in run)
    if nd <= 0:
        return html.escape(run)
    return f'<span class="toc-dots" style="width:{nd * dot_pitch:.2f}px">{html.escape(run)}</span>'


def toc_text_html(s: str, dot_pitch: float) -> str:
    """目录行文字转 DOM：引导点串包成 .toc-dots（只做样式归一），其余字符原样保留。"""
    out: list[str] = []
    pos = 0
    for m in TOC_LEADER_RE.finditer(s):
        if m.start() > pos:
            out.append(html.escape(s[pos:m.start()]))
        out.append(toc_dots_html(m.group(), dot_pitch))
        pos = m.end()
    if pos < len(s):
        out.append(html.escape(s[pos:]))
    return "".join(out)


def merge_title_rows(p: dict, block_lines: dict, rule: dict) -> dict[tuple, list[dict]]:
    """全书统一的标题行预处理：合并同排碎片，并按几何+排版惯例判定标题层级。

    main     一级标题：位于页首标题带，下沉 title_top_px，大字号加粗
    subtitle 标题区附属行（署名/出处）：与正文同流，不额外留白
    compact  编号/附录条目：与正文同号加粗，上下不空行
    section  独立小节标题：与正文同号加粗，上下各空 paragraph_title_blank_px
    """
    main_lo = rule["title_top_px"] - 0.02 * rule["paper_height_px"]
    main_hi = rule["title_top_px"] + 0.025 * rule["paper_height_px"]
    zone_hi = (rule["title_top_px"] + 1.25 * rule["title_font_px"]
               + rule["title_gap_bottom_px"] + rule["normal_line_height_px"])
    numbered = re.compile(r"^\s*(附录|[0-9]+[\.、．])")
    band = 0.6 * rule["char_w_px"]
    ch_lines = [l for l in p["lines"] if l["channel"] == "ch"]
    pn_ids = {id(l) for l in ch_lines if is_page_number_line(p, l, rule)}
    raw: list[dict] = []
    for (bt, idx), bl in block_lines.items():
        if bt not in {"doc_title", "paragraph_title"}:
            continue
        bl = [l for l in bl if re.search(r"[\u4e00-\u9fff]", l["text"])]
        grouped: list[list[dict]] = []
        for l in sorted(bl, key=lambda x: (x["bbox"][1] + x["bbox"][3]) / 2):
            yc = (l["bbox"][1] + l["bbox"][3]) / 2
            if grouped and abs(yc - (grouped[-1][0]["bbox"][1] + grouped[-1][0]["bbox"][3]) / 2) <= band:
                grouped[-1].append(l)
            else:
                grouped.append([l])
        for g in grouped:
            g = sort_reading(g, band)
            raw.append({
                "key": (bt, idx), "bt": bt, "group": g,
                "text": "\u3000".join(l["text"].strip() for l in g),
                "y0": min(l["bbox"][1] for l in g) * SCALE,
            })
    raw.sort(key=lambda r: (r["y0"], r["group"][0]["bbox"][0]))
    # 一级标题必须是本页最早的内容行：前面已有正文的标题只能是文中标题
    first_content_y = min((l["bbox"][1] * SCALE for l in ch_lines
                           if id(l) not in pn_ids and l["text"]), default=0.0)
    main_key = None
    for i, r in enumerate(raw):
        in_main = (main_lo <= r["y0"] <= main_hi
                   and r["y0"] - first_content_y <= 0.02 * rule["paper_height_px"])
        in_zone = main_lo <= r["y0"] <= zone_hi
        if i == 0 and in_main:
            r["level"] = "main"
            main_key = r["key"]
        elif r["bt"] == "doc_title" or (main_key is not None and r["key"] == main_key):
            r["level"] = "main"
        elif main_key is not None and in_zone and len(r["text"]) <= 24 and not re.search(r"[。！？]", r["text"]):
            r["level"] = "subtitle"
        elif numbered.match(r["text"]):
            r["level"] = "compact"
        else:
            r["level"] = "section"
    out: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in raw:
        out[r["key"]].append(r)
    return out


def _render_cover_page(p: dict, rule: dict, lines: list[dict]) -> tuple[str, dict]:
    """封面页：四要素（刊头大字 / 主标题 / 署名行 / 出版社字标+横线）按封面模板绝对定位，
    纸面中心对齐（不跟随扫描横向漂移）；字号/字距/压缩比全部来自 inverse_layout 的扫描标定。
    全部 OCR 字符原样进入 DOM（守恒口径不变），seal 重复识别仍脱流为锚点。"""
    slots = cover_slots(p)
    H = p["height"]
    phv = round(H * SCALE, 2)
    idx = {id(l): j for j, l in enumerate(lines)}
    used: set[int] = set()
    flow: list[str] = []
    anchors: list[str] = []
    flow_lines = flow_chars = anchor_chars = titles = 0

    mast = "".join(
        f'<span class="cov cov-m" {line_meta(l, idx[id(l)])}><i>{html.escape(l["text"])}</i></span>'
        for l in slots["mast"])
    for l in slots["mast"]:
        used.add(id(l)); flow_lines += 1; flow_chars += len(l["text"])
    if mast:
        flow.append(f'<div class="cov-el cov-mast">{mast}</div>')

    for l in slots["title"]:
        cells = "".join(f'<span class="cov-tc"><i>{html.escape(ch)}</i></span>' for ch in l["text"])
        flow.append(f'<div class="cov-el cov cov-title" {line_meta(l, idx[id(l)])}>{cells}</div>')
        used.add(id(l)); flow_lines += 1; flow_chars += len(l["text"]); titles += 1

    aff_lines = rule.get("cover_aff_lines") or []
    for j, l in enumerate(slots["aff"]):
        cells = "".join(f'<span class="cov-ac"><i>{html.escape(ch)}</i></span>' for ch in l["text"])
        # 多行 aff 同槽时用各自墨迹量出的字号与相对中心距，避免全叠在 --cvacy 一条线上
        _al = aff_lines[j] if j < len(aff_lines) else None
        _sty = (f'top:calc({_al["cy_px"]:.2f}px - {_al["h_px"]:.2f}px / 2);'
                f'height:{_al["h_px"]:.2f}px;--cvafs:{_al["font_px"]:.3f}px;'
                f'--cvaadv:{_al["adv_px"]:.3f}px;--cvak:{_al["k"]:.3f}' if _al else "")
        flow.append(f'<div class="cov-el cov cov-aff" {line_meta(l, idx[id(l)])}'
                    + (f' style="{_sty}"' if _sty else "") + f'>{cells}</div>')
        used.add(id(l)); flow_lines += 1; flow_chars += len(l["text"])

    for l in slots["imp"]:
        cells = "".join(f'<span class="cov-w"><i>{html.escape(ch)}</i></span>' for ch in l["text"])
        flow.append(f'<div class="cov-el cov cov-imp" {line_meta(l, idx[id(l)])}>'
                    f'<div class="cov-rule"></div><div class="cov-words">{cells}</div></div>')
        used.add(id(l)); flow_lines += 1; flow_chars += len(l["text"])

    # 未进封面四要素的行（本册为 doc_title 的 seal 通道重复识别）→ 原位置锚点
    for j, l in enumerate(lines):
        if id(l) in used:
            continue
        anchor_chars += len(l["text"])
        anchors.append(
            f'<div class="anchor" {line_meta(l, j)} style="left:{l["bbox"][0] / p["width"] * 100:.2f}%;'
            f'top:{l["bbox"][1] * SCALE / phv * 100:.2f}%">{html.escape(l["text"][:18])}</div>')

    body = f'<div class="frame cls-cover">{"".join(flow)}</div>{"".join(anchors)}'
    bottom_px = round(rule["cover_imp_cy_px"] + rule["cover_imp_h_px"] / 2, 2)
    usable = rule["pageno_top_px"]
    stat = {
        "page": p["page"], "class": "cover",
        "has_doc_title": False, "top_px": 0.0, "ptitles": 0, "pn_label_recovered": False,
        "ocr_lines": len(lines), "ocr_chars": sum(len(l["text"]) for l in lines),
        "flow_lines": flow_lines, "table_lines": 0, "pageno_lines": 0,
        "anchor_lines": len(anchors),
        "restored_lines": flow_lines + len(anchors),
        "restored_chars": flow_chars + anchor_chars,
        "table_blocks": 0, "table_html_chars": 0,
        "footnote_lines": 0, "para_starts": 0, "titles": titles, "notes": 0,
        "page_label": "", "pageno_inferred": False,
        "max_line_width_err_em": 0.0, "max_tail_overflow_em": 0.0,
        "native_blocks": len(p["blocks"]),
        "block_reconciled": [l["text"] for l in reconciled_lines(p)],
        "body_font_px": rule["normal_font_px"], "page_cw_ratio": 1.0,
        "tier": "normal", "line_height_px": rule["normal_line_height_px"],
        "pred_height_px": bottom_px, "fill_ratio": round(bottom_px / usable, 3),
        "gap_to_pageno_px": round(usable - bottom_px, 1),
        "natural_end": False, "short_line_ratio": 0.0,
        "ch_ocr_sec": p["ch_ocr_sec"], "seal_ocr_sec": p["seal_ocr_sec"],
    }
    return body, stat


def render_page(p: dict, rule: dict, inferred_pageno: str | None) -> tuple[str, dict]:
    cls = page_class(p, rule)
    if cls == "cover" and rule.get("cover_page"):
        return _render_cover_page(p, rule, p["lines"])
    W, H = p["width"], p["height"]
    lines = p["lines"]
    ch_lines = [l for l in lines if l["channel"] == "ch"]
    cw_raw = rule["char_w_px"]
    # 页码行按全册统一规则识别（原生标签 + 页码带几何），不受 MinerU 偶发错标影响
    pn_ids = {id(l) for l in ch_lines if is_page_number_line(p, l, rule)}

    # 原生块按 y 排序（MinerU 2.0 的 blocks 非阅读顺序）
    blocks = sorted(p["blocks"], key=lambda b: (b["bbox_px"][1], b["bbox_px"][0]))
    block_lines: dict[tuple, list[dict]] = collections.defaultdict(list)
    for l in ch_lines:
        block_lines[(l["block_type"], l.get("block_index"))].append(l)
    cw_raw = rule["char_w_px"]
    for k in block_lines:
        block_lines[k] = sort_reading(block_lines[k], 0.6 * cw_raw)
    title_rows = merge_title_rows(p, block_lines, rule)
    has_doc_title = any(r["level"] == "main" for rows in title_rows.values() for r in rows)
    # 全册统一 frame 流起点：大标题的天头下沉由标题自身 margin-top 实测归属，
    # 不再把「标题是页首元素」的假设强加给标题上方还有内容的页（P51/P74/P80 根因）。
    top_px = rule["frame_top_px"]
    content_px = round(rule["pageno_top_px"] - top_px, 2)
    # 未归属任何原生块的高置信内容行（表格列头 / 图注 / 漏检的无框整表）：按位置归入宿主块或合成表格
    table_cap: dict[int, list[dict]] = collections.defaultdict(list)
    fig_cap: dict[int, list[dict]] = collections.defaultdict(list)
    orphan_ids: set[int] = set()
    consumed_ids: set[int] = set()  # 分支内实际渲染并计数的行（如封面图行）；未消费行落锚点
    tbl_hosts = [b for b in blocks if b["type"] == "table"]
    img_hosts = [b for b in blocks if b["type"] == "image"]
    free_orphans: list[dict] = []
    for l in nontext_orphan_lines(p):
        if id(l) in pn_ids:
            continue
        cx, cy = (l["bbox"][0] + l["bbox"][2]) / 2, (l["bbox"][1] + l["bbox"][3]) / 2
        host = None
        for b in tbl_hosts:
            x0, y0, x1, y1 = b["bbox_px"]
            if x0 <= cx <= x1 and y0 - 2.5 * cw_raw <= cy <= y1 + 0.5 * cw_raw:
                host = ("t", b.get("index"))
                break
        if host is None:
            for b in img_hosts:
                x0, y0, x1, y1 = b["bbox_px"]
                if x0 - cw_raw <= cx <= x1 + cw_raw and y0 - cw_raw <= cy <= y1 + 5.0 * cw_raw:
                    host = ("i", b.get("index"))
                    break
        if host is None:
            free_orphans.append(l)
        elif host[0] == "t":
            table_cap[host[1]].append(l)
            orphan_ids.add(id(l))
        else:
            fig_cap[host[1]].append(l)
            # 竖排图题（高 >> 宽）保留为锚点：横排 OCR 对旋转文字不可读，图题字句另取原生块 text
            if (l["bbox"][3] - l["bbox"][1]) <= 3.0 * max(1.0, l["bbox"][2] - l["bbox"][0]):
                orphan_ids.add(id(l))
    # ---------- 目录单元按 index 块归属：多节目录（每节一个 index 块）按块序穿插渲染 ----------
    toc_res = None
    toc_unit_owner: dict[int, int | None] = {}
    if any(b["type"] == "index" for b in blocks):
        toc_res = parse_toc(p, (p["width"] - rule["frame_width_scan_px"]) / 2,
                            rule["frame_width_scan_px"], cw_raw)
        idx_bs = [b for b in blocks if b["type"] == "index"]
        for u in toc_res["units"]:
            cy = u["row"]["cy"] if u["type"] == "row" else u["label"]["cy"]
            owner = None
            for ib in idx_bs:
                if ib["bbox_px"][1] <= cy <= ib["bbox_px"][3]:
                    owner = ib.get("index")
                    break
            if owner is None:
                owner = min(idx_bs, key=lambda ib: min(abs(cy - ib["bbox_px"][1]), abs(cy - ib["bbox_px"][3]))).get("index")
            toc_unit_owner[id(u)] = owner

    # 整版/旋转图版的竖排图题：未归属原生块的低置信竖排行（横排 OCR 读旋转文字不可靠），
    # 归入其所属 image 块作竖排图题（字句取原生 image 块 text；该 OCR 行仍留作锚点，不纠不删）。
    img_vcap: dict[int, list[dict]] = collections.defaultdict(list)
    for b in img_hosts:
        x0, y0, x1, y1 = b["bbox_px"]
        for l in ch_lines:
            if l.get("block_type") is not None or id(l) in pn_ids:
                continue
            bx0, by0, bx1, by1 = l["bbox"]
            if (by1 - by0) <= 3.0 * max(1.0, bx1 - bx0):
                continue
            cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
            if y0 <= cy <= y1 and x0 - 2.0 * cw_raw <= cx <= x1 + 2.0 * cw_raw:
                img_vcap.setdefault(b.get("index"), []).append(l)
                break
    # 其余未归属内容行：先试组成两列「条目 → 数值」合成表（MinerU 漏检的整张无框表）；
    # 组不成表的行各自生成占位块，按阅读顺序插入版面流，不再丢进噪声锚点。
    pseudo_blocks: list[dict] = []
    if free_orphans:
        synth = group_orphan_table(free_orphans, rule, cw_raw)
        if synth is not None:
            synth["source_lines"] = sort_reading(free_orphans, 0.6 * cw_raw)
            pseudo_blocks.append(synth)
        else:
            for k, l in enumerate(free_orphans):
                pseudo_blocks.append({"type": "_orphan", "index": -(k + 1), "bbox_px": l["bbox"],
                                      "line": l})
        orphan_ids |= {id(l) for l in free_orphans}
    if pseudo_blocks:
        blocks = sorted(list(blocks) + pseudo_blocks,
                        key=lambda b: (b["bbox_px"][1], b["bbox_px"][0]))

    def emit_cells(l: dict, cls: list[str], fs: float, tgt: float,
                   fill: bool = False, pad_em: float = 0.0,
                   meta_override: str | None = None, lh: float | None = None,
                   pad_px: float | None = None, center: bool = False,
                   mb: float = 0.0) -> str:
        """字格步进由基准字号 fs 定死为 px（位置/对齐不变）；字形大小独立由 --gs 倍率微调。

        lh：块级实测行距（混排字号区/诗页紧排）；pad_px：栏内按扫描 x 观测的绝对缩进；
        center：版心内居中（字距由扫描实测宽/标称字格宽标定，仅度量不作绝对位置）。
        """
        ws = cell_widths(l["text"], tgt, fill=False if center else fill)
        tracking = 1.0
        if center:
            nominal = sum(ws) * fs
            measured = (l["bbox"][2] - l["bbox"][0]) * SCALE
            tracking = max(0.95, min(1.25, measured / max(1.0, nominal)))
            cls = list(cls) + ["center-block"]
        txt = "".join(
            f'<span style="width:{w * fs * tracking:.4f}px;flex:0 0 {w * fs * tracking:.4f}px">'
            f'{html.escape(ch)}</span>'
            for ch, w in zip(l["text"], ws)
        )
        style = (f' style="--lfs:{fs:.3f}px;'
                 + (f'line-height:{lh:.2f}px;' if lh else '')
                 + (f'margin-bottom:{mb:.2f}px;' if mb else '')
                 + (f'padding-left:{pad_px:.2f}px' if pad_px is not None
                    else (f'padding-left:{pad_em * fs:.2f}px' if pad_em else '')) + '"')
        meta = meta_override or line_meta(l, lines.index(l))
        if center:
            meta += ' data-align="center"'
        if mb:
            meta += f' data-mb="{mb:.2f}"'
        return f'<div class="line cells {" ".join(cls)}" {meta}{style}>{txt}</div>'

    flow, footnotes, anchors, table_blocks = [], [], [], []
    table_html_chars = 0
    flow_lines = flow_chars = table_lines = table_chars = pageno_lines = pageno_chars = anchor_chars = 0
    toc_h = 0.0
    max_width_err = max_tail_overflow = 0.0
    para_starts = titles = notes = 0
    pageno_label = ""
    pageno_inferred = False

    pn_seen = [l for l in ch_lines if id(l) in pn_ids]
    if pn_seen:
        raw = " ".join(l["text"] for l in pn_seen)
        label, num = normalize_page_no(raw)
        if num is None and inferred_pageno:
            label, pageno_inferred = inferred_pageno, True
        pageno_label = label
        pageno_lines += len(pn_seen)
        pageno_chars += sum(len(l["text"]) for l in pn_seen)
    elif inferred_pageno and cls in {"body", "toc"}:
        # 页码行被 OCR 整行漏检时，按页序标定补推算页码并显式标记（data-inferred=1），
        # 不伪造 OCR 文本；同时让 .pageno 具备实际矩形，纳入压页码 DOM 实测。
        pageno_label, pageno_inferred = inferred_pageno, True

    body_L = [l for l in ch_lines if l["block_type"] == "text" and id(l) not in pn_ids]
    base_x = st.median(sorted(l["bbox"][0] for l in body_L)[:max(3, len(body_L) // 2)]) if body_L else 0.0
    # 页级档位：由逆向标定的两档字格中心判定，整页统一、零逐行缩放
    tier = classify_tier(p, rule)
    fr_raw = rule["frame_width_px"] / SCALE
    page_long = [((l["bbox"][2] - l["bbox"][0]) / len(l["text"])) / cw_raw
                 for l in body_L if len(l["text"]) >= 18 and (l["bbox"][2] - l["bbox"][0]) > 0.7 * fr_raw]
    page_ratio = st.median(page_long) if page_long else 1.0
    body_fs = rule["dense_font_px"] if tier == "dense" else rule["normal_font_px"]
    body_lh = rule["dense_line_height_px"] if tier == "dense" else rule["normal_line_height_px"]
    target_em = round(rule["frame_width_px"] / body_fs, 3)
    small_fs = rule["small_font_px"]
    small_lh = rule["small_line_height_px"]   # 脚注行距
    note_lh = rule["note_line_height_px"]     # 出处/落款小字行距
    small_tgt = round(rule["frame_width_px"] / small_fs, 3)

    def _frag_height(frag: str) -> float:
        """单个流元素的实际占位高（含显式 margin）；标题前空白归属与占位统计共用。"""
        h = 0.0
        if 'class="line title-sub' in frag:
            h += body_lh
        elif 'class="line ptitle' in frag:
            h += body_lh
            _mmt = re.search(r'data-mt="([\d.]+)"', frag)
            _mmb = re.search(r'data-mb="([\d.]+)"', frag)
            if _mmt and _mmb:
                h += float(_mmt.group(1)) + float(_mmb.group(1))
            elif "ptsec" in frag:
                h += rule["paragraph_title_blank_top_px"] + rule["paragraph_title_blank_bottom_px"]
        elif 'class="line cells' in frag:
            head = frag.split('class="line cells ', 1)[1][:40]
            h += note_lh if "note" in head else body_lh
            if "para-start" in head:
                h += rule["para_gap_px"]
            _mmb = re.search(r'data-mb="([\d.]+)"', frag)
            if _mmb:
                h += float(_mmb.group(1))
        elif 'class="line title' in frag:
            h += 1.25 * rule["title_font_px"]
            _mmt = re.search(r'style="[^"]*margin-top:([\d.]+)px', frag)
            if _mmt:
                h += float(_mmt.group(1))
            if "title-last" in frag:
                h += rule["title_gap_bottom_px"]
        elif 'class="line byline' in frag:
            h += 1.9 * body_fs
        elif 'class="line header' in frag:
            h += 1.8 * rule["header_font_ratio"] * rule["normal_font_px"]
        elif 'class="hdr-wrap hdr-inline' in frag or 'class="hdr-wrap hdr-ptsec' in frag:
            h += body_lh
            _mmt = re.search(r'margin-top:([\d.]+)px', frag)
            _mmb = re.search(r'margin-bottom:([\d.]+)px', frag)
            if _mmt:
                h += float(_mmt.group(1))
            if _mmb:
                h += float(_mmb.group(1))
        elif 'class="hdr-wrap' in frag:
            h += 1.8 * rule["header_font_ratio"] * rule["normal_font_px"] + 0.85 * body_fs
        elif 'class="cols2"' in frag:
            m = re.search(r'data-h="([\d.]+)"', frag)
            h += float(m.group(1)) if m else 0.0
        elif 'class="native-table' in frag:
            if 'fig-plate' in frag:
                return 0.0  # 整版图绝对定位在纸面，不占正文流高度
            m = re.search(r'data-h="([\d.]+)"', frag)
            h += float(m.group(1)) if m else 0.0
        elif 'class="line cover-line' in frag:
            h += 3.4 * rule["normal_font_px"]
        elif 'class="line fig-cap' in frag or 'class="line orphan-line' in frag:
            h += rule["normal_font_px"] * 1.62
        elif 'class="line meta-line' in frag:
            h += rule["code_line_height_px"]
        elif 'class="line bm-line' in frag:
            h += 1.45 * rule["back_font_ratio"] * rule["normal_font_px"]
        return round(h, 2)

    small_txt = re.compile(r"摘译自|摘译|译组|翻译|整理|讲话|电\)|电）|评论员|季刊|月刊|周刊|时报|《[^》]{1,30}》\s*[)）]|译\s*[)）]")

    small_open = re.compile(r"^\s*[（(\[〔【]")

    def is_centered_short(l: dict) -> bool:
        """版心内居中短行：宽<55%版心、中心±2.5%版心、无句读逗号（排除正文折行）。"""
        if l["channel"] != "ch" or l.get("block_type") != "text" or id(l) in pn_ids:
            return False
        txt = l["text"].strip()
        if len(txt) < 2 or re.search(r"[。！？，、；：&]", txt):
            return False
        w = l["bbox"][2] - l["bbox"][0]
        c = (l["bbox"][0] + l["bbox"][2]) / 2
        return 0.08 * W < w < 0.55 * W and abs(c - W / 2) < 0.025 * W

    def is_small_block(bl: list[dict]) -> bool:
        if not bl:
            return False
        txt = " ".join(l["text"] for l in bl)
        has_sentence_end = bool(re.search(r"[。！？]", txt))
        starts_bracket = bool(small_open.match(bl[0]["text"]))
        ends_bracket = txt.rstrip().endswith((")", "）", "]", "〕", "】"))
        # 出处/落款整块：括号包裹 + 出处信号 + 不含正文句末标点
        if (starts_bracket or ends_bracket) and small_txt.search(txt) and not has_sentence_end and len(bl) <= 4:
            return True
        # 横排分离署名碎片（如 p4「闪」「熙」）
        if len(bl) <= 3 and all(0 < len(l["text"].strip()) <= 2 for l in bl) and not re.search(r"[。！？，、]", txt):
            return True
        # 几何兜底：整块相对本页正文明显缩进且字格明显更窄，且非正文句
        b0 = bl[0]["bbox"][0] - base_x
        cw_b = st.median([(l["bbox"][2] - l["bbox"][0]) / len(l["text"]) / cw_raw
                          for l in bl if l["text"]]) if bl else 1.0
        return (not has_sentence_end and b0 > 3.0 * cw_raw and cw_b < 0.92 * page_ratio)

    # 连续单行 text 块按视觉同类合并：MinerU 把同一署名/出处拆成多块时，不撕裂其对齐与样式。
    # 只改渲染视图的块分组，原始 lines/blocks 与守恒计数完全不动。
    merged_blocks: list[dict] = []
    note_step = note_lh / SCALE
    for b in blocks:
        if (merged_blocks and b["type"] == "text" and merged_blocks[-1]["type"] == "text"
                and len(block_lines.get(("text", b.get("index")), [])) == 1
                and len(block_lines.get(("text", merged_blocks[-1].get("index")), [])) <= 3):
            prev = merged_blocks[-1]
            pl = block_lines[("text", prev.get("index"))]
            cl = block_lines[("text", b.get("index"))]
            a, c = pl[-1], cl[0]
            dy = c["bbox"][1] - a["bbox"][3]
            if 0.25 * note_step <= dy <= 1.45 * note_step:
                same_center = is_centered_short(a) and is_centered_short(c)
                note_cont = (is_small_block(pl) and len(c["text"]) <= 40
                             and not re.search(r"[。！？]", c["text"])
                             and not all(is_centered_short(l) for l in pl))
                if same_center or note_cont:
                    prev["bbox_px"] = (min(prev["bbox_px"][0], b["bbox_px"][0]),
                                       min(prev["bbox_px"][1], b["bbox_px"][1]),
                                       max(prev["bbox_px"][2], b["bbox_px"][2]),
                                       max(prev["bbox_px"][3], b["bbox_px"][3]))
                    block_lines[("text", prev.get("index"))] = pl + cl
                    block_lines[("text", b.get("index"))] = pl + cl
                    continue
        merged_blocks.append(b)
    blocks = merged_blocks

    # 页面级：所有 section 级题行（含各块）的行 id，用于空白归属判定
    _sec_line_ids = {id(_l) for _rows in title_rows.values() for _r in _rows
                     if _r["level"] == "section" for _l in _r["group"]}
    def _pt_margins(g: list[dict], first: bool, last: bool, first_elem: bool) -> tuple[float, float]:
        # 文中标题上下空白逐题实测。.frame 是 flex 流，margin 不折叠：相邻两行之间的
        # 空白必须只归属一侧，否则双计（P45/P67 教训）。归属规则（全书统一）：
        #   题行与下邻行之间的空白 → 归本题行 mb（即使下邻是另一题行也由本行实测拥有）；
        #   题行与上邻行之间的空白 → 上邻是 ptsec 题行（其 mb 已拥有）或 doc_title
        #     （其 --tb 已拥有）则本题 mt=0；上邻是正文行则本题 mt 实测。
        # 邻行池 = 本页 ch 行中 text / paragraph_title / doc_title 块、非页码、非本组、含汉字；
        # 实测 = 中线距 − 上下两行盒高之半和，clamp [0, 2×行距]；无干净邻行回退全书标定值。
        # 同块相邻行参与邻行搜索（两行题的行间只留行盒堆叠差），本组行排除。
        _tf = rule["paragraph_title_blank_top_px"]
        _bf = rule["paragraph_title_blank_bottom_px"]
        if not first and not last:
            return 0.0, 0.0
        _own = {id(l) for l in g}
        tyc = (min(l["bbox"][1] for l in g) + max(l["bbox"][3] for l in g)) / 2

        def _h(l: dict) -> float:
            return 1.25 * rule["title_font_px"] if l["block_type"] == "doc_title" else body_lh

        _cands = [l for l in ch_lines
                  if id(l) not in pn_ids and id(l) not in _own
                  and l["block_type"] in ("text", "paragraph_title", "doc_title")
                  and re.search(r"[\u4e00-\u9fff]", l["text"])]
        _mt, _mb = 0.0, 0.0
        if first:
            _prev = max((_l for _l in _cands if (_l["bbox"][1] + _l["bbox"][3]) / 2 < tyc),
                        key=lambda _l: (_l["bbox"][1] + _l["bbox"][3]) / 2, default=None)
            if _prev is None:
                # 无上邻行：本题是页面首个流元素时直接实测框顶→题顶（首元素回退全书值
                # 会把页首题推得过低，P70 教训）；上方还有非池元素（页眉等）则保守回退
                _hl = max(0.0, (body_lh - body_fs * rule.get("glyph_scale", 1.0)) / 2)
                _mt = (round(max(0.0, min(l["bbox"][1] for l in g) * SCALE - top_px - _hl), 2)
                       if first_elem else _tf)
            elif id(_prev) in _sec_line_ids or _prev["block_type"] == "doc_title":
                _mt = 0.0  # 空白归上邻的 mb / --tb，防双计
            else:
                _pcy = (_prev["bbox"][1] + _prev["bbox"][3]) / 2
                _mt = round(min(2.0 * body_lh, max(0.0, (tyc - _pcy) * SCALE - _h(_prev) / 2 - body_lh / 2)), 2)
        if last:
            _next = min((_l for _l in _cands if (_l["bbox"][1] + _l["bbox"][3]) / 2 > tyc),
                        key=lambda _l: (_l["bbox"][1] + _l["bbox"][3]) / 2, default=None)
            if _next is None:
                _mb = _bf
            else:
                _ncy = (_next["bbox"][1] + _next["bbox"][3]) / 2
                _mb = round(min(2.0 * body_lh, max(0.0, (_ncy - tyc) * SCALE - body_lh / 2 - _h(_next) / 2)), 2)
        return _mt, _mb

    # ---------- 页级特例类（确定性判定，全书规则族的一员，非逐页打补丁） ----------
    # (a) 双栏诗页：正文行全部无宽行且行左缘双簇分离 → 左右两栏各自成栏流（诗页两栏排版）。
    # (b) 图文并排页：竖长图版与全部 text 块横向分离 → 文本进窄栏容器、图走 fig-plate（半版照片页）。
    _pt_blocks = [b for b in blocks if b["type"] == "text"]
    _tlines = [l for b in _pt_blocks for l in block_lines.get(("text", b.get("index")), [])
               if l["text"].strip()]
    page_special: dict | None = None
    _plate_imgs = [b for b in blocks if b["type"] == "image"
                   and (b["bbox_px"][3] - b["bbox_px"][1]) * SCALE > 0.45 * rule["paper_height_px"]]
    if _tlines and len(_tlines) >= 8 and not any(
            len(l["text"]) >= 14 and (l["bbox"][2] - l["bbox"][0]) > 0.55 * p["width"] for l in _tlines):
        xs = sorted(l["bbox"][0] for l in _tlines)
        _lo, _hi, _low = _two_means(xs)
        if _hi - _lo > 1.5 * cw_raw and 4 <= len(_low) <= len(xs) - 4:
            _cut = sorted(xs)[len(_low)]
            _lft = [l for l in _tlines if l["bbox"][0] < _cut]
            _rgt = [l for l in _tlines if l["bbox"][0] >= _cut]
            # 真双栏必须有栏间沟：左栏右缘中位数止于右栏起点之前。
            # 首行缩进与正栏共右缘、x 区间全面交叉，不构成第二栏（P21 教训）；
            # 真诗页两栏仅有个别长行越界（P44 左簇交叉 8%，中位数通过）
            if _lft and _rgt and st.median([l["bbox"][2] for l in _lft]) < min(l["bbox"][0] for l in _rgt):
                page_special = {"mode": "verse2col", "cut": _cut}
    if page_special is None and _plate_imgs:
        _img = _plate_imgs[0]
        ix0, iy0, ix1, iy1 = _img["bbox_px"]

        def _blk_rng(b: dict) -> tuple[float, float, float, float]:
            ls = [l for l in block_lines.get((b["type"], b.get("index")), []) if l["text"].strip()]
            if not ls:
                return (0, 0, 0, 0)
            return (min(l["bbox"][0] for l in ls), min(l["bbox"][1] for l in ls),
                    max(l["bbox"][2] for l in ls), max(l["bbox"][3] for l in ls))
        _side = [b for b in blocks if b["type"] in ("text", "paragraph_title")
                 and (lambda r: r[3] > iy0 and r[1] < iy1
                      and (r[2] < ix0 - 0.1 * cw_raw or r[0] > ix1 + 0.1 * cw_raw))(_blk_rng(b))]
        _side_txt = [b for b in _side if b["type"] == "text"]
        _side_n = sum(1 for b in _side
                      for l in block_lines.get((b["type"], b.get("index")), []) if l["text"].strip())
        if _side_txt and (len(_side_txt) == len(_pt_blocks) or _side_n >= 6):
            # 旁图文字栏：与图版横向分离的块（缓冲 0.1cw 仅容扫描噪动）。整页旁栏
            # （全部文字块在旁）与图上/下方带通栏块的页（P71）同属一类，通栏块留流
            page_special = {"mode": "sidecol", "img": _img, "side_ids": [id(b) for b in _side]}

    def _render_vcol(col_lines: list[dict], pitch: float, fs: float,
                     bold_ids: set[int] | None = None,
                     top_override: float | None = None) -> tuple[str, float]:
        """栏流：栏内行按扫描 x 观测缩进、实测行距排；返回 (html, 首行 top)。"""
        cx0 = min(l["bbox"][0] for l in col_lines) * SCALE
        cx1 = max(l["bbox"][2] for l in col_lines) * SCALE
        width = max(60.0, cx1 - cx0)
        items = []
        for l in sorted(col_lines, key=lambda x: x["bbox"][1]):
            tgt = max(4.0, width / fs)
            pad = l["bbox"][0] * SCALE - cx0
            cls = ["verse", "ptv"] if bold_ids and id(l) in bold_ids else ["verse"]
            items.append(emit_cells(l, cls, fs, tgt, fill=False,
                                    pad_px=pad, lh=pitch))
        top = (top_override if top_override is not None
               else min(l["bbox"][1] for l in col_lines) * SCALE - top_px)
        return (f'<div class="vcol" style="left:{cx0 - rule["frame_left_px"]:.1f}px;'
                f'top:{top:.1f}px;width:{width:.1f}px">' + "".join(items) + "</div>"), top

    special_member_ids: set[int] = set()
    special_emitted = False
    special_html = ""
    special_h = 0.0
    if page_special is not None:
        if page_special["mode"] == "verse2col":
            # 成员 = 全部正文块 + 版心内小节题（如「合唱:」）；页面大题（在全部正文行之前）不进栏
            _first_ty = min(l["bbox"][1] for l in _tlines)
            for b in blocks:
                if b["type"] == "text":
                    special_member_ids.add(id(b))
                elif b["type"] == "paragraph_title":
                    r = [l["bbox"][1] for l in block_lines.get(("paragraph_title", b.get("index")), [])
                         if l["text"].strip()]
                    if r and min(r) > _first_ty:
                        special_member_ids.add(id(b))
            _mlines = [l for b in blocks if id(b) in special_member_ids
                       for l in block_lines.get((b["type"], b.get("index")), [])]
            _pt_line_ids = {id(l) for b in blocks
                            if b["type"] == "paragraph_title" and id(b) in special_member_ids
                            for l in block_lines.get(("paragraph_title", b.get("index")), [])}
            _ys = sorted((l["bbox"][1] + l["bbox"][3]) / 2 for l in _mlines if l["text"].strip())
            _g = [b2 - a2 for a2, b2 in zip(_ys, _ys[1:]) if 55 < b2 - a2 < 140]
            _pitch = round(st.median(_g) * SCALE, 2) if len(_g) >= 4 else body_lh
            _cut = page_special["cut"]
            _left = [l for l in _mlines if l["bbox"][0] < _cut]
            _right = [l for l in _mlines if l["bbox"][0] >= _cut]
            col_a, _ta = _render_vcol(_left, _pitch, body_fs, bold_ids=_pt_line_ids)
            col_b, _tb = _render_vcol(_right, _pitch, body_fs, bold_ids=_pt_line_ids)
            special_h = max(len(_left), len(_right)) * _pitch
            special_html = (f'<div class="cols2" data-h="{special_h:.1f}" '
                            f'style="height:{special_h:.1f}px">{col_a}{col_b}</div>')
        else:  # sidecol：旁图文字进正文流栏容器（与 verse2col 同源栏流模型）。
            # 扫描坐标只用于分栏归属、栏宽/缩进与实测行距；栏内按流排，图上/下方通栏块
            # 按原块序正常穿插，不用扫描绝对位置、不复刻扫描漂移
            for b in blocks:
                if id(b) in page_special.get("side_ids", ()):
                    special_member_ids.add(id(b))
            _mlines = [l for b in blocks if id(b) in special_member_ids
                       for l in block_lines.get((b["type"], b.get("index")), [])
                       if id(l) not in pn_ids and l["text"].strip()]
            _cws = [(l["bbox"][2] - l["bbox"][0]) / len(l["text"]) for l in _mlines if len(l["text"]) >= 6]
            _fs = body_fs
            if len(_cws) >= 3:
                bcw = st.median(_cws)
                if abs(bcw - rule["dense_cw_scan_px"]) < abs(bcw - rule["normal_cw_scan_px"]):
                    _fs = rule["dense_font_px"]
            _pt_ids = {id(l) for b in blocks if b["type"] == "paragraph_title"
                       and id(b) in special_member_ids
                       for l in block_lines.get(("paragraph_title", b.get("index")), [])}
            _ys = sorted((l["bbox"][1] + l["bbox"][3]) / 2 for l in _mlines)
            _g = [b2 - a2 for a2, b2 in zip(_ys, _ys[1:]) if 40 < b2 - a2 < 140]
            _pitch = round(st.median(_g) * SCALE, 2) if len(_g) >= 4 else body_lh
            col, _top = _render_vcol(_mlines, _pitch, _fs, bold_ids=_pt_ids, top_override=0.0)
            special_h = len(_mlines) * _pitch
            special_html = f'<div class="cols2" data-h="{special_h:.1f}" style="height:{special_h:.1f}px">{col}</div>'
        for b in blocks:
            if id(b) in special_member_ids:
                for l in block_lines.get((b["type"], b.get("index")), []):
                    special_member_ids.add(id(l))

    for b in blocks:
        bt = b["type"]
        bl = [l for l in block_lines.get((bt, b.get("index")), []) if id(l) not in pn_ids]
        if bt == "page_number":
            continue  # 已由全书统一页码识别处理（含标签错分为 text 的页码行）
        if bt == "footer":
            # 原生 footer 块位于页码带以下（扫描页边残影），非正文内容，保留为锚点
            continue
        if bt == "equation":
            # 原生 equation 块若内容是出处/落款小字（版式模型误判公式），按小字行排入正文；
            # 否则仍保留为锚点
            if is_small_block(bl):
                for l in bl:
                    tgt = small_tgt - rule["note_indent_em"]
                    flow.append(emit_cells(l, ["note"], small_fs, tgt, fill=False,
                                           pad_em=rule["note_indent_em"]))
                    orphan_ids.add(id(l))
                    flow_lines += 1
                    flow_chars += len(l["text"])
            continue
        if bt == "_orphan":
            l = b["line"]
            flow.append(f'<div class="line orphan-line" {line_meta(l, lines.index(l))}>'
                        f'{html.escape(l["text"])}</div>')
            flow_lines += 1
            flow_chars += len(l["text"])
            continue
        if bt == "table":
            bbox_attr = ",".join(str(round(v)) for v in b["bbox_px"])
            if b.get("synthetic"):
                rows = b.get("rows", [])
                bl_tbl = [l for l in b.get("source_lines", []) if id(l) not in pn_ids]
                clean, html_chars = "", 0
                caps = []
                spread = False
            else:
                clean, html_chars = sanitize_table(str(b.get("text") or ""))
                rows = parse_table_rows(clean) if clean.startswith("<table") else []
                bl_tbl = bl
                caps = sort_reading(table_cap.get(b.get("index"), []), 0.6 * cw_raw)
                spread = table_spread_col0(bl, rule)
            tlh = ((rule.get("table_block_line_height_px") or {}).get(f"{p['page']}:{b.get('index')}")
                   or rule["table_line_height_px"])
            if rows or caps:
                cap_html = ""
                if caps:
                    # 表上方列头（原书无框表的分栏题头，黑体）：按扫描水平位置分左右半区居中显示
                    mid_x = (b["bbox_px"][0] + b["bbox_px"][2]) / 2
                    spans = []
                    for l in caps:
                        cx = (l["bbox"][0] + l["bbox"][2]) / 2
                        half = " cap-l" if cx < mid_x else " cap-r"
                        spans.append(f'<span class="cap-half{half}" {line_meta(l, lines.index(l))}>'
                                     f'{html.escape(l["text"])}</span>')
                    cap_html = '<div class="table-cap">' + "".join(spans) + "</div>"
                    table_chars += sum(len(l["text"]) for l in caps)
                    table_lines += len(caps)
                lead, tbl_html, trail, ncols, width = build_table_fragment(rows, bl_tbl, rule, spread)
                if b.get("synthetic"):
                    nlines = tbl_html.count("<tr>") + lead.count("<div") + trail.count("<div")
                    est_h = nlines * tlh + 4.0
                else:
                    # 原生表高度取原生 table 块 bbox 高（含题名多行折行后的实际表高），不逐行估算
                    est_h = ((b["bbox_px"][3] - b["bbox_px"][1]) * SCALE
                             + (rule["normal_font_px"] * 1.45 if caps else 0.0) + 4.0)
                tbl_txt = html.escape(re.sub(r"<[^>]+>", " ", lead + tbl_html + trail)
                                      .strip(), quote=True)
                tbl_txt = re.sub(r"\s+", " ", tbl_txt)
                flow.append(f'<div class="native-table" data-bt="table" data-block-bbox="{bbox_attr}" '
                            f'data-html-chars="{html_chars}" data-h="{est_h:.1f}" data-txt="{tbl_txt}" '
                            f'style="--tblh:{tlh}px">'
                            f'{cap_html}{lead}{tbl_html}{trail}</div>')
                table_blocks.append(b.get("index"))
                table_html_chars += html_chars
            table_lines += len(bl_tbl)
            table_chars += sum(len(l["text"]) for l in bl_tbl)
            continue
        if bt == "page_footnote":
            for k, l in enumerate(bl):
                last = k == len(bl) - 1
                footnotes.append(emit_cells(l, ["fn"], small_fs, small_tgt, fill=not last))
                flow_lines += 1
                flow_chars += len(l["text"])
            continue
        if bt == "index":
            # 目录页按块归属渲染：一页可有多个 index 块（多节目录），parse_toc 整页解析一次，
            # 单元按 y 归属各自 index 块、随块序穿插渲染（修复多节目录顺序错位与重复计数）
            res = toc_res
            units = [u for u in res["units"] if toc_unit_owner.get(id(u)) == b.get("index")]
            if not units:
                continue
            # 视觉行成排 → 一级条目（左题名 + 引导点 + 右对齐作者/页码）/ 二级来源行 / 小资料盒装块
            heavy = set(rule.get("toc_heavy_rows", {}).get(str(p["page"]), []))

            def toc_meta(frags: list[dict]) -> str:
                if len(frags) == 1:
                    return line_meta(frags[0], lines.index(frags[0]))
                return merged_line_meta([(l, lines.index(l)) for l in frags])

            def toc_row_html(r: dict, extra_cls: list[str]) -> str:
                lv = {"entry": "lv1", "source": "lv2", "boxline": "lv3"}[r["kind"]]
                cls = ["toc-row", lv] + extra_cls
                if r["kind"] == "entry" and r["text"] in heavy:
                    cls.append("toc-heavy")
                if r.get("wrap"):
                    cls.append("toc-wrap")
                # 行内弹性结构：[主文] [OCR 引导点串（可裁短）] [CSS 点线填充（可伸缩）] [右对齐尾块]
                left, right = r["left"], r["right"]
                parts: list[str] = []
                if r["kind"] == "source":
                    m = TOC_LEADER_RE.match(right)
                    if m:
                        parts.append(toc_dots_html(m.group(), rule["toc_dot_pitch_px"]))
                        right = right[m.end():]
                    parts.append('<span class="toc-fill"></span>')
                    if right:
                        parts.append(f'<span class="toc-tail">{html.escape(right)}</span>')
                elif right:
                    m = re.search(r"[.．…⋯]+$", left)
                    main, dotrun = (left[:m.start()], m.group()) if m else (left, "")
                    m2 = TOC_LEADER_RE.match(right)
                    if m2:
                        dotrun += m2.group()
                        right = right[m2.end():]
                    if main:
                        parts.append(f'<span class="toc-main">{toc_text_html(main, rule["toc_dot_pitch_px"])}</span>')
                    if dotrun:
                        parts.append(toc_dots_html(dotrun, rule["toc_dot_pitch_px"]))
                    parts.append('<span class="toc-fill"></span>')
                    if right:
                        parts.append(f'<span class="toc-tail">{html.escape(right)}</span>')
                else:
                    parts.append(f'<span class="toc-main">{html.escape(left)}</span>')
                return f'<div class="{" ".join(cls)}" {toc_meta(r["frags"])}>{"".join(parts)}</div>'

            for u in units:
                gap_cls = ["toc-gap"] if u["gap_before"] else []
                if u["type"] == "row":
                    r = u["row"]
                    flow.append(toc_row_html(r, gap_cls))
                    flow_lines += len(r["frags"])
                    flow_chars += sum(len(l["text"]) for l in r["frags"])
                    toc_h += rule["toc_line_height_px"] + (rule["toc_group_gap_px"] if u["gap_before"] else 0.0)
                else:
                    lb = u["label"]
                    rows_html = "".join(toc_row_html(r, []) for r in u["rows"])
                    flow.append(
                        f'<div class="toc-box{" toc-gap" if u["gap_before"] else ""}">'
                        f'<div class="toc-tag" {toc_meta(lb["frags"])}><span>{html.escape(lb["text"])}</span></div>'
                        f'<div class="toc-boxbody">{rows_html}</div></div>')
                    flow_lines += len(lb["frags"])
                    flow_chars += sum(len(l["text"]) for l in lb["frags"])
                    for r in u["rows"]:
                        flow_lines += len(r["frags"])
                        flow_chars += sum(len(l["text"]) for l in r["frags"])
                    toc_h += (rule["toc_line_height_px"] * len(u["rows"])
                              + (rule["toc_group_gap_px"] if u["gap_before"] else 0.0))
            continue
        if bt == "header":
            cjk = [l for l in bl if re.search(r"[\u4e00-\u9fff]", l["text"])]
            primary = max(cjk, key=lambda x: sum(1 for c in x["text"] if "\u4e00" <= c <= "\u9fff")) if cjk else None
            if primary is not None:
                # 栏目标签版式：扫描标定分类（花边框楷体 / 黑体粗条 / 楷体横题），只分类不改字
                hstyle = ((rule.get("header_styles") or {}).get(f"{p['page']}:{b.get('index')}")
                          or (rule.get("header_styles") or {}).get(str(p["page"]), {})).get("style", "kai")
                meta = line_meta(primary, lines.index(primary))
                txt = html.escape(primary["text"])
                # 栏头与正文同在统一流中；标题前留白由大标题 margin-top 实测归属，
                # 不再按扫描位绝对定位（P114 补丁升格为全册流模型）。
                if hstyle == "box":
                    flow.append(f'<div class="hdr-wrap"><span class="hdr-box" {meta}>{txt}</span></div>')
                elif hstyle == "heavy":
                    flow.append(f'<div class="line header hdr-heavy" {meta}>{txt}</div>')
                else:
                    flow.append(f'<div class="line header hdr-kai" {meta}>{txt}</div>')
                flow_lines += 1
                flow_chars += len(primary["text"])
            continue
        if bt == "code":
            cdlh = rule["code_line_height_px"]
            cdf = rule["code_font_px"]
            byc: list[list[dict]] = []
            for l in bl:
                yc = (l["bbox"][1] + l["bbox"][3]) / 2
                if byc and abs(yc - (byc[-1][0]["bbox"][1] + byc[-1][0]["bbox"][3]) / 2) <= 0.6 * cw_raw:
                    byc[-1].append(l)
                else:
                    byc.append([l])
            for seq in byc:
                seq = sort_reading(seq, 0.6 * cw_raw)
                if len(seq) == 1:
                    l = seq[0]
                    flow.append(f'<div class="line meta-line" {line_meta(l, lines.index(l))}>'
                                f'{html.escape(l["text"])}</div>')
                else:
                    parts, prev = [], None
                    for l in seq:
                        if prev is not None:
                            gap = (l["bbox"][0] - prev["bbox"][2]) * SCALE
                            parts.append(" " * max(1, int(round(gap / (cdf * 0.5)))))
                        parts.append(l["text"])
                        prev = l
                    meta = merged_line_meta([(l, lines.index(l)) for l in seq])
                    flow.append(f'<div class="line meta-line" {meta}>{html.escape("".join(parts))}</div>')
                flow_lines += len(seq)
                flow_chars += sum(len(l["text"]) for l in seq)
            continue
        if bt == "image":
            if cls == "cover" and bl:
                # 封面「摘 / 译」为同一视觉行的两个大字，按行合并居中展示
                grouped: list[list[dict]] = []
                for l in bl:
                    yc = (l["bbox"][1] + l["bbox"][3]) / 2
                    if grouped and abs(yc - (grouped[-1][0]["bbox"][1] + grouped[-1][0]["bbox"][3]) / 2) <= 0.6 * cw_raw:
                        grouped[-1].append(l)
                    else:
                        grouped.append([l])
                for g in grouped:
                    g = sort_reading(g, 0.6 * cw_raw)
                    meta = merged_line_meta([(l, lines.index(l)) for l in g])
                    flow.append(f'<div class="line cover-line" {meta}>{html.escape("  ".join(l["text"] for l in g))}</div>')
                    flow_lines += len(g)
                    flow_chars += sum(len(l["text"]) for l in g)
                    consumed_ids.update(id(l) for l in g)
            else:
                x0, y0, x1, y1 = b["bbox_px"]
                fw, fh = (x1 - x0) * SCALE, (y1 - y0) * SCALE
                src = ensure_figure_asset(p, b)
                bbox_attr = ",".join(str(round(v)) for v in b["bbox_px"])
                caps = sort_reading(fig_cap.get(b.get("index"), []), 0.6 * cw_raw)
                h_caps: list[dict] = []
                v_cap = None
                for l in caps:
                    if (l["bbox"][3] - l["bbox"][1]) > 3.0 * max(1.0, l["bbox"][2] - l["bbox"][0]):
                        v_cap = l
                    else:
                        h_caps.append(l)
                if v_cap is None:
                    vlines = img_vcap.get(b.get("index"), [])
                    if vlines:
                        v_cap = vlines[0]
                plate = fh > 0.45 * rule["paper_height_px"] or fw > 1.05 * rule["frame_width_px"]
                img_html = (f'<img class="fig-img" src="{src}" width="{fw:.0f}" height="{fh:.0f}" '
                            f'style="width:{fw:.2f}px;height:{fh:.2f}px" alt="原扫描图版">')
                v_html, fig_txt = "", ""
                if v_cap is not None:
                    # 竖排图题（整版图随图旋转摆放）：横排 OCR 读旋转文字不可靠，图题字句取原生 image 块
                    # text；该 OCR 行本身仍留作锚点，不纠一字、不丢字符。
                    vtxt = str(b.get("text") or "").strip() or v_cap["text"]
                    fig_txt = vtxt
                    vx = (v_cap["bbox"][0] - x0) * SCALE
                    vy = (v_cap["bbox"][1] - y0) * SCALE
                    vlen = (v_cap["bbox"][3] - v_cap["bbox"][1]) * SCALE
                    vth = (v_cap["bbox"][2] - v_cap["bbox"][0]) * SCALE
                    vfs = round(vlen / max(1, len(vtxt)), 2)
                    v_html = (f'<span class="fig-vtitle" style="left:{vx:.1f}px;top:{vy + vlen:.1f}px;'
                              f'width:{vlen:.1f}px;height:{vth:.1f}px;line-height:{vth:.1f}px;'
                              f'font-size:{vfs}px">{html.escape(vtxt)}</span>')
                cap_html, cap_h = "", 0.0
                if h_caps:
                    parts = []
                    for l in h_caps:
                        t = l["text"]
                        ascii_heavy = (len(re.findall(r"[A-Za-z]", t))
                                       > len(re.findall(r"[\u4e00-\u9fff]", t)))
                        cap_cls = "line fig-cap en" if ascii_heavy else "line fig-cap"
                        parts.append(f'<div class="{cap_cls}" {line_meta(l, lines.index(l))}>'
                                     f'{html.escape(t)}</div>')
                        cap_h += rule["normal_font_px"] * 1.62
                    cap_html = f'<div class="fig-caps">{"".join(parts)}</div>'
                    flow_lines += len(h_caps)
                    flow_chars += sum(len(l["text"]) for l in h_caps)
                txt_attr = (f' data-txt="{html.escape(fig_txt, quote=True)}"' if fig_txt else "")
                if plate:
                    # 整版图版：按图块自身扫描尺寸与位置绝对定位在纸面上（图版是内容本体，非正文行流）
                    left = x0 * SCALE - rule["frame_left_px"]
                    top = y0 * SCALE - top_px
                    est_h = fh + cap_h
                    flow.append(f'<div class="native-table fig-wrap fig-plate" data-bt="image" '
                                f'data-block-bbox="{bbox_attr}" data-h="{est_h:.1f}"{txt_attr} '
                                f'style="left:{left:.1f}px;top:{top:.1f}px;width:{fw:.1f}px;height:{fh:.1f}px">'
                                f'{img_html}{v_html}{cap_html}</div>')
                else:
                    est_h = fh + cap_h + 11.0
                    flow.append(f'<div class="native-table fig-wrap" data-bt="image" '
                                f'data-block-bbox="{bbox_attr}" data-h="{est_h:.1f}"{txt_attr}>'
                                f'{img_html}{v_html}{cap_html}</div>')
            continue
        _hdr_style = ((rule.get("header_styles") or {}).get(f"{p['page']}:{b.get('index')}") or {}).get("style")
        if _hdr_style == "box" and bt == "text" and len(bl) == 1:
            _l = bl[0]
            flow.append(f'<div class="hdr-wrap hdr-inline" style="height:{body_lh:.2f}px">'
                        f'<span class="hdr-box" {line_meta(_l, lines.index(_l))}>'
                        f'{html.escape(_l["text"])}</span></div>')
            flow_lines += len(bl)
            flow_chars += sum(len(l["text"]) for l in bl)
            continue
        if bt in {"doc_title", "paragraph_title"}:
            if page_special is not None and id(b) in special_member_ids:
                continue  # 特例页的栏内小节题已进栏流容器
            rows = title_rows.get((bt, b.get("index")), [])
            emitted = {id(l) for r in rows for l in r["group"]}
            for l in bl:
                if id(l) in emitted or re.search(r"[\u4e00-\u9fff]", l["text"]):
                    continue
                # 纯数字/符号的标题块是扫描头噪点，留作锚点（仍计入守恒）
                anchor_chars += len(l["text"])
                anchors.append(
                    f'<div class="anchor" {line_meta(l, lines.index(l))} '
                    f'style="left:{l["bbox"][0]/W*100:.2f}%;top:{l["bbox"][1]*SCALE/rule["paper_height_px"]*100:.2f}%">'
                    f'{html.escape(l["text"][:18])}</div>'
                )
            for _ri, r in enumerate(rows):
                g = r["group"]
                meta = (line_meta(g[0], lines.index(g[0])) if len(g) == 1
                        else merged_line_meta([(l, lines.index(l)) for l in g]))
                level = r["level"]
                if level == "main":
                    tcls = "title lv1" + (" title-last" if r is rows[-1] else "")
                    _cur_y = top_px + sum(_frag_height(f) for f in flow)
                    # 标题元素高 1.25*tfs，墨迹顶低于元素顶约半个行间余量；与 _pt_margins 同口径
                    _half = (1.25 * rule["title_font_px"] - 0.89 * rule["title_font_px"]) / 2
                    _mt = max(0.0, round(r["y0"] - _cur_y - _half, 2))
                    _mb = rule["title_gap_bottom_px"] if r is rows[-1] else 0.0
                    flow.append(f'<div class="line {tcls}" {meta} data-mt="{_mt:.2f}"'
                                f' style="margin-top:{_mt:.2f}px;margin-bottom:{_mb:.2f}px">'
                                f'{html.escape(r["text"])}</div>')
                elif level == "subtitle":
                    flow.append(f'<div class="line title-sub" {meta} style="--lfs:{body_fs:.3f}px">'
                                f'{html.escape(r["text"])}</div>')
                elif level == "compact":
                    # 编号小节题 / 附录条目：左对齐（不逐字铺开），附录标签用黑体粗字
                    txt = r["text"]
                    if re.match(r"^\s*附录", txt):
                        flow.append(f'<div class="line ptitle pthead" {meta} '
                                    f'style="--lfs:{body_fs:.3f}px">{html.escape(txt)}</div>')
                    else:
                        flow.append(f'<div class="line ptitle ptleft" {meta} '
                                    f'style="--lfs:{body_fs:.3f}px">{html.escape(txt)}</div>')
                else:
                    # 文中标题：与同页正文完全同字号、仅加粗居中；
                    # 短标题按全书标定的最小占宽均匀拉开字距（格宽 px 固定，字形随 --gs）
                    txt = r["text"]
                    per_px = max(1.0, rule["paragraph_title_min_width_em"] / max(1, len(txt))) * body_fs
                    cells = "".join(
                        f'<span style="width:{per_px:.4f}px;flex:0 0 {per_px:.4f}px">{html.escape(ch)}</span>'
                        for ch in txt
                    )
                    pcls = "ptsec" if level == "section" else "ptcompact"
                    if pcls == "ptsec":
                        _mt, _mb = _pt_margins(g, _ri == 0, _ri == len(rows) - 1, not flow)
                        _hs = (rule.get("header_styles") or {}).get(f"{p['page']}:{b.get('index')}") or {}
                        if _hs.get("style") == "box" and len(g) == 1:
                            flow.append(f'<div class="hdr-wrap hdr-ptsec" {meta} '
                                        f'data-mt="{_mt:.2f}" data-mb="{_mb:.2f}" '
                                        f'style="margin-top:{_mt:.2f}px;margin-bottom:{_mb:.2f}px">'
                                        f'<span class="hdr-box">{html.escape(r["text"])}</span></div>')
                        else:
                            flow.append(f'<div class="line cells ptitle {pcls}" {meta} '
                                        f'data-mt="{_mt:.2f}" data-mb="{_mb:.2f}" '
                                        f'style="--lfs:{body_fs:.3f}px;margin-top:{_mt:.2f}px;'
                                        f'margin-bottom:{_mb:.2f}px">{cells}</div>')
                    else:
                        flow.append(f'<div class="line cells ptitle {pcls}" {meta} '
                                    f'style="--lfs:{body_fs:.3f}px">{cells}</div>')
                titles += 1
                flow_lines += len(g)
                flow_chars += sum(len(l["text"]) for l in g)
            continue
        if page_special is not None and bt == "text" and id(b) in special_member_ids:
            if not special_emitted:
                if special_html:
                    flow.append(special_html)
                flow_lines += sum(1 for bb in blocks if id(bb) in special_member_ids
                                  for l in block_lines.get((bb["type"], bb.get("index")), []))
                flow_chars += sum(len(l["text"]) for bb in blocks if id(bb) in special_member_ids
                                  for l in block_lines.get((bb["type"], bb.get("index")), []))
                special_emitted = True
            continue
        if bt != "text":
            continue
        # 正文块：字号按页级档位为缺省；同页混排字号区（如小字引文列表）按块内字格宽就近归属
        # 标定档位；块级行距/窄栏目标宽用本块观测。小字按块级语义/几何判定（绝不逐行、绝不分半）。
        _small_blk = is_small_block(bl)
        # 居中短行（署名/落款/居中出处）按版心居中归属；is_small_block 的几何兜底
        # 只决定小字字号，不得劫持对齐方式（P74/P78 及第一册多处出处行根因）。
        is_centered = (len(bl) >= 1 and all(is_centered_short(l) for l in bl))
        is_note = _small_blk and not is_centered
        # 署名/落款块与下一段之间的实测留白归本块末行（flex 流不折叠，只算一次）
        sig_mb = 0.0
        if is_centered:
            _next = next((bb for bb in blocks[blocks.index(b) + 1:]
                          if block_lines.get((bb["type"], bb.get("index")))), None)
            if _next is not None:
                _ny0 = min(l["bbox"][1] for l in block_lines[(_next["type"], _next.get("index"))])
                _gap = (_ny0 - bl[-1]["bbox"][3]) * SCALE
                sig_mb = max(0.0, min(round(_gap - body_lh, 2), 2 * body_lh))
        blk_fs, blk_lh, blk_tgt = body_fs, body_lh, target_em
        _narrow = False
        if not is_note:
            _cws = [(l["bbox"][2] - l["bbox"][0]) / len(l["text"]) for l in bl if len(l["text"]) >= 8]
            d_cw, n_cw2 = rule["dense_cw_scan_px"], rule["normal_cw_scan_px"]
            if len(_cws) >= 2:
                bcw = st.median(_cws)
                near_dense = abs(bcw - d_cw) < abs(bcw - n_cw2)
                if min(abs(bcw - d_cw), abs(bcw - n_cw2)) < 0.10 * n_cw2 and near_dense != (tier == "dense"):
                    blk_fs = rule["dense_font_px"] if near_dense else rule["normal_font_px"]
                    blk_lh = rule["dense_line_height_px"] if near_dense else rule["normal_line_height_px"]
            blk_tgt = round(rule["frame_width_px"] / blk_fs, 3)
            _ys = sorted((l["bbox"][1] + l["bbox"][3]) / 2 for l in bl)
            _g = [b2 - a2 for a2, b2 in zip(_ys, _ys[1:]) if 55 < b2 - a2 < 140]
            if len(_g) >= 4:
                _pitch = st.median(_g) * SCALE
                if abs(_pitch - blk_lh) > 2.0 and 1.02 * blk_fs <= _pitch <= 1.15 * blk_lh:
                    blk_lh = round(_pitch, 2)
            _bw = max((l["bbox"][2] for l in bl), default=0) - min((l["bbox"][0] for l in bl), default=0)
            if len(bl) >= 3 and _bw * SCALE < 0.8 * rule["frame_width_px"]:
                _narrow = True
                blk_tgt = round(_bw * SCALE / blk_fs, 3)
        last_idx = bl[-1] if bl else None
        if cls == "back-matter":
            for l in bl:
                flow.append(f'<div class="line bm-line" {line_meta(l, lines.index(l))} '
                            f'style="font-size:{rule["back_font_ratio"] * rule["font_px"]:.2f}px">'
                            f'{html.escape(l["text"])}</div>')
                flow_lines += 1
                flow_chars += len(l["text"])
            continue
        # 同一视觉行的横排碎片合并（如 p4 作者署名「闪　熙」），不竖排
        by_row: list[list[dict]] = []
        for l in bl:
            yc = (l["bbox"][1] + l["bbox"][3]) / 2
            if by_row and abs(yc - (by_row[-1][0]["bbox"][1] + by_row[-1][0]["bbox"][3]) / 2) <= 0.6 * cw_raw:
                by_row[-1].append(l)
            else:
                by_row.append([l])
        for seq in by_row:
            seq = sort_reading(seq, 0.6 * cw_raw)
            if len(seq) > 1:
                meta = merged_line_meta([(l, lines.index(l)) for l in seq])
                joined = "\u3000".join(l["text"] for l in seq)
                fs = small_fs if is_note else body_fs
                flow.append(f'<div class="line byline" {meta} style="--lfs:{fs:.3f}px">'
                            f'{html.escape(joined)}</div>')
                flow_lines += len(seq)
                flow_chars += sum(len(l["text"]) for l in seq)
                continue
            l = seq[0]
            c = []
            if is_note:
                c.append("note")
                notes += 1
            else:
                if l is bl[0] and 1.2 * cw_raw <= l["bbox"][0] - base_x <= 3.0 * cw_raw:
                    c.append("para-start")
                    para_starts += 1
                if l is not last_idx and not _narrow:
                    c.append("justify")
            if is_note:
                tgt = small_tgt - rule["note_indent_em"]
                flow.append(emit_cells(l, ["note"], small_fs, tgt, fill=False,
                                       pad_em=rule["note_indent_em"]))
            elif is_centered:
                flow.append(emit_cells(l, c, small_fs if _small_blk else blk_fs, target_em, center=True,
                                       mb=sig_mb if seq is by_row[-1] and l is bl[-1] else 0.0))
            else:
                tgt = target_em - (2.0 if "para-start" in c else 0.0)
                ws = cell_widths(l["text"], tgt, fill="justify" in c)
                if "justify" in c:
                    max_width_err = max(max_width_err, abs(sum(ws) - tgt))
                else:
                    max_tail_overflow = max(max_tail_overflow, sum(ws) - tgt)
                flow.append(emit_cells(l, c, blk_fs, tgt, fill="justify" in c,
                                       pad_em=2.0 if "para-start" in c else 0.0, lh=blk_lh))
            flow_lines += 1
            flow_chars += len(l["text"])

    # 未进入正文流的行：seal 通道、未归属行、footer/equation 块行、header 非主行 → 原位置锚点
    used = set(pn_ids) | orphan_ids | consumed_ids
    for cap_l in table_cap.values():
        for l in cap_l:
            used.add(id(l))
    rendered_buckets = {"page_number", "table", "page_footnote", "index", "header", "code", "image",
                        "doc_title", "paragraph_title", "text"}
    for b in blocks:
        if b["type"] == "header":
            cjk = [l for l in block_lines.get((b["type"], b.get("index")), [])
                   if re.search(r"[\u4e00-\u9fff]", l["text"])]
            primary = max(cjk, key=lambda x: sum(1 for c in x["text"] if "\u4e00" <= c <= "\u9fff")) if cjk else None
            if primary:
                used.add(id(primary))
    for l in ch_lines:
        # image 块行不在此强制标记：封面图行已在分支内显式消费；正文图版（地图等）块内 OCR 行
        # 留作溯源锚点——标注本身已随图版裁图可见，不渲染重复文字、不丢字符（第二册地图页教训）
        if l["block_type"] in rendered_buckets and l["block_type"] not in {"header", "image"}:
            used.add(id(l))
    for j, l in enumerate(lines):
        if id(l) in used:
            continue
        anchor_chars += len(l["text"])
        anchors.append(
            f'<div class="anchor" {line_meta(l, j)} style="left:{l["bbox"][0]/W*100:.2f}%;'
            f'top:{l["bbox"][1]*SCALE/rule["paper_height_px"]*100:.2f}%">{html.escape(l["text"][:18])}</div>'
        )

    # 页码固定位：按 PDF 页序奇偶交替（由原生页码行投票标定，全书统一）
    if cls in {"body", "toc"}:
        left = rule["pageno_even_pdf_left"] if p["page"] % 2 == 0 else rule["pageno_odd_pdf_left"]
        side = "left" if left else "right"
        # 页码直接挂在 .paper 下，top 相对纸顶统一，不随大标题页的版心下沉而漂移
        pn_html = (f'<div class="pageno {side}" data-label="{html.escape(pageno_label)}" '
                   f'data-inferred="{1 if pageno_inferred else 0}">{html.escape(pageno_label)}</div>')
    else:
        pn_html = ""

    frame_cls = f"frame cls-{cls}"
    fn_html = f'<div class="fn-zone">{"".join(footnotes)}</div>' if footnotes else ""
    body = f'<div class="{frame_cls}">{"".join(flow)}{fn_html}</div>{pn_html}{"".join(anchors)}'


    # 正向占位校验：按全书统一规则累算内容高度，与原书页码顶比较
    pred_h, ptitles = 0.0, 0
    body_lens: list[int] = []
    for frag in flow:
        pred_h += _frag_height(frag)
        if 'class="line ptitle' in frag:
            ptitles += 1
        elif 'class="line cells' in frag:
            head = frag.split('class="line cells ', 1)[1][:40]
            if "note" not in head:
                m = re.search(r'data-chars="(\d+)"', frag)
                if m:
                    body_lens.append(int(m.group(1)))
    if footnotes:
        pred_h += len(footnotes) * small_lh + 8.0
    pred_h += toc_h
    pred_h = round(pred_h, 2)
    natural_end = bool(body_lens and body_lens[-1] < 0.65 * target_em)
    short_line_ratio = round(sum(1 for n in body_lens if n < 6) / len(body_lens), 3) if body_lens else 0.0

    stat = {
        "page": p["page"], "class": cls,
        "has_doc_title": has_doc_title, "top_px": top_px, "ptitles": ptitles,
        "pn_label_recovered": bool(pn_seen and any(l["block_type"] != "page_number" for l in pn_seen)),
        "ocr_lines": len(lines), "ocr_chars": sum(len(l["text"]) for l in lines),
        "flow_lines": flow_lines, "table_lines": table_lines, "pageno_lines": pageno_lines,
        "anchor_lines": len(anchors),
        "restored_lines": flow_lines + table_lines + pageno_lines + len(anchors),
        "restored_chars": flow_chars + table_chars + pageno_chars + anchor_chars,
        "table_blocks": len(table_blocks), "table_html_chars": table_html_chars,
        "footnote_lines": len(footnotes), "para_starts": para_starts,
        "titles": titles, "notes": notes, "page_label": pageno_label,
        "pageno_inferred": pageno_inferred,
        "max_line_width_err_em": round(max_width_err, 4),
        "max_tail_overflow_em": round(max_tail_overflow, 4),
        "native_blocks": len(p["blocks"]),
        "block_reconciled": [l["text"] for l in reconciled_lines(p)],
        "body_font_px": body_fs, "page_cw_ratio": round(page_ratio, 3),
        "tier": tier, "line_height_px": body_lh,
        "pred_height_px": pred_h, "fill_ratio": round(pred_h / content_px, 3) if content_px else 0.0,
        "gap_to_pageno_px": round(rule["pageno_top_px"] - (top_px + pred_h), 1),
        "natural_end": natural_end, "short_line_ratio": short_line_ratio,
        "ch_ocr_sec": p["ch_ocr_sec"], "seal_ocr_sec": p["seal_ocr_sec"],
    }
    return body, stat


def main() -> None:
    ap = argparse.ArgumentParser(description="全册页级 1:1 确定性还原工作台渲染（按 --run-id 选册）")
    ap.add_argument("--run-id", default=LEGACY_RUN_ID,
                    help="exp_overnight/<run_id>/full_ocr.json 的册号（默认第一册，兼容历史路径）")
    ap.add_argument("--title", default=None, help="工作台标题（默认从 PDF 名推导）")
    ap.add_argument("--html-only", action="store_true",
                    help="仅重渲染 HTML/JSON，跳过已有扫描缩略图与高清图")
    args = ap.parse_args()
    configure(args.run_id, args.title)
    FULL = json.loads(DATA.read_text(encoding="utf-8"))
    PAGES = reconcile_block_lines(FULL["pages"])
    # 视图尺度按本册扫描页宽推导（跨册自适应），标定与渲染共用同一值
    _sc = scale_for_pages(PAGES)
    il_set_scale(_sc)
    set_scale(_sc)
    N_PAGES = len(PAGES)
    def _scan_loader(pg: dict):
        # 仅目录页标定用：读原扫描灰度图量粗重题名与二级引导点缩进（分类用，不决定版式位置）
        import numpy as np
        with Image.open(LAB / pg["scan"]) as im:
            return np.asarray(im.convert("L"))

    rule = inverse_calibrate(PAGES, scan_loader=_scan_loader)
    GS = float(rule.get("glyph_scale", 1.0))

    # 页码推算：正文页 pdf4..166 → 印刷 1..163（偏移 3）；目录 pdf2..3 → 1..2（偏移 1）
    # 由已识别页码与页序的中位偏移一次标定，不硬编码具体页号
    offsets = collections.Counter()
    for p in PAGES:
        if page_class(p) not in {"body", "toc"}:
            continue
        pn = [l["text"] for l in p["lines"] if l["channel"] == "ch" and is_page_number_line(p, l, rule)]
        _, num = normalize_page_no(" ".join(pn))
        if num:
            offsets[p["page"] - int(num)] += 1
    pno_offset = offsets.most_common(1)[0][0]

    def page_style(tier: str, has_doc_title: bool) -> str:
        lh = rule["dense_line_height_px"] if tier == "dense" else rule["normal_line_height_px"]
        top = rule["frame_top_px"]
        return (
            f'width:{rule["paper_width_px"]}px;min-height:{rule["paper_height_px"]}px;'
            f'--fs:{rule["normal_font_px"]}px;--lh:{lh}px;'
            f'--nlh:{rule["small_line_height_px"]}px;--ntlh:{rule["note_line_height_px"]}px;'
            f'--pl:{rule["frame_left_px"]}px;--pr:{rule["frame_right_px"]}px;'
            f'--pt:{top}px;--pb:{rule["frame_bottom_px"]}px;'
            f'--ind:{rule["indent_px"]}px;--pg:{rule["para_gap_px"]}px;'
            f'--tt:{rule["title_gap_top_px"]}px;--tb:{rule["title_gap_bottom_px"]}px;'
            f'--ttop:{rule["title_top_px"]}px;'
            f'--ptbt:{rule["paragraph_title_blank_top_px"]}px;--ptbb:{rule["paragraph_title_blank_bottom_px"]}px;'
            f'--pn:{rule["pageno_bottom_px"]}px;--pntf:{rule["pageno_top_px"]}px;'
            f'--tfs:{rule["title_font_px"]}px;'
            f'--nfs:{rule["small_font_px"]}px;--nind:{rule["note_indent_em"]}em;'
            f'--ffs:{rule["small_font_px"]}px;--fg:{rule["footnote_gap_px"]}px;'
            f'--tbf:{rule["table_font_px"]}px;--tblh:{rule["table_line_height_px"]}px;--tlh:{rule["toc_line_height_px"]}px;'
            f'--cdf:{rule["code_font_px"]}px;--cdlh:{rule["code_line_height_px"]}px;'
            f'--cdl:{rule["code_left_px"]}px;--cdt:{rule["code_top_px"]}px;'
            f'--toc1:{rule["toc_l1_font_px"]}px;--toc2:{rule["toc_l2_font_px"]}px;'
            f'--tocg:{rule["toc_group_gap_px"]}px;--toci2:{rule["toc_source_indent_px"]}px;'
            f'--tocbi:{rule["toc_box_indent_px"]}px;--tocbwrap:{rule["toc_box_wrap_px"]}px;'
            f'--tocbl:{rule["toc_l1_font_px"] * 0.38:.2f}px;--tocbw:{rule["toc_l1_font_px"] * 4.2:.2f}px;'
            f'--tocbh:{rule["toc_l1_font_px"] * 2.14:.2f}px;--thp:{rule["toc_heading_pitch_px"]}px;'
            f'--dotp:{rule["toc_dot_pitch_px"]}px;--dotw:{rule["toc_dot_width_px"]}px;--dotdy:0px'
            + ((
                f';--cvmfs:{rule["cover_mast_font_px"]}px;--cvmcy:{rule["cover_mast_cy_px"]}px;'
                f'--cvmh:{rule["cover_mast_h_px"]}px;--cvmpitch:{rule["cover_mast_pitch_px"]}px;'
                f'--cvmk:{rule["cover_mast_k"]};'
                f'--cvtfs:{rule["cover_title_font_px"]}px;--cvtcy:{rule["cover_title_cy_px"]}px;'
                f'--cvth:{rule["cover_title_h_px"]}px;--cvtadv:{rule["cover_title_adv_px"]}px;'
                f'--cvtk:{rule["cover_title_k"]};'
                f'--cvafs:{rule["cover_aff_font_px"]}px;--cvacy:{rule["cover_aff_cy_px"]}px;'
                f'--cvah:{rule["cover_aff_h_px"]}px;--cvaadv:{rule["cover_aff_adv_px"]}px;'
                f'--cvak:{rule["cover_aff_k"]};'
                f'--cvifs:{rule["cover_imp_font_px"]}px;--cvicy:{rule["cover_imp_cy_px"]}px;'
                f'--cvih:{rule["cover_imp_h_px"]}px;--cvipitch:{rule["cover_imp_pitch_px"]}px;'
                f'--cvirt:{rule["cover_rule_top_px"] - (rule["cover_imp_cy_px"] - rule["cover_imp_h_px"] / 2):.2f}px;'
                f'--cvirw:{rule["cover_rule_w_px"]}px;--cvirh:{rule["cover_rule_h_px"]}px'
            ) if rule.get("cover_page") else '')
        )

    html_only = args.html_only  # 仅重渲染 HTML/JSON，跳过已有扫描缩略图与高清图
    pages_html, stats = [], []
    for i, p in enumerate(PAGES):
        dst = IMG_DIR / Path(p["scan"]).name
        hi = HI_DIR / dst.name
        sw, sh = p["width"] * SCALE, p["height"] * SCALE
        if not html_only:
            with Image.open(LAB / p["scan"]) as im:
                # 严格按原生宽高比等比缩放：sw = W*SCALE, sh = H*SCALE（不再用首页高度二次乘算）
                im.resize((round(sw), round(sh)), Image.Resampling.LANCZOS).save(dst, quality=84, optimize=True)
                hi_scale = HI_WIDTH / p["width"]
                im.resize((HI_WIDTH, round(p["height"] * hi_scale)),
                          Image.Resampling.LANCZOS).save(hi, quality=82, optimize=True)
        inferred = f"·{p['page'] - pno_offset}·" if page_class(p, rule) == "body" else None
        body, stat = render_page(p, rule, inferred)
        stat.update({"idx": i, "img": f"full_book_img/{dst.name}",
                     "hi": f"full_book_hi/{dst.name}",
                     "width": p["width"], "height": p["height"],
                     "view_w": round(sw, 2), "view_h": round(sh, 2)})
        stats.append(stat)
        pages_html.append(
            f'<section class="pg" data-i="{i}" id="sec{i}">'
            f'<div class="panel"><div class="ph"><span>原扫描件 · PDF 第 {p["page"]} 页'
            f'<span class="hint dim">{p["width"]}×{p["height"]} · {SCALE*100:.1f}%</span></span>'
            f'<span class="pacts"><button class="mini" data-zoom-scan="{i}" title="打开原件高清放大视图">放大原件</button></span></div>'
            f'<div class="scanwrap" data-open-hi="{i}" title="双击放大原件">'
            f'<img class="scan" loading="lazy" id="scan{i}" '
            f'src="full_book_img/{dst.name}" style="width:{sw:.2f}px;height:{sh:.2f}px" alt="原扫描页 PDF 第 {p["page"]} 页">'
            f'<svg class="hl" id="hl{i}" viewBox="0 0 {p["width"]} {p["height"]}" '
            f'style="width:{sw:.2f}px;height:{sh:.2f}px"><g id="hlg{i}"></g></svg></div>'
            f'<div class="ph footph"><span>等比缩放 · 红色框为行级原字框溯源</span>'
            f'<span class="hint">点击右侧行/锚点高亮</span></div></div>'
            f'<div class="panel"><div class="ph"><span>原书规则 1:1 确定性还原 · PDF 第 {p["page"]} 页 '
            f'<span class="tag">{stat["class"]}</span></span>'
            f'<span class="hint fhint"></span></div>'
            f'<div class="paper" style="{page_style(stat["tier"], stat["has_doc_title"])}">{body}</div>'
            f'<div class="ph footph"><span>逆向标定原书规则 · 档位 {stat["tier"]} · 行距 {stat["line_height_px"]}px · '
            f'{"封面模板（刊头/主标题/署名/出版社四要素居中锚点）" if stat["class"] == "cover" else ("文章起始页（大标题下沉）" if stat["has_doc_title"] else ("文中标题分级排布" if stat["ptitles"] else "正文贴底"))} · '
            f'填充 {stat["fill_ratio"]*100:.0f}%</span>'
            f'<span class="hint">点击任一行高亮原字框</span></div></div></section>'
        )

    totals = {
        "books": 1, "pages": len(stats),
        "ocr_lines": sum(s["ocr_lines"] for s in stats),
        "ocr_chars": sum(s["ocr_chars"] for s in stats),
        "flow_lines": sum(s["flow_lines"] for s in stats),
        "table_lines": sum(s["table_lines"] for s in stats),
        "table_blocks": sum(s["table_blocks"] for s in stats),
        "pageno_lines": sum(s["pageno_lines"] for s in stats),
        "anchor_lines": sum(s["anchor_lines"] for s in stats),
        "inferred_pageno": sum(1 for s in stats if s["pageno_inferred"]),
        "block_reconciled_lines": sum(len(reconciled_lines(p)) for p in PAGES),
        "block_reconciled_pages": [p["page"] for p in PAGES if reconciled_lines(p)],
        "mismatch": sum(1 for s in stats if s["ocr_lines"] != s["restored_lines"]
                        or s["ocr_chars"] != s["restored_chars"]),
    }
    inverse_report = {"rule": {k: v for k, v in rule.items() if k != "evidence"},
                      "evidence": rule["evidence"]}
    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>{TITLE} · 全册页级 1:1 对照工作台</title>
<style>
@font-face{{font-family:FandolSongBold;src:url("_fonts/FandolSong-Bold.otf") format("opentype")}}
@font-face{{font-family:FandolSongReg;src:url("_fonts/FandolSong-Regular.otf") format("opentype")}}
@font-face{{font-family:LXGWNeoZhiSong;src:url("_fonts/LXGWNeoZhiSong.woff2") format("woff2")}}
@font-face{{font-family:LXGWWenKaiGB;src:url("_fonts/LXGWWenKaiGB-Medium.woff2") format("woff2")}}
@font-face{{font-family:'Noto Serif SC';src:url("_fonts/NotoSerifSC-VF.woff2") format("woff2");font-weight:100 900}}
*{{box-sizing:border-box}}
:root{{--z:1;--gs:{rule.get("glyph_scale", 1.0)};--ff:LXGWNeoZhiSong,serif;--fw:900;--stroke:0px}}
body{{margin:0;background:#e9eef5;color:#111827;font-family:"Microsoft YaHei",system-ui,sans-serif}}
header{{background:#fff;border-bottom:1px solid #cbd5e1;padding:9px 18px 8px;position:sticky;top:0;z-index:20;
 box-shadow:0 2px 8px rgba(15,23,42,.06)}}
.htop{{display:flex;justify-content:space-between;align-items:baseline;gap:14px}}
h1{{font-size:15px;font-weight:600;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.sub{{font-size:11px;color:#64748b;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.bar{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:7px}}
button,select,input{{font:12px/1.4 "Microsoft YaHei",sans-serif;color:#0f172a;border:1px solid #cbd5e1;
 border-radius:6px;padding:4px 8px;background:#fff;cursor:pointer}}
button:hover,select:hover{{border-color:#93c5fd;background:#f8fafc}}
button.on{{background:#1d4ed8;color:#fff;border-color:#1d4ed8}}
button:disabled{{opacity:.4;cursor:not-allowed}}
#jump{{width:62px;text-align:center}}
#slider{{flex:1;min-width:100px;max-width:240px;accent-color:#1d4ed8}}
.sep{{width:1px;height:18px;background:#e2e8f0;margin:0 2px}}
.lbl{{font-size:11px;color:#64748b}}
.metrics{{margin-top:7px;display:flex;gap:8px;flex-wrap:wrap;font-size:11px;color:#475569;
 background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:5px 9px}}
.metrics b{{font-weight:600;color:#0f172a}} .ok{{color:#15803d;font-weight:600}} .warn{{color:#b45309;font-weight:600}}
.chip{{background:#fff;border:1px solid #e2e8f0;border-radius:4px;padding:1px 6px}}
#drawer{{display:none;position:absolute;left:18px;right:18px;top:100%;background:#fff;border:1px solid #cbd5e1;
 border-radius:0 0 9px 9px;box-shadow:0 10px 24px rgba(15,23,42,.14);padding:10px 12px;max-height:62vh;
 overflow:auto;z-index:19}}
#drawer.open{{display:block}}
.idxgrid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(48px,1fr));gap:4px;margin-top:8px}}
.idx{{border:1px solid #e2e8f0;background:#fff;border-radius:4px;padding:3px 0;text-align:center;font-size:11px;cursor:pointer}}
.idx.cover{{background:#fef3c7;border-color:#fde68a}} .idx.toc{{background:#e0e7ff;border-color:#c7d2fe}}
.idx.metadata{{background:#f1f5f9}} .idx.back-matter{{background:#f3e8ff}}
.idx.on{{background:#1d4ed8!important;color:#fff!important;border-color:#1d4ed8!important}}
.legend{{font-size:11px;color:#64748b;display:flex;gap:10px;flex-wrap:wrap}}
.main{{width:100%;padding:14px 18px 40px;overflow-x:auto}}
.pg{{display:none;grid-template-columns:auto auto;gap:16px;align-items:start;justify-content:center;zoom:var(--z)}}
.pg.show{{display:grid}}
body[data-view="scan"] .pg{{grid-template-columns:auto}}
body[data-view="scan"] .pg>.panel:nth-child(2),body[data-view="restore"] .pg>.panel:nth-child(1){{display:none}}
.panel{{background:#fff;border:1px solid #cbd5e1;border-radius:9px;padding:10px 12px;box-shadow:0 1px 3px rgba(15,23,42,.04)}}
.ph{{font-size:12px;color:#334155;display:flex;justify-content:space-between;gap:10px;align-items:center;min-height:24px}}
.hint{{color:#94a3b8;font-size:11px}} .dim{{font-family:Consolas,monospace;margin-left:6px;color:#94a3b8;font-size:10.5px}}
.tag{{background:#eff6ff;color:#1d4ed8;border-radius:4px;padding:1px 5px;font-size:10.5px;margin-left:5px}}
.mini{{font-size:11px;padding:2px 7px;border-radius:4px;color:#1d4ed8;background:#eff6ff;border-color:#bfdbfe}}
.footph{{border-top:1px solid #e2e8f0;margin-top:9px;padding-top:6px;color:#94a3b8;font-size:10.5px}}
.scanwrap{{display:inline-block;position:relative;line-height:0;border:1px solid #d1d5db;
 box-sizing:content-box;cursor:zoom-in;margin-top:6px}}
.scan{{display:block}}
.hl{{position:absolute;left:0;top:0;pointer-events:none}}
.hl polygon{{fill:rgba(220,38,38,.20);stroke:#dc2626;stroke-width:3;vector-effect:non-scaling-stroke}}
.paper{{box-sizing:content-box;font-family:var(--ff);font-weight:var(--fw);-webkit-text-stroke:var(--stroke);
 font-size:var(--fs);line-height:var(--lh);background:#fff;border:1px solid #d1d5db;position:relative;overflow:hidden;margin-top:6px}}
.frame{{position:absolute;left:var(--pl);right:var(--pr);top:var(--pt);bottom:var(--pb);
 display:flex;flex-direction:column}}
.line{{white-space:nowrap;color:inherit;margin:0;cursor:pointer;flex:0 0 auto}}
.native-table{{flex:0 0 auto}}
.line.cells{{display:flex;align-items:baseline;text-align:left;font-size:calc(var(--lfs,var(--fs)) * var(--gs))}}
.line.cells.center-block{{justify-content:center}}
.line.cells>span{{display:inline-block;text-align:center}}
.line:hover,.anchor:hover,.native-table:hover,.table-cap span:hover{{background:#dbeafe}}
.line.active,.anchor.active,.native-table.active{{background:#fef08a}}
.line.para-start{{padding-left:var(--ind);margin-top:var(--pg)}}
.line.title{{text-align:center;font-weight:700;font-size:calc(var(--tfs) * var(--gs));line-height:calc(var(--tfs) * 1.25);margin:var(--tt) 0 0}}
.line.title.title-last{{margin-bottom:var(--tb)}}
.line.title + .line{{margin-top:0}}
.line.title-sub{{text-align:center;line-height:var(--lh);margin:0;font-size:calc(var(--lfs,var(--fs)) * var(--gs))}}
.line.ptitle{{justify-content:center;text-align:center;font-weight:700;line-height:var(--lh);margin:0}}
.line.ptitle.ptsec{{margin:var(--ptbt) 0 var(--ptbb)}}
.line.ptitle.ptleft{{display:block;text-align:left;white-space:nowrap;font-size:calc(var(--lfs,var(--fs)) * var(--gs));letter-spacing:.02em}}
.line.ptitle.pthead{{display:block;text-align:left;white-space:nowrap;font-family:"SimHei","Heiti SC","Microsoft YaHei","Noto Sans SC",sans-serif;
 font-weight:900;-webkit-text-stroke:.04em;font-size:calc(1.12 * var(--lfs,var(--fs)) * var(--gs));line-height:1.3;margin:0 0 .35em}}
.line.note{{font-size:calc(var(--nfs) * var(--gs));color:#1f2937;line-height:var(--ntlh)}}
.line.byline{{text-align:center;letter-spacing:1.4em;margin:.15em 0 .35em;font-size:calc(var(--lfs,var(--fs)) * var(--gs));line-height:calc(1.4 * var(--lfs,var(--fs)))}}
.line.header{{text-align:center;font-weight:600;margin:0 0 .4em}}
.toc-row{{display:flex;align-items:baseline;height:var(--tlh);line-height:var(--tlh);margin:0;padding:0;white-space:nowrap;
 font-size:calc(var(--toc1) * var(--gs));--ls1:calc(var(--toc1) * (1 - var(--gs)));--ls2:calc(var(--toc2) * (1 - var(--gs)));letter-spacing:var(--ls1)}}
.toc-row.lv2,.toc-row.lv3{{font-size:calc(var(--toc2) * var(--gs));letter-spacing:var(--ls2)}}
.toc-row.lv2{{padding-left:var(--toci2)}}
.toc-row.lv3.toc-wrap{{padding-left:var(--tocbwrap)}}
.toc-row.toc-heavy .toc-main{{font-family:"SimHei","Heiti SC","Microsoft YaHei","Noto Sans SC",sans-serif;font-weight:700;-webkit-text-stroke:.02em}}
.toc-row.toc-gap,.toc-box.toc-gap{{margin-top:var(--tocg)}}
.toc-main,.toc-tail{{flex:0 0 auto;white-space:nowrap}}
.toc-tail{{padding-left:.12em}}
.toc-row.lv1 .toc-dots,.toc-row.lv3 .toc-dots{{margin-left:.15em}}
.toc-row.lv1 .toc-tail{{font-size:calc(var(--toc2) * var(--gs));letter-spacing:var(--ls2)}}
.toc-dots{{display:inline-block;flex:0 1 auto;min-width:0;clip-path:inset(0);color:transparent;-webkit-text-stroke:0;
 background-image:radial-gradient(circle,#111827 0 calc(var(--dotw) / 2),transparent calc(var(--dotw) / 2 + .25px));
 background-size:var(--dotp) var(--dotp);background-repeat:repeat-x;background-position:0 calc(50% + var(--dotdy))}}
.toc-fill{{flex:1 1 0;min-width:0;align-self:stretch;
 background-image:radial-gradient(circle,currentColor 0 calc(var(--dotw) / 2),transparent calc(var(--dotw) / 2 + .25px));
 background-size:var(--dotp) var(--dotp);background-repeat:repeat-x;background-position:0 calc(50% + var(--dotdy))}}
.toc-box{{display:flex;align-items:center}}
.toc-tag{{flex:0 0 var(--tocbi);cursor:pointer}}
.toc-tag>span{{display:flex;align-items:center;justify-content:center;height:var(--tocbh);width:var(--tocbw);margin-left:var(--tocbl);
 border:1.8px solid #161616;border-radius:2px;font-size:calc(var(--toc1) * var(--gs));letter-spacing:.28em;padding-left:.28em;line-height:1;white-space:nowrap}}
.toc-boxbody{{flex:1 1 auto;min-width:0;display:flex;flex-direction:column}}
.cls-toc .line.title{{letter-spacing:calc(var(--thp) - var(--tfs) * var(--gs));text-indent:calc(var(--thp) - var(--tfs) * var(--gs))}}
.toc-row:hover,.toc-tag:hover{{background:#dbeafe}}
.toc-row.active,.toc-tag.active{{background:#fef08a}}
.frame.cls-cover{{left:0;right:0;top:0;bottom:0}}
.cov-el{{position:absolute;left:0;right:0;display:flex;justify-content:center;white-space:nowrap;cursor:pointer}}
.cov-mast{{top:calc(var(--cvmcy) - var(--cvmh) / 2);height:var(--cvmh);align-items:center}}
.cov-m{{flex:0 0 auto;width:var(--cvmpitch);text-align:center;line-height:1;font-weight:400;
 font-size:calc(var(--cvmfs) * var(--gs));font-family:"KaiTi","楷体","STKaiti","Kaiti SC",LXGWWenKaiGB,serif}}
.cov-m>i{{font-style:normal;display:inline-block;-webkit-text-stroke:.03em;transform:scaleX(var(--cvmk))}}
.cov-title{{top:calc(var(--cvtcy) - var(--cvth) / 2);height:var(--cvth);align-items:center}}
.cov-tc{{flex:0 0 auto;width:var(--cvtadv);text-align:center;line-height:1;font-size:calc(var(--cvtfs) * var(--gs))}}
.cov-tc>i{{font-style:normal;display:inline-block;font-size:inherit;font-family:"SimHei","Heiti SC","Microsoft YaHei","Noto Sans SC",sans-serif;
 font-weight:700;-webkit-text-stroke:.02em;transform:scaleX(var(--cvtk))}}
.cov-aff{{top:calc(var(--cvacy) - var(--cvah) / 2);height:var(--cvah);align-items:center}}
.cov-ac{{flex:0 0 auto;width:var(--cvaadv);text-align:center;line-height:1;font-size:calc(var(--cvafs) * var(--gs))}}
.cov-ac>i{{font-style:normal;display:inline-block;font-size:inherit;font-weight:400;-webkit-text-stroke:.02em;
 font-family:"KaiTi","楷体","STKaiti","Kaiti SC",LXGWWenKaiGB,serif;transform:scaleX(var(--cvak))}}
.cov-imp{{top:calc(var(--cvicy) - var(--cvih) / 2);height:var(--cvih);align-items:center}}
.cov-rule{{position:absolute;left:50%;top:var(--cvirt);transform:translateX(-50%);
 width:var(--cvirw);height:var(--cvirh);background:#111}}
.cov-words{{display:flex;justify-content:center;align-items:center;width:100%;height:100%}}
.cov-w{{flex:0 0 auto;width:var(--cvipitch);text-align:center;line-height:1;font-weight:400;-webkit-text-stroke:.03em;
 font-size:calc(var(--cvifs) * var(--gs));font-family:LXGWWenKaiGB,"KaiTi","楷体","STKaiti",serif}}
.cov:hover{{background:#dbeafe}}
.cov.active{{background:#fef08a}}
.fig-wrap{{flex:0 0 auto;display:flex;flex-direction:column;align-items:center;margin:1.75em 0 1.15em}}
.fig-plate{{position:absolute;display:block;margin:0;align-items:flex-start}}
.fig-img{{display:block;max-width:none}}
.fig-caps{{display:flex;flex-direction:column;align-items:center;margin-top:2px}}
.line.fig-cap{{text-align:center;white-space:nowrap;line-height:1.62;font-size:calc(var(--fs) * var(--gs))}}
.line.fig-cap.en{{font-size:calc(.88 * var(--fs) * var(--gs))}}
.line.orphan-line{{text-align:center;white-space:nowrap;line-height:1.62;font-size:calc(var(--fs) * var(--gs))}}
.fig-vtitle{{position:absolute;display:block;white-space:nowrap;transform:rotate(-90deg);transform-origin:left top;text-align:left;font-weight:400;color:#111}}
.hdr-wrap{{flex:0 0 auto;display:flex;justify-content:flex-start;margin:0 0 .85em}}
.hdr-wrap.hdr-inline{{margin:0;align-items:center}}
.hdr-wrap.hdr-ptsec{{align-items:center}}
.hdr-box{{display:inline-block;padding:.30em .55em .30em .92em;line-height:1.15;letter-spacing:.36em;
 font-family:"KaiTi","楷体","STKaiti","Kaiti SC",LXGWWenKaiGB,serif;font-weight:400;font-size:calc(var(--fs) * var(--gs));
 border:4px solid transparent;
 border-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='14' height='14'><path d='M7 1.2 L12.8 7 L7 12.8 L1.2 7 Z' fill='none' stroke='%23111' stroke-width='1.5'/></svg>") 4 round}}
.line.header.hdr-heavy{{text-align:left;font-family:"SimHei","Heiti SC","Microsoft YaHei","Noto Sans SC",sans-serif;
 font-weight:900;-webkit-text-stroke:.05em;font-size:calc(1.12 * var(--fs) * var(--gs));line-height:1.3;margin:0 0 .45em}}
.line.header.hdr-kai{{text-align:center;letter-spacing:.03em;padding-left:.03em;
 font-family:"KaiTi","楷体","STKaiti","Kaiti SC",LXGWWenKaiGB,serif;font-weight:400;
 font-size:calc(1.06 * var(--fs) * var(--gs));line-height:1.35;margin:0 0 .6em}}
.line.meta-line{{font-size:var(--cdf);white-space:pre-wrap;color:#111;
 font-family:"SimSun","NSimSun",Consolas,monospace;font-weight:400;line-height:var(--cdlh)}}
.line.bm-line{{text-align:left;white-space:nowrap;line-height:1.4;margin:0}}
.pageno{{position:absolute;top:var(--pntf);font-size:calc(.72em * var(--gs));line-height:1;color:#222;font-weight:var(--fw)}}
.pageno.left{{left:var(--pl)}} .pageno.right{{right:var(--pr)}}
.pageno[data-inferred="1"]::after{{content:"?";color:#94a3b8;font-size:.75em}}
.fn-zone{{margin-top:auto;font-size:var(--ffs);line-height:var(--nlh);border-top:1px solid #94a3b8;padding-top:.25em}}
.line.fn{{display:flex;align-items:baseline;white-space:nowrap;line-height:var(--nlh)}}
.line.fn>span{{display:inline-block;text-align:center}}
.native-table{{font-size:var(--tbf);margin:.32em 0 .5em;cursor:pointer}}
.table-cap{{display:flex;margin:0 0 .12em;color:#111;font-family:"SimHei","Heiti SC","Microsoft YaHei","Noto Sans SC",sans-serif;
 font-weight:700;font-size:calc(var(--fs) * var(--gs));line-height:1.42}}
.table-cap span{{cursor:pointer;white-space:nowrap;flex:1 1 0;text-align:center}}
.native-table table.tbl{{border-collapse:collapse;border:none;margin:0 auto;table-layout:fixed;background:transparent}}
.native-table table.tbl td{{border:none;padding:0 .22em;vertical-align:top;word-break:normal;
 font-size:calc(var(--tbf) * var(--gs));line-height:var(--tblh)}}
.cols2{{position:relative;flex:0 0 auto}}
.vcol{{position:absolute;top:0}}
.line.cells.verse{{justify-content:flex-start}}
.line.cells.verse.ptv{{font-weight:700}}
.native-table table.tbl td.tbl-r{{text-align:right;white-space:nowrap;vertical-align:bottom}}
.native-table table.tbl td.tbl-lh{{text-align:left;white-space:nowrap}}
.native-table table.tbl td.tbl-l{{text-align:left;text-indent:-1em;padding-left:calc(.22em + 1em)}}
.native-table table.tbl td.tbl-c{{text-align:center;text-align-last:justify}}
.native-table table.tbl td.tbl-c2{{text-align:left;text-indent:0;padding-left:.22em;white-space:nowrap}}
.lbl2{{display:inline-flex;width:3.6em;justify-content:space-between}}
.lbl2>i{{font-style:normal}}
.native-table .tbl-headline{{font-size:calc(var(--tbf) * var(--gs));line-height:var(--tblh);text-align:left;margin:0;white-space:nowrap}}
.native-table .tbl-noteline{{font-size:calc(var(--tbf) * var(--gs));line-height:var(--tblh);text-align:center;margin:0;white-space:nowrap}}
.native-table .tbl-noteline.tbl-nr{{text-align:right}}
.anchor{{position:absolute;color:#cbd5e1;font-size:8px;font-weight:400;line-height:1;cursor:pointer;display:none}}
body.show-anchors .anchor{{display:block}}
body.show-anchors .anchor:hover{{color:#dc2626;text-decoration:underline;background:#fff}}
.cls-metadata .frame,.cls-back-matter .frame{{top:var(--pt)}}
.cls-metadata .frame{{left:var(--cdl);right:auto;top:var(--cdt);bottom:auto;width:auto;padding:0;background:transparent}}
.modal{{display:none;position:fixed;inset:0;background:rgba(15,23,42,.72);z-index:50;align-items:center;justify-content:center;padding:18px}}
.modal.open{{display:flex}}
.mbox{{background:#fff;border-radius:10px;max-width:96vw;max-height:94vh;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.35)}}
.mhead{{padding:8px 14px;border-bottom:1px solid #e2e8f0;display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:12px}}
.mbody{{overflow:auto;max-height:82vh;background:#f1f5f9;padding:12px;text-align:center}}
.mcanvas{{position:relative;display:inline-block;line-height:0;box-shadow:0 2px 10px rgba(0,0,0,.15)}}
.mcanvas img{{display:block}}
.mcanvas svg{{position:absolute;left:0;top:0;pointer-events:none}}
.fgrid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(430px,1fr));gap:10px;padding:12px;max-width:1120px}}
.fcard{{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:10px 12px;cursor:pointer}}
.fcard:hover{{border-color:#3b82f6;background:#f8fafc}}
.fcard.on{{border-color:#1d4ed8;box-shadow:0 0 0 2px #bfdbfe}}
.fcard .fname{{font-size:12px;font-weight:600;color:#0f172a;display:flex;justify-content:space-between;gap:8px}}
.fcard .fsample{{font-size:20.14px;line-height:1.6;margin-top:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#111}}
/* 全册多页缩略图总览：双版等比例并排，一眼核对全册节奏与异常 */
.ovmodal{{display:none;position:fixed;inset:0;background:rgba(15,23,42,.82);z-index:45;align-items:stretch;justify-content:center;padding:16px}}
.ovmodal.open{{display:flex}}
.ovbox{{background:#fff;border-radius:10px;width:min(98vw,1760px);height:100%;display:flex;flex-direction:column;overflow:hidden;box-shadow:0 20px 50px rgba(0,0,0,.4)}}
.ovhead{{padding:9px 14px;border-bottom:1px solid #e2e8f0;display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:#f8fafc}}
.ovhead b{{font-size:13px}}
.ovtools{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-left:auto}}
.ovbody{{flex:1;overflow:auto;padding:14px;background:#e2e8f0}}
.ovgrid{{display:grid;gap:12px;justify-content:center;grid-template-columns:repeat(auto-fill,minmax(var(--cardw,360px),1fr))}}
.ovcard{{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:7px 9px 8px;cursor:pointer;
 box-shadow:0 1px 3px rgba(15,23,42,.06);transition:border-color .12s,box-shadow .12s}}
.ovcard:hover{{border-color:#2563eb;box-shadow:0 3px 12px rgba(37,99,235,.22)}}
.ovcard.on{{border-color:#1d4ed8;box-shadow:0 0 0 2px #93c5fd}}
.ovcard.hidden{{display:none}}
.ovmeta{{display:flex;align-items:baseline;gap:6px;font-size:11px;color:#334155;margin-bottom:5px;white-space:nowrap;overflow:hidden}}
.ovmeta .ovp{{font-weight:700;color:#0f172a;font-size:12px}}
.ovmeta .ovtag{{background:#eff6ff;color:#1d4ed8;border-radius:3px;padding:0 4px;font-size:10px}}
.ovmeta .ovtag.dense{{background:#ecfeff;color:#0e7490}}
.ovmeta .ovtag.title{{background:#fff7ed;color:#c2410c}}
.ovmeta .ovtag.other{{background:#f3e8ff;color:#7e22ce}}
.ovmeta .ovfill{{margin-left:auto;color:#64748b;font-size:10px;font-family:Consolas,monospace}}
.ovpair{{display:flex;gap:8px;justify-content:center;align-items:flex-start}}
.ovcol{{flex:0 0 auto}}
.ovcap{{font-size:9.5px;color:#94a3b8;text-align:center;margin-bottom:3px}}
.ovthumb{{position:relative;overflow:hidden;border:1px solid #d1d5db;background:#fff;line-height:0}}
.ovthumb img{{display:block;width:100%;height:100%}}
.ovthumb .ovclone{{position:absolute;left:0;top:0;transform-origin:top left;pointer-events:none}}
.ovnote{{display:flex;gap:4px;flex-wrap:wrap;margin-top:5px;font-size:9.5px;color:#64748b;min-height:13px}}
.ovnote span{{background:#f1f5f9;border-radius:3px;padding:0 4px}}
.ovnote .b{{background:#dbeafe;color:#1d4ed8}}
#toast{{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);background:#0f172a;color:#fff;
 padding:7px 14px;border-radius:6px;font-size:12px;display:none;z-index:60}}
</style></head><body data-view="both">
<header><div class="htop"><div style="min-width:0"><h1>{TITLE} · 全册 {N_PAGES} 页 1:1 确定性还原对照</h1>
<div class="sub">MinerU standard 全功能原生 middle_json（Layout/VLM/OCR/Table/MFR/seal 全开）+ 同套 PP-OCRv6 ch/seal 行级输出；扫描后零新增模型、零纠错、零剔噪；版心/字号/行距/标题/脚注/页码由全册扫描几何逆向标定一次、正向生成；扫描坐标仅用于溯源锚点。</div></div>
<span class="lbl" id="pageInd">1 / {len(stats)}</span></div>
<div class="bar">
<button id="prev" title="← 或 Home 上一页">← 上一页</button><button id="next" title="→ 或 End 下一页">下一页 →</button>
<input id="jump" type="number" min="1" max="{len(stats)}" value="1" aria-label="跳转 PDF 页码"><button id="go">跳转</button>
<input id="slider" type="range" min="1" max="{len(stats)}" value="1" aria-label="页进度">
<button id="idxBtn">页索引 ▾</button><button id="ovBtn" title="G 键打开全册双版缩略图总览">全册缩略图</button><span class="sep"></span>
<select id="viewSel" aria-label="视图模式"><option value="both">并排对照</option><option value="scan">仅原件</option><option value="restore">仅还原</option></select>
<select id="zoomSel" aria-label="缩放"><option value="auto">缩放：自适应</option><option value="70">70%</option><option value="85">85%</option><option value="100">100%</option><option value="125">125%</option><option value="150">150%</option></select>
<button id="anchorBtn" title="A 键切换">显示噪声锚点</button><button id="copyBtn">复制本页文本</button><span class="sep"></span>
<select id="fontSel" style="min-width:240px"></select>
<select id="weightSel" title="字重覆盖（字体粗细档位）：随预设=用该字体自带默认字重"><option value="">随预设</option><option value="400">400 常规</option><option value="700">700 粗体</option><option value="900" selected>900 特粗</option></select>
<button id="fontCmpBtn" title="并排比较全部书刊/阅读字体">字体总览</button>
 <span class="sep"></span><span class="lbl" title="字形倍率：只缩放字的大小，字格宽度/行距/版心/换行/位置全部不变；标定值见反推规则，拖动可实时对照原扫描微调">字形倍率</span><input id="gsRange" type="range" min="90" max="102" step="0.1" value="{GS*100:.2f}" style="width:92px;accent-color:#1d4ed8;padding:0" aria-label="字形倍率"><span class="lbl" id="gsVal" style="min-width:46px">{GS*100:.2f}%</span>
</div>
<div class="metrics" id="metrics"></div>
<div id="drawer"><div class="legend"><b>全册页索引（按 PDF 页序）</b>
<span>封面：黄</span><span>目录：紫蓝</span><span>元数据：灰</span><span>封底/杂页：浅紫</span><span>正文：白</span>
<span style="margin-left:auto">快捷键：← → 翻页 · G 全册缩略图 · A 锚点 · C 复制 · Esc 关闭弹窗/清除高亮</span></div><div class="idxgrid" id="idxgrid"></div></div>
</header>
<div class="main">{''.join(pages_html)}</div>
<div class="modal" id="modal"><div class="mbox"><div class="mhead"><span id="mhead">原件高清</span>
<button id="mclose">关闭 ×</button></div><div class="mbody"><div class="mcanvas" id="mcanvas">
<img id="mimg" alt="原件高清"><svg id="msvg" class="hl"></svg></div></div></div></div>
<div class="modal" id="fontModal"><div class="mbox"><div class="mhead"><span>书刊 / 阅读字体总览 · 点击任意卡片立即应用（内嵌字体跨机可用，系统字体依赖本机）</span>
<button id="fclose">关闭 ×</button></div><div class="mbody" style="text-align:left"><div class="fgrid" id="fontCmpGrid"></div></div></div></div>
<div class="ovmodal" id="ovModal"><div class="ovbox">
<div class="ovhead"><b>全册多页缩略图总览 · 逐页双版等比例对照</b>
<span class="lbl" id="ovStat"></span>
<div class="ovtools">
<select id="ovFilter" aria-label="筛选页面"><option value="all">全部页</option>
<option value="title">文章起始大标题页</option><option value="ptitle">含文中标题页</option>
<option value="dense">密排档页</option><option value="table">含表格页</option><option value="footnote">含脚注页</option>
<option value="reconciled">原生块补行页</option><option value="other">非正文页</option></select>
<select id="ovSize" aria-label="缩略图尺寸"><option value="150">小</option><option value="205" selected>中</option><option value="270">大</option></select>
<button id="ovLocate" title="滚动到当前正在看的页">定位当前页</button>
<button id="ovClose">关闭 ×</button></div></div>
<div class="ovbody" id="ovBody"><div class="ovgrid" id="ovGrid"></div></div>
</div></div>
<div id="toast"></div>
<script>
const STATS={json.dumps(stats,ensure_ascii=False)};
const RULE={json.dumps(rule,ensure_ascii=False)};
const TOTALS={json.dumps(totals,ensure_ascii=False)};
const FONTS={json.dumps(FONT_PRESETS,ensure_ascii=False)};
const DEF_FK={json.dumps(DEFAULT_FONT_KEY)},DEF_FW={json.dumps(DEFAULT_FONT_WEIGHT)};
const HI_W={HI_WIDTH};
const $=id=>document.getElementById(id);
let cur=0,curFont=FONTS.find(f=>f.key===DEF_FK)||FONTS[0],lastQuads=[];
FONTS.forEach(f=>{{const o=document.createElement('option');o.value=f.key;o.textContent=f.label;$('fontSel').appendChild(o);}});
$('fontSel').value=curFont.key;
$('idxgrid').innerHTML=STATS.map(s=>`<button class="idx ${{s.class}}" data-go="${{s.idx}}" title="PDF 第 ${{s.page}} 页 · ${{s.class}} · ${{s.tier}} · 填充 ${{Math.round(s.fill_ratio*100)}}% · ${{s.ocr_chars}} 字">${{s.page}}</button>`).join('');
function fontDesc(){{const w=$('weightSel').value||curFont.weight;return curFont.short+' · '+w+'（'+curFont.src+'）';}}
function esc(s){{return String(s).replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[c]);}}
function glyphVal(){{return +(document.documentElement.style.getPropertyValue('--gs')||RULE.glyph_scale||1);}}
function applyGlyph(){{const v=glyphVal();
 $('gsVal').textContent=(v*100).toFixed(2)+'%';
 document.querySelectorAll('section.pg.show .fhint').forEach(e=>{{e.textContent=fontDesc()+' · 常规 '+RULE.normal_font_px+'px/'+RULE.normal_line_height_px+'px · 密排 '+RULE.dense_font_px+'px/'+RULE.dense_line_height_px+'px · 字形 ×'+v.toFixed(3)+' · 框宽 '+RULE.frame_width_px+'px';}});
 updateMetrics();
}}
function applyFont(){{
 const w=$('weightSel').value||curFont.weight;
 for(const el of [document.documentElement,document.body]){{
  el.style.setProperty('--ff',curFont.family);
  el.style.setProperty('--fw',w);
  el.style.setProperty('--stroke',curFont.stroke);
 }}
 document.querySelectorAll('section.pg.show .fhint').forEach(e=>e.textContent=
  fontDesc()+' · 常规 '+RULE.normal_font_px+'px/'+RULE.normal_line_height_px+'px · 密排 '
  +RULE.dense_font_px+'px/'+RULE.dense_line_height_px+'px · 字形 ×'+glyphVal().toFixed(3)+' · 框宽 '+RULE.frame_width_px+'px');
 document.querySelectorAll('#fontCmpGrid .fcard').forEach(e=>e.classList.toggle('on',e.dataset.fk===curFont.key));
 if($('ovModal').classList.contains('open')){{
  ovBuilt.clear();
  $('ovGrid').querySelectorAll('.ovres').forEach(e=>{{e.innerHTML='';}});
  ovObserve();
 }}
 updateMetrics();
}}
function openFontCmp(){{
 const bodyLines=[...document.querySelectorAll('section.pg.show .frame .line[data-bt="text"][data-txt]')]
  .map(e=>e.dataset.txt).filter(t=>t.length>=18).sort((a,b)=>b.length-a.length);
 const raw=bodyLines[0]||'大学国际经济学院教授马西罗·德塞索博士说：“事情要回溯到一九七一年美元的浮动。”';
 const sample=esc(raw.slice(0,28));
 $('fontCmpGrid').innerHTML=FONTS.map(f=>
  `<div class="fcard ${{f.key===curFont.key?'on':''}}" data-fk="${{f.key}}">`+
  `<div class="fname"><span>${{esc(f.label)}}</span><span class="hint">${{f.src}}</span></div>`+
  `<div class="fsample" style="font-family:${{esc(f.family)}};font-weight:${{f.weight}};-webkit-text-stroke:${{f.stroke}}">${{sample}}</div></div>`).join('');
 $('fontModal').classList.add('open');
}}
function closeFontCmp(){{$('fontModal').classList.remove('open');}}
function fitZoom(){{
 const v=$('zoomSel').value;
 const z=v==='auto'?Math.max(.45,Math.min(1,($('viewSel').value==='both'?window.innerWidth-72:window.innerWidth-40)/(RULE.paper_width_px*2+60))):(+v/100);
 document.documentElement.style.setProperty('--z',z.toFixed(3));
}}
function toast(msg){{const t=$('toast');t.textContent=msg;t.style.display='block';clearTimeout(t._h);t._h=setTimeout(()=>t.style.display='none',1700);}}
function quadPoints(q){{
 const p=q.split(',').map(Number);
 if(p.length===4) return `${{p[0]}},${{p[1]}} ${{p[2]}},${{p[1]}} ${{p[2]}},${{p[3]}} ${{p[0]}},${{p[3]}}`;
 if(p.length>=8) return Array.from({{length:p.length/2}},(_,k)=>`${{p[2*k]}},${{p[2*k+1]}}`).join(' ');
 return '';
}}
function paintQuads(g,quads){{
 if(!g)return;
 g.innerHTML=quads.map(q=>{{const pts=quadPoints(q);return pts?`<polygon points="${{pts}}"></polygon>`:'';}}).join('');
}}
function clearHL(){{
 lastQuads=[];
 document.querySelectorAll('.line.active,.anchor.active,.native-table.active,.toc-row.active,.toc-tag.active,.cov.active').forEach(e=>e.classList.remove('active'));
 const g=$('hlg'+cur); if(g)g.innerHTML='';
 const m=$('msvg'); if(m)m.innerHTML='';
}}
function updateMetrics(){{
 const s=STATS[cur];
 $('pageInd').textContent=`第 ${{s.page}} / ${{STATS.length}} 页`;
 const same=s.ocr_lines===s.restored_lines&&s.ocr_chars===s.restored_chars;
 $('metrics').innerHTML=
  `<b>PDF 第 ${{s.page}} 页 · ${{s.class}}</b>`+
  `<span class="${{same?'ok':'warn'}}">${{same?'守恒 ✓':'守恒 ✗'}} 行 ${{s.ocr_lines}} = ${{s.flow_lines}}正文+${{s.table_lines}}表格+${{s.pageno_lines}}页码+${{s.anchor_lines}}锚点 · 字 ${{s.ocr_chars}} = ${{s.restored_chars}}</span>`+
  `<span class="chip">原生块 ${{s.native_blocks}} · 表格块 ${{s.table_blocks}} · 脚注 ${{s.footnote_lines}} · 段首 ${{s.para_starts}} · 标题 ${{s.titles}}</span>`+
  `<span class="chip">页码 ${{s.page_label||'—'}}${{s.pageno_inferred?'（推算）':''}}</span>`+
  `<span class="chip">行宽误差 ≤ ${{s.max_line_width_err_em.toFixed(2)}}em · 末行溢出 ≤ ${{s.max_tail_overflow_em.toFixed(2)}}em</span>`+
  `<span class="chip">档位 ${{s.tier}} · ${{s.body_font_px}}px / 行距 ${{s.line_height_px}}px · 填充 ${{Math.round(s.fill_ratio*100)}}% · 距页码 ${{s.gap_to_pageno_px}}px`+
  `${{s.has_doc_title?' · 大标题顶 '+s.top_px+'px（下沉 '+RULE.title_sink_px+'px）':''}}`+
  `${{s.ptitles?' · 文中标题×'+s.ptitles+'（同正文号加粗；小节上下空 '+RULE.paragraph_title_blank_px+'px，编号条目紧凑）':''}}`+
  `${{s.pn_label_recovered?' · 页码标签由几何恢复':''}}</span>`+
  `${{s.block_reconciled.length?`<span class="chip">行级 OCR 漏检 · 原生块补行 ${{s.block_reconciled.join('、')}}</span>`:''}}`+
  `<span class="chip">${{fontDesc()}} · 字形 ×${{glyphVal().toFixed(3)}} · 天头 ${{RULE.frame_top_px}}px · 页码顶 ${{RULE.pageno_top_px}}px · 框宽 ${{RULE.frame_width_px}}px</span>`+
  `<span class="chip">全册 ${{TOTALS.pages}} 页 / ${{TOTALS.ocr_lines}} 行 / ${{TOTALS.ocr_chars}} 字 / mismatch ${{TOTALS.mismatch}}</span>`;
}}
function show(i,noScroll){{
 clearHL();
 cur=(i+STATS.length)%STATS.length;
 document.querySelectorAll('section.pg').forEach((e,k)=>e.classList.toggle('show',k===cur));
 document.querySelectorAll('[data-go]').forEach(e=>e.classList.toggle('on',+e.dataset.go===cur));
 $('jump').value=STATS[cur].page; $('slider').value=STATS[cur].page;
 $('prev').disabled=cur===0; $('next').disabled=cur===STATS.length-1;
 applyFont();
 try{{history.replaceState(null,'','?p='+STATS[cur].page);}}catch(e){{}}
 if($('modal').classList.contains('open'))openHi();
 ovMarkCurrent();
 if(!noScroll)window.scrollTo(0,0);
}}
function openHi(){{
 const s=STATS[cur],h=Math.round(s.height*HI_W/s.width);
 $('mhead').textContent=`原件高清 · PDF 第 ${{s.page}} 页 · 原生 ${{s.width}}×${{s.height}} · 显示 ${{HI_W}}×${{h}} · 红框为溯源行`;
 $('mimg').src=s.hi; $('mimg').style.width=HI_W+'px'; $('mimg').style.height=h+'px';
 $('msvg').setAttribute('viewBox',`0 0 ${{s.width}} ${{s.height}}`);
 $('msvg').style.width=HI_W+'px'; $('msvg').style.height=h+'px';
 paintQuads($('msvg'),lastQuads);
 $('modal').classList.add('open');
 if(lastQuads.length){{
  const p=lastQuads[0].split(',').map(Number);
  const cx=(p[0]+p[2])/2/s.width*HI_W, cy=(p[1]+p[3])/2/s.height*h;
  const b=$('modal').querySelector('.mbody');
  b.scrollLeft=Math.max(0,cx-b.clientWidth/2); b.scrollTop=Math.max(0,cy-b.clientHeight/2);
 }}
}}
function closeHi(){{$('modal').classList.remove('open');}}
document.querySelectorAll('section.pg').forEach((sec,i)=>{{
 sec.querySelectorAll('.line,.anchor,.native-table,.table-cap span,.toc-row,.toc-tag,.cov').forEach(el=>{{
  el.onclick=()=>{{
   clearHL();
   el.classList.add('active');
   const qs=[el.dataset.quad, ...(el.dataset.extraQuads?el.dataset.extraQuads.split(';'):[]),
             el.dataset.blockBbox].filter(Boolean);
   lastQuads=qs;
   paintQuads($('hlg'+i),qs);
   if($('modal').classList.contains('open'))openHi();
  }};
 }});
 sec.querySelectorAll('[data-open-hi]').forEach(el=>el.ondblclick=()=>{{show(+el.dataset.openHi,true);openHi();}});
}});
$('fontSel').onchange=()=>{{curFont=FONTS.find(f=>f.key===$('fontSel').value);$('weightSel').value='';applyFont();}};
$('weightSel').onchange=applyFont;
$('gsRange').oninput=()=>{{document.documentElement.style.setProperty('--gs',(+$('gsRange').value/100).toFixed(3));applyGlyph();}};
$('fontCmpBtn').onclick=openFontCmp;
$('fclose').onclick=closeFontCmp;
$('fontModal').onclick=e=>{{if(e.target===$('fontModal'))closeFontCmp();}};
$('fontCmpGrid').onclick=e=>{{const c=e.target.closest('.fcard');if(!c)return;
 curFont=FONTS.find(f=>f.key===c.dataset.fk);$('fontSel').value=curFont.key;$('weightSel').value='';applyFont();closeFontCmp();}};
$('viewSel').onchange=()=>{{document.body.dataset.view=$('viewSel').value;fitZoom();}};
$('zoomSel').onchange=fitZoom;
window.addEventListener('resize',fitZoom);
$('anchorBtn').onclick=()=>{{
 document.body.classList.toggle('show-anchors');
 $('anchorBtn').classList.toggle('on',document.body.classList.contains('show-anchors'));
 $('anchorBtn').textContent=document.body.classList.contains('show-anchors')?'隐藏噪声锚点':'显示噪声锚点';
}};
$('idxBtn').onclick=()=>{{$('drawer').classList.toggle('open');$('idxBtn').classList.toggle('on',$('drawer').classList.contains('open'));}};
document.querySelectorAll('#idxgrid .idx').forEach(b=>b.onclick=()=>{{show(+b.dataset.go);$('drawer').classList.remove('open');$('idxBtn').classList.remove('on');}});
$('prev').onclick=()=>show(cur-1); $('next').onclick=()=>show(cur+1);
$('go').onclick=()=>{{const v=+$('jump').value;if(v>=1&&v<=STATS.length)show(v-1);}};
$('jump').onkeydown=e=>{{if(e.key==='Enter')$('go').click();}};
$('slider').oninput=()=>show(+$('slider').value-1);
$('copyBtn').onclick=()=>{{
 const txt=[];
 document.querySelectorAll('section.pg.show .frame .line,section.pg.show .frame .native-table,section.pg.show .frame .toc-row,section.pg.show .frame .toc-tag,section.pg.show .frame .cov').forEach(e=>{{
  if(e.dataset.txt!==undefined)txt.push(e.dataset.txt);
 }});
 const pn=document.querySelector('section.pg.show .pageno');
 if(pn&&pn.dataset.label)txt.push(pn.dataset.label);
 const s=txt.join('\\n');
 if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(s).then(()=>toast('已复制本页文本 '+s.length+' 字'));
 else{{const t=document.createElement('textarea');t.value=s;document.body.appendChild(t);t.select();document.execCommand('copy');t.remove();toast('已复制本页文本 '+s.length+' 字');}}
}};
document.querySelectorAll('[data-zoom-scan]').forEach(b=>b.onclick=()=>{{show(+b.dataset.zoomScan,true);openHi();}});
$('mclose').onclick=closeHi;
$('modal').onclick=e=>{{if(e.target===$('modal'))closeHi();}};
document.addEventListener('keydown',e=>{{
 if(e.key==='Escape'){{closeOv();closeHi();closeFontCmp();clearHL();$('drawer').classList.remove('open');return;}}
 if(['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName))return;
 if(e.key==='ArrowLeft'||e.key==='Home'){{e.preventDefault();show(e.key==='Home'?0:cur-1);}}
 if(e.key==='ArrowRight'||e.key==='End'){{e.preventDefault();show(e.key==='End'?STATS.length-1:cur+1);}}
 if(e.key==='a'||e.key==='A')$('anchorBtn').click();
 if(e.key==='c'||e.key==='C')$('copyBtn').click();
 if(e.key==='g'||e.key==='G')openOv();
}});
const OV_W=RULE.paper_width_px, OV_H=RULE.paper_height_px;
let ovSize=205, ovObserver=null;
const ovBuilt=new Set();
function ovFilterMatch(s){{
 const f=$('ovFilter').value;
 if(f==='all')return true;
 if(f==='title')return s.class==='body'&&s.has_doc_title;
 if(f==='ptitle')return s.class==='body'&&s.ptitles>0;
 if(f==='dense')return s.class==='body'&&s.tier==='dense';
 if(f==='table')return s.table_blocks>0;
 if(f==='footnote')return s.footnote_lines>0;
 if(f==='reconciled')return s.block_reconciled.length>0;
 if(f==='other')return s.class!=='body';
 return true;
}}
function buildOvCards(){{
 $('ovGrid').innerHTML=STATS.map((s,i)=>{{
  const tags=[];
  if(s.class!=='body')tags.push(`<span class="ovtag other">${{esc(s.class)}}</span>`);
  if(s.tier==='dense')tags.push('<span class="ovtag dense">密排</span>');
  if(s.class==='body'&&s.has_doc_title)tags.push('<span class="ovtag title">大标题</span>');
  const notes=[];
  if(s.ptitles)notes.push(`<span>文中标题×${{s.ptitles}}</span>`);
  if(s.table_blocks)notes.push(`<span>表格×${{s.table_blocks}}</span>`);
  if(s.footnote_lines)notes.push(`<span>脚注×${{s.footnote_lines}}</span>`);
  if(s.block_reconciled.length)notes.push(`<span class="b">块补行 ${{esc(s.block_reconciled.join('、'))}}</span>`);
  return `<div class="ovcard ${{i===cur?'on':''}}" data-i="${{i}}" data-p="${{s.page}}">`+
   `<div class="ovmeta"><span class="ovp">${{s.page}}</span><span>${{s.page_label||'—'}}</span>`+
   tags.join('')+
   `<span class="ovfill">${{s.body_font_px}}/${{s.line_height_px}}px · ${{Math.round(s.fill_ratio*100)}}%</span></div>`+
   `<div class="ovpair">`+
   `<div class="ovcol"><div class="ovcap">原扫描</div><div class="ovthumb ovscan" data-s="${{esc(s.img)}}"></div></div>`+
   `<div class="ovcol"><div class="ovcap">规则还原</div><div class="ovthumb ovres" data-i="${{i}}"></div></div>`+
   `</div><div class="ovnote">${{notes.join('')}}</div></div>`;
 }}).join('');
 ovApplySize();
 ovApplyFilter();
}}
function ovThumbSize(){{const k=ovSize/OV_W;return {{w:Math.round(OV_W*k),h:Math.round(OV_H*k),k}};}}
function ovApplySize(){{
 const {{w,h}}=ovThumbSize();
 $('ovGrid').style.setProperty('--cardw',(w*2+44)+'px');
 $('ovGrid').querySelectorAll('.ovthumb').forEach(e=>{{e.style.width=w+'px';e.style.height=h+'px';}});
 ovBuilt.clear();
 $('ovGrid').querySelectorAll('.ovres').forEach(e=>{{e.innerHTML='';}});
 ovObserve();
}}
function ovFill(el){{
 const {{k}}=ovThumbSize();
 if(el.classList.contains('ovscan')){{
  if(el.dataset.filled)return;
  const img=document.createElement('img');
  img.src=el.dataset.s; img.loading='lazy'; img.alt='';
  el.appendChild(img); el.dataset.filled='1';
 }}else{{
  const i=+el.dataset.i;
  if(ovBuilt.has(i))return;
  const src=document.querySelector(`section.pg[data-i="${{i}}"] .paper`);
  if(!src)return;
  const clone=src.cloneNode(true);
  clone.removeAttribute('id');
  clone.classList.add('ovclone');
  clone.style.width=OV_W+'px'; clone.style.height=OV_H+'px';
  clone.style.transform=`scale(${{k.toFixed(4)}})`;
  clone.style.margin='0';
  el.innerHTML=''; el.appendChild(clone);
  ovBuilt.add(i);
 }}
}}
function ovObserve(){{
 if(ovObserver)ovObserver.disconnect();
 ovObserver=new IntersectionObserver(es=>{{
  for(const e of es)if(e.isIntersecting)ovFill(e.target);
 }},{{root:$('ovBody'),rootMargin:'450px 0px'}});
 $('ovGrid').querySelectorAll('.ovthumb').forEach(e=>ovObserver.observe(e));
}}
function ovApplyFilter(){{
 let shown=0;
 $('ovGrid').querySelectorAll('.ovcard').forEach(c=>{{
  const ok=ovFilterMatch(STATS[+c.dataset.i]);
  c.classList.toggle('hidden',!ok);
  if(ok)shown++;
 }});
 $('ovStat').textContent=`显示 ${{shown}} / ${{STATS.length}} 页 · 块补行 ${{TOTALS.block_reconciled_lines}} · 点击卡片直达该页`;
 ovObserve();
}}
function ovMarkCurrent(){{
 $('ovGrid').querySelectorAll('.ovcard').forEach(c=>c.classList.toggle('on',+c.dataset.i===cur));
}}
function openOv(){{
 $('ovModal').classList.add('open');
 if(!$('ovGrid').children.length)buildOvCards();
 else{{ovApplySize();ovApplyFilter();}}
 ovMarkCurrent();
 setTimeout(()=>{{
  const c=$('ovGrid').querySelector('.ovcard.on:not(.hidden)')||$('ovGrid').querySelector('.ovcard:not(.hidden)');
  if(c)c.scrollIntoView({{block:'center'}});
 }},30);
}}
function closeOv(){{$('ovModal').classList.remove('open');}}
$('ovBtn').onclick=openOv;
$('ovClose').onclick=closeOv;
$('ovModal').onclick=e=>{{if(e.target===$('ovModal'))closeOv();}};
$('ovFilter').onchange=ovApplyFilter;
$('ovSize').onchange=()=>{{ovSize=+$('ovSize').value;ovApplySize();}};
$('ovLocate').onclick=()=>{{
 const c=$('ovGrid').querySelector('.ovcard.on:not(.hidden)');
 if(c)c.scrollIntoView({{block:'center',behavior:'smooth'}});
 else toast('当前页不在筛选结果中');
}};
$('ovGrid').onclick=e=>{{
 const c=e.target.closest('.ovcard');if(!c)return;
 show(+c.dataset.i);closeOv();
}};
fitZoom();applyFont();
const q=new URLSearchParams(location.search).get('p');
show(q?Math.max(0,Math.min(STATS.length-1,+q-1)):0,true);
</script></body></html>"""
    OUT_HTML.write_text(doc, encoding="utf-8")
    OUT_CHECK.write_text(json.dumps({"rule": rule, "totals": totals,
                                     "pdf": FULL["pdf"], "sha256": FULL["sha256"],
                                     "pages": stats}, ensure_ascii=False, indent=2), encoding="utf-8")
    OUT_INVERSE.write_text(json.dumps(inverse_report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RULE", json.dumps({k: rule[k] for k in
                              ["normal_cw_scan_px", "normal_chars_per_line", "normal_font_px", "normal_line_height_px",
                               "dense_cw_scan_px", "dense_chars_per_line", "dense_font_px", "dense_line_height_px",
                               "small_font_px", "small_line_height_px",
                               "safe_content_px", "frame_width_px", "frame_left_px",
                               "frame_top_px", "pageno_top_px", "pageno_bottom_px", "title_font_px",
                               "title_top_px", "title_sink_px",
                               "paragraph_title_blank_top_px", "paragraph_title_blank_bottom_px",
                               "paragraph_title_min_width_em",
                               "title_gap_top_px", "title_gap_bottom_px", "footnote_font_px",
                               "footnote_gap_px", "index_font_px", "table_font_px",
                               "toc_line_height_px", "toc_l1_font_px", "toc_l2_font_px",
                               "toc_group_gap_px", "toc_box_indent_px", "toc_box_wrap_px",
                               "toc_source_indent_px", "toc_heading_pitch_px",
                               "toc_dot_pitch_px", "toc_dot_width_px", "toc_dot_dy_px",
                               "pageno_even_pdf_left", "pageno_odd_pdf_left"]}, ensure_ascii=False))
    print("TOTALS", json.dumps(totals, ensure_ascii=False))
    bad = [s["page"] for s in stats if s["ocr_lines"] != s["restored_lines"]
           or s["ocr_chars"] != s["restored_chars"]]
    print("CONSERVATION_MISMATCH_PAGES", bad)
    print("SAVED", OUT_HTML)


if __name__ == "__main__":
    main()
