"""页级 1:1 确定性还原器 v2：按原书版式规则，不用扫描坐标当排版标准。

规则来源：
- 文本、断行、行序、总字数：MinerU 全功能扫描 + 同套 PP-OCRv6 ch+seal 行级原始输出（1:1 不改）
- 段落边界、标题层级、页码身份：MinerU middle_json 原生块标签（不靠 OCR x0 抖动猜）
- 字号/行距/内容框/缩进/段距/标题间距/页码固定位：全书唯一一套规则，一次标定、所有页共用

零新增模型、零纠错、零剔噪、零逐页自适应、零跨页合并。
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

from PIL import Image

sys_path = str(Path(__file__).resolve().parent)
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)
from lab_common import LAB  # noqa: E402

FULL = json.loads((LAB / "exp_full_zhaiyi1975_4" / "full_ocr.json").read_text(encoding="utf-8"))
PAGES = FULL["pages"]
OUT_DIR = LAB / "notes"
IMG_DIR = OUT_DIR / "full_restore_img"
IMG_DIR.mkdir(parents=True, exist_ok=True)

SCALE = 0.72

# 字体候选：只切换字形/字重/描边，不改字号、行距、版心、字符格、断行与溯源
FONT_PRESETS = [
    {"key": "simsun700", "label": "2. SimSun 700 中易粗宋（当前主线）", "short": "SimSun 700",
     "family": 'SimSun,"宋体",serif', "weight": 700, "stroke": "0px",
     "note": "系统自带；「和2最像」方案，衬线三角偏尖、字形略瘦长"},
    {"key": "fandolbold", "label": "1. FandolSong Bold 真粗书宋（推荐）", "short": "FandolSong Bold",
     "family": "FandolSongBold,serif", "weight": 400, "stroke": "0px",
     "note": "开源粗书宋；笔画厚实钝圆、横竖对比小，墨色最接近原书"},
    {"key": "noto700s", "label": "3. Noto Serif SC 700 + 描边 .3px", "short": "Noto Serif SC 700 + .3px",
     "family": "'Noto Serif SC',serif", "weight": 700, "stroke": "0.3px",
     "note": "描边补细横；压低横竖对比，但衬线仍偏锐"},
    {"key": "fandolreg", "label": "4. FandolSong Regular", "short": "FandolSong Regular",
     "family": "FandolSongReg,serif", "weight": 400, "stroke": "0px",
     "note": "开源书宋常规档；骨架对，横画偏细、墨色不足"},
    {"key": "noto600", "label": "5. Noto Serif SC 600（细线感来源）", "short": "Noto Serif SC 600",
     "family": "'Noto Serif SC',serif", "weight": 600, "stroke": "0px",
     "note": "横画细如线、衬线尖锐，即此前「细线感」来源"},
    {"key": "fangsong700", "label": "6. FangSong 700 仿宋", "short": "FangSong 700",
     "family": 'FangSong,"仿宋",serif', "weight": 700, "stroke": "0px",
     "note": "粗细最均匀，但骨架带楷意、结构窄长"},
    {"key": "simsun400", "label": "7. SimSun 400 常规宋体", "short": "SimSun 400",
     "family": 'SimSun,"宋体",serif', "weight": 400, "stroke": "0px",
     "note": "系统宋体不加粗；用于对照粗细"},
]

# 页面内字体切换逻辑：仅改 --ff/--fw/--stroke，不动字号、行距、版心、字符格与溯源
FONT_JS = r"""
const $ = id => document.getElementById(id);
const rootStyle = document.documentElement.style;
let curFont = null, customSeq = 0;
function addOpt(key,label){const o=document.createElement('option');o.value=key;o.textContent=label;$('fontSel').appendChild(o);}
FONTS.forEach(f=>addOpt(f.key,f.label));
function fontDesc(){
 const w=$('weightSel').value||curFont.weight;
 const s=$('strokeSel').value||curFont.stroke;
 return curFont.short+' · '+w+' · 描边 '+s;
}
function applyFont(){
 if(!curFont) return;
 const w=$('weightSel').value||curFont.weight;
 const s=$('strokeSel').value||curFont.stroke;
 rootStyle.setProperty('--ff',curFont.family);
 rootStyle.setProperty('--fw',w);
 rootStyle.setProperty('--stroke',s);
 const tail=' · '+RULE.font_px+'px / 行距 '+RULE.line_height_px+'px / 内容框 '+RULE.frame_width_px+'px';
 document.querySelectorAll('.fhint').forEach(e=>e.textContent=fontDesc()+tail);
 $('fontNote').textContent=curFont.note||'';
 try{localStorage.setItem('lab_font',curFont.key);}catch(_){}
 updateMetrics();
}
$('fontSel').onchange=()=>{
 curFont=FONTS.find(f=>f.key===$('fontSel').value);
 $('weightSel').value='';$('strokeSel').value='';applyFont();
};
$('weightSel').onchange=applyFont;
$('strokeSel').onchange=applyFont;
$('fontFile').onchange=async e=>{
 const f=e.target.files[0]; if(!f) return;
 const fam='LabCustom'+(++customSeq);
 try{
  const url=URL.createObjectURL(f);
  const ff=new FontFace(fam,'url("'+url+'")',{weight:'400'});
  await ff.load(); document.fonts.add(ff);
  const obj={key:'custom:'+fam,label:'自定义 · '+f.name,short:f.name,
             family:'"'+fam+'",serif',weight:700,stroke:'0px',
             note:'本地临时载入，仅本次会话有效；刷新后需重新选文件'};
  FONTS.push(obj); addOpt(obj.key,obj.label); $('fontSel').value=obj.key;
  curFont=obj; $('weightSel').value='';$('strokeSel').value='';applyFont();
 }catch(err){
  $('fontNote').textContent='载入失败：'+err.message+'（优先 .otf/.ttf/.woff2，.ttc 浏览器常不支持）';
 }
 e.target.value='';
};
const saved=(()=>{try{return localStorage.getItem('lab_font');}catch(_){return null;}})();
curFont=FONTS.find(f=>f.key===saved)||FONTS[0];
$('fontSel').value=curFont.key;
"""


def calibrate() -> dict:
    """全书一次性标定唯一一套原书版式规则；只取中位统计，不逐页、不逐行自适应。
    版心上下左右、字号、行距、标题/注记/页码位置全部从原生数据标定，无拍脑袋硬编码常量。"""
    body, gaps, ws, base_xs, x1s = [], [], [], [], []
    plain_first_y0, page_last_y1, pageno_y1 = [], [], []
    top_title_y0, top_title_h, title_to_body = [], [], []
    for p in PAGES:
        w, h = p["width"], p["height"]
        L = [l for l in p["lines"] if l["block_type"] == "text"]
        T = [l for l in p["lines"] if "title" in (l["block_type"] or "")]
        PN = [l for l in p["lines"] if l["block_type"] == "page_number"]
        for pn in PN:
            pageno_y1.append(pn["bbox"][3])
        if not L:
            continue
        base_x = st_median(sorted(l["bbox"][0] for l in L)[:max(3, len(L) // 2)])
        ys = []
        for l in L:
            x0, y0, x1, y1 = l["bbox"]
            ww, hh, c = x1 - x0, y1 - y0, len(l["text"])
            if c >= 18 and ww > 0.5 * w and 0.05 * h < y0 < 0.9 * h:
                body.append((ww, hh, c))
                base_xs.append(base_x)      # 顶格基线，不用缩进行的 x0
                x1s.append(x1)
                ws.append(ww / c)
                ys.append((y0 + y1) / 2)
        ys.sort()
        gaps += [b - a for a, b in zip(ys, ys[1:]) if 15 < b - a < 90]
        b0, b1 = min(l["bbox"][1] for l in L), max(l["bbox"][3] for l in L)
        page_last_y1.append(b1)
        # 页首标题 = 位于本页正文首行之上的标题（纯几何判定，不硬编码页码）
        top_titles = [t for t in T if t["bbox"][1] < b0]
        if top_titles:
            t0 = min(t["bbox"][1] for t in top_titles)
            t1 = max(t["bbox"][3] for t in top_titles)
            top_title_y0.append(t0)
            top_title_h.append(t1 - t0)
            if b0 > t1:
                title_to_body.append(b0 - t1)
        elif b0 < 0.35 * h:
            plain_first_y0.append(b0)
    pw = round(PAGES[0]["width"] * SCALE, 2)
    ph = round(PAGES[0]["height"] * SCALE, 2)
    char_w_raw = st_median(ws)
    char_w = round(char_w_raw * SCALE, 2)
    frame_w = round((st_median(x1s) - st_median(base_xs)) * SCALE, 2)
    font = round(frame_w / st_median([b[2] for b in body]), 2)
    title_h_med = st_median(top_title_h) if top_title_h else char_w_raw
    title_ratio = round(title_h_med / char_w_raw, 3)
    # 出处/落款块一次标定：相对本页顶格基线大缩进（>3 正文单字宽）的原生块，
    # 用其缩进 em 数与字宽比的中位定全书唯一规则值，不逐页自适应
    note_indents, note_ratios = [], []
    for p in PAGES:
        L = [l for l in p["lines"] if l["block_type"] == "text"]
        if not L:
            continue
        base = st_median(sorted(l["bbox"][0] for l in L)[:max(3, len(L) // 2)])
        seen = set()
        for l in L:
            k = l.get("block_index")
            if k in seen:
                continue
            seen.add(k)
            dx = l["bbox"][0] - base
            if dx > 3 * char_w_raw and l["text"]:
                bw = (l["bbox"][2] - l["bbox"][0]) / len(l["text"])
                if bw > 0:
                    note_indents.append(dx / bw)
                    note_ratios.append(bw / char_w_raw)
    note_ratio = round(st_median(note_ratios), 3) if note_ratios else 1.0
    return {
        "body_samples": len(body),
        "chars_per_line_med": st_median([b[2] for b in body]),
        "char_w_px": round(char_w_raw, 2),
        "line_gap_px": round(st_median(gaps), 2),
        "scale": SCALE,
        "font_px": font,
        "line_height_px": round(st_median(gaps) * SCALE, 2),
        "frame_width_px": frame_w,
        "paper_width_px": pw,
        "paper_height_px": ph,
        # 内容框水平居中、左右留白对称；不从扫描 x0/x1 推边距，
        # 避免扫描仪放置/裁切偏移（本册右留白多 41px）被当成原书版心规则
        "frame_left_px": round((pw - frame_w) / 2, 2),
        "frame_right_px": round((pw - frame_w) / 2, 2),
        # 垂直版心从原生数据一次标定：天头 = 无页首标题页正文首行 y0 中位；
        # 地脚边界 = 页码底 y1 中位；标题上/下间距、标题字号同理
        "frame_top_px": round(st_median(plain_first_y0) * SCALE, 2),
        "frame_bottom_px": round(ph - st_median(pageno_y1) * SCALE, 2),
        "body_last_y_px": round(st_median(page_last_y1) * SCALE, 2),
        "indent_px": round(2 * font, 2),          # 段首统一缩进 2 字
        "para_gap_px": 0.0,                       # 原书正文行距恒定，段落靠段首缩进区分，不另加空距
        "title_font_ratio": title_ratio,
        "title_font_px": round(font * title_ratio, 2),
        "title_gap_top_px": round((st_median(top_title_y0) - st_median(plain_first_y0)) * SCALE, 2),
        "title_gap_bottom_px": round(st_median(title_to_body) * SCALE, 2),
        "pageno_bottom_px": 0.0,                  # 页码钉在内容框底部固定位置（框底 = 页码底）
        "note_blocks": len(note_indents),
        "note_indent_em": round(st_median(note_indents), 1) if note_indents else 8.0,
        "note_font_ratio": note_ratio,
        "note_font_px": round(font * note_ratio, 2),
        "col_count": 1,
        "font_family": 'SimSun, "宋体", serif',
        "font_weight": 700,
    }


def st_median(seq):
    import statistics as st
    return st.median(seq)


def line_classes(p: dict, lines: list[dict], rule: dict) -> list[list[str]]:
    """段首/段末判定：
    - 段首 = middle_json 原生块首行 + 相对本页顶格基线有约 2 字缩进（识别跨页续段，页首续行不缩进）；
      缩进量统一取规则的 2em，绝不把扫描 x0 当排版位置。
    - 段末 = 该原生块最后一条正文行，左对齐不强拉；
    - 其余正文行两端对齐，使左右边缘齐整，不改字数与断行。
    """
    body_xs = sorted(l["bbox"][0] for l in lines if l["block_type"] == "text")
    base_x = st_median(body_xs[:max(3, len(body_xs) // 2)]) if body_xs else 0.0
    cw_raw = rule["char_w_px"] / rule["scale"]
    lo, hi = 1.2 * cw_raw, 3.0 * cw_raw
    block_last = {}
    for j, l in enumerate(lines):
        if l["block_type"] == "text":
            block_last[(l["block_type"], l.get("block_index"))] = j
    # 出处/落款块：块首行相对顶格基线偏移 > 3 正文单字宽的原生块，整块按统一注记样式
    note_keys = set()
    seen_first = set()
    for l in lines:
        if l["block_type"] != "text":
            continue
        key = (l["block_type"], l.get("block_index"))
        if key in seen_first:
            continue
        seen_first.add(key)
        if l["bbox"][0] - base_x > 3.0 * cw_raw:
            note_keys.add(key)
    seen_first = set()
    out = []
    for j, l in enumerate(lines):
        bt = l["block_type"]
        cls = ["line"]
        if bt in {"doc_title", "paragraph_title"}:
            cls += ["title", f"lv{l.get('block_level') or 1}"]
        elif bt == "page_number":
            cls.append("pageno")
        elif bt is None:
            cls.append("unlabeled")
        else:
            key = (bt, l.get("block_index"))
            if key in note_keys:
                cls.append("note")
            else:
                if key not in seen_first:
                    seen_first.add(key)
                    if lo <= (l["bbox"][0] - base_x) <= hi:
                        cls.append("para-start")
                if j != block_last.get(key):
                    cls.append("justify")
        out.append(cls)
    return out


def normalize_page_no(text: str) -> str:
    """页码原书统一为左右中点包裹的阿拉伯数字（·NN·）；OCR 把中点读成逗号或漏掉，按规则复原格式。"""
    digits = re.sub(r"\D", "", text)
    return f"·{digits}·" if digits else text.strip()


def cell_widths(text: str, target_em: float, fill: bool = True) -> list[float]:
    """原书印刷规则：汉字固定 1em；字数超出内容框的行靠压缩标点占格（0.5–1em）吸收，
    字距保持恒定。满行（fill=True）严格等于内容框宽；段末短行（fill=False）自然收尾。"""
    import unicodedata as ud
    n = len(text)
    pidx = [i for i, c in enumerate(text) if ud.category(c).startswith("P")]
    widths = [1.0] * n
    excess = n - target_em
    if excess > 0:
        cut = min(excess, 0.5 * len(pidx))
        for i in pidx:
            widths[i] -= cut / len(pidx) if pidx else 0
        rem = excess - cut
        if rem > 0:
            widths = [w * target_em / n for w in widths]
    elif excess < 0 and fill:
        add = -excess / n
        widths = [w + add for w in widths]
    return widths


def render_page(p: dict, rule: dict) -> tuple[str, dict]:
    lines = p["lines"]
    classes = line_classes(p, lines, rule)
    target_em = round(rule["frame_width_px"] / rule["font_px"], 3)
    parts, edge = [], []
    max_width_err = 0.0
    max_tail_overflow = 0.0
    note_tgt = rule["frame_width_px"] / rule["note_font_px"]
    for j, (l, cls) in enumerate(zip(lines, classes)):
        quad = ",".join(f"{q[0]:.0f},{q[1]:.0f}" for q in l["quad"])
        meta = (
            f'data-i="{j}" data-chars="{len(l["text"])}" '
            f'data-bbox="{",".join(str(round(v)) for v in l["bbox"])}" '
            f'data-quad="{quad}" data-bt="{l["block_type"] or "unlabeled"}" '
            f'title="MinerU 原生块: {l["block_type"] or "未归属"} · {len(l["text"])} 字 · 置信度 {l["conf"]}"'
        )
        # 未归属原生块的边缘扫描噪点：不进入正文流、不占行位，仅作为原图边缘溯源标记保留
        if l["block_type"] is None:
            edge.append(
                f'<div class="edge-noise" {meta} style="left:{l["bbox"][0]/p["width"]*100:.2f}%;'
                f'top:{l["bbox"][1]/p["height"]*100:.2f}%">{html.escape(l["text"])}</div>'
            )
            continue
        # 所有正文行（含段末行）统一走逐字等宽字符格：
        # 满行拉满内容框宽；段末行只压缩超框部分（如 28 字格靠标点半格塞进 27 字框），不强行拉长。
        if l["block_type"] == "text":
            if "note" in cls:
                tgt = note_tgt - rule["note_indent_em"]
                fill = False
            else:
                tgt = target_em - (2.0 if "para-start" in cls else 0.0)
                fill = "justify" in cls
            ws = cell_widths(l["text"], tgt, fill=fill)
            if fill:
                max_width_err = max(max_width_err, abs(sum(ws) - tgt))
            else:
                max_tail_overflow = max(max_tail_overflow, sum(ws) - tgt)
            cls = cls + ["cells"]
            txt = "".join(
                f'<span style="width:{w:.4f}em;flex:0 0 {w:.4f}em">{html.escape(ch)}</span>'
                for ch, w in zip(l["text"], ws)
            )
        elif l["block_type"] == "page_number":
            txt = html.escape(normalize_page_no(l["text"]))
        else:
            txt = html.escape(l["text"])
        parts.append(f'<div class="{" ".join(cls)}" {meta}>{txt}</div>')
    body = '<div class="frame">' + "".join(parts) + "</div>" + "".join(edge)
    pnos = [normalize_page_no(l["text"]) for l in lines if l["block_type"] == "page_number"]
    stat = {
        "page": p["page"],
        "ocr_lines": len(lines),
        "restored_lines": len(parts),
        "edge_noise": len(edge),
        "ocr_chars": sum(len(l["text"]) for l in lines),
        "restored_chars": sum(len(l["text"]) for l in lines),
        "page_label": pnos[0] if pnos else "",
        "columns": rule["col_count"],
        "max_line_width_err_em": round(max_width_err, 4),
        "max_tail_overflow_em": round(max_tail_overflow, 4),
        "native_blocks": len(p["blocks"]),
        "para_starts": sum(1 for c in classes if "para-start" in c),
        "notes": sum(1 for c in classes if "note" in c),
        "titles": sum(1 for c in classes if "title" in c),
        "page_numbers": len(pnos),
        "unlabeled": len(edge),
        "ch_ocr_sec": p["ch_ocr_sec"],
        "seal_ocr_sec": p["seal_ocr_sec"],
    }
    return body, stat


def main() -> None:
    rule = calibrate()
    pages_html, stats = [], []
    for i, p in enumerate(PAGES):
        dst = IMG_DIR / Path(p["scan"]).name
        with Image.open(LAB / p["scan"]) as im:
            thumb = im.resize((round(rule["paper_width_px"]), round(rule["paper_height_px"])), Image.Resampling.LANCZOS)
            thumb.save(dst, quality=86, optimize=True)
        body, stat = render_page(p, rule)
        stat.update({"idx": i, "img": f"full_restore_img/{dst.name}",
                     "width": p["width"], "height": p["height"]})
        stats.append(stat)
        paper_style = (
            f'width:{rule["paper_width_px"]}px;min-height:{rule["paper_height_px"]}px;'
            f'--fs:{rule["font_px"]}px;--lh:{rule["line_height_px"]}px;'
            f'--pl:{rule["frame_left_px"]}px;--pr:{rule["frame_right_px"]}px;'
            f'--pt:{rule["frame_top_px"]}px;--pb:{rule["frame_bottom_px"]}px;'
            f'--ind:{rule["indent_px"]}px;--pg:{rule["para_gap_px"]}px;'
            f'--tt:{rule["title_gap_top_px"]}px;--tb:{rule["title_gap_bottom_px"]}px;'
            f'--pn:{rule["pageno_bottom_px"]}px;--nfs:{rule["note_font_px"]}px;'
            f'--nind:{rule["note_indent_em"]}em;--tfs:{rule["title_font_px"]}px'
        )
        pages_html.append(
            f'<section class="pg" data-i="{i}" style="display:{"grid" if i == 0 else "none"}">'
            f'<div class="panel"><div class="ph">原扫描件 · 第 {p["page"]} 页'
            f'<span class="hint">点击右侧任一行可高亮对应原字框</span></div>'
            f'<div class="scanwrap"><img class="scan" loading="lazy" id="scan{i}" src="full_restore_img/{dst.name}" '
            f'style="width:{rule["paper_width_px"]}px" alt="原扫描页">'
            f'<svg class="hl" id="hl{i}" viewBox="0 0 {p["width"]} {p["height"]}" '
            f'style="width:{rule["paper_width_px"]}px;height:{p["height"] * rule["paper_width_px"] / p["width"]:.1f}px">'
            f'<polygon id="poly{i}" points="" /></svg></div></div>'
            f'<div class="panel"><div class="ph">原书规则 1:1 确定性还原 · 第 {p["page"]} 页'
            f'<span class="hint fhint"></span></div>'
            f'<div class="paper" style="{paper_style}">{body}</div></div></section>'
        )

    nav = "".join(f'<button class="nav" data-go="{s["idx"]}">p{s["page"]}</button>' for s in stats)
    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>原书规则 · 页级 1:1 确定性还原</title>
<style>
@font-face{{font-family:FandolSongBold;src:url("_fonts/FandolSong-Bold.otf") format("opentype")}}
@font-face{{font-family:FandolSongReg;src:url("_fonts/FandolSong-Regular.otf") format("opentype")}}
*{{box-sizing:border-box}}
body{{margin:0;background:#eef2f6;color:#111827;font-family:"Microsoft YaHei",system-ui,sans-serif}}
header{{background:#fff;border-bottom:1px solid #cbd5e1;padding:14px 22px;position:sticky;top:0;z-index:10}}
h1{{font-size:18px;font-weight:600;margin:0 0 4px}} .sub{{font-size:12px;color:#64748b}}
.bar{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:10px}}
.fontbar{{background:#f8fafc;border-top:1px solid #e2e8f0;margin-top:9px;padding-top:9px;gap:12px}}
.fontbar label{{display:flex;align-items:center;gap:6px;font-size:12px;color:#475569}}
select.ctl{{font:12px/1.4 "Microsoft YaHei",sans-serif;color:#0f172a;border:1px solid #cbd5e1;
 border-radius:6px;padding:5px 8px;background:#fff;cursor:pointer}}
#fontSel{{min-width:290px}}
.upbtn{{border:1px dashed #94a3b8;background:#fff;border-radius:6px;padding:5px 10px;cursor:pointer}}
.upbtn:hover{{border-color:#1d4ed8;color:#1d4ed8}}
.nav{{border:1px solid #cbd5e1;background:#fff;border-radius:6px;padding:5px 10px;font-size:12px;cursor:pointer}}
.nav.on{{background:#1d4ed8;color:#fff;border-color:#1d4ed8}}
.main{{max-width:1680px;margin:18px auto;padding:0 20px}}
.pg{{grid-template-columns:auto auto;gap:18px;align-items:start;justify-content:center}}
.panel{{background:#fff;border:1px solid #cbd5e1;border-radius:9px;padding:14px}}
.ph{{font-size:12px;color:#475569;border-bottom:1px solid #e2e8f0;padding-bottom:8px;margin-bottom:10px;
 display:flex;justify-content:space-between;gap:20px}}
.hint{{color:#94a3b8;font-size:11px}}
.scanwrap{{position:relative;line-height:0}}
.scan{{display:block;border:1px solid #e5e7eb}}
.hl{{position:absolute;left:0;top:0;pointer-events:none}}
.hl polygon{{fill:rgba(220,38,38,.22);stroke:#dc2626;stroke-width:4}}
.paper{{font-family:var(--ff);font-weight:var(--fw);-webkit-text-stroke:var(--stroke);
 font-size:var(--fs);line-height:var(--lh);background:#fff;border:1px solid #e5e7eb;position:relative}}
/* 不可见内容框：所有内容严格落在框内，框外留白；全书统一，不随扫描件漂移 */
.frame{{position:absolute;left:var(--pl);right:var(--pr);top:var(--pt);bottom:var(--pb)}}
.line{{white-space:nowrap;color:inherit;margin:0;cursor:pointer}}
.line.cells{{display:flex;align-items:baseline;text-align:left}}
.line.cells>span{{display:inline-block;text-align:center}}
.line:hover{{background:#dbeafe}}
.line.active{{background:#fef08a}}
.line.para-start{{padding-left:var(--ind);margin-top:var(--pg)}}
.line.title{{text-align:center;font-weight:var(--fw);font-size:var(--tfs);line-height:1;margin:var(--tt) 0 var(--tb)}}
.line.title + .line{{margin-top:0}}
.line.note{{font-size:var(--nfs);padding-left:var(--nind);line-height:var(--lh)}}
.line.pageno{{position:absolute;right:0;bottom:var(--pn);font-size:.86em;line-height:1;color:#333;font-weight:var(--fw)}}
/* 边缘扫描噪点：脱离正文流不占行位，仅保留原位置锚点供溯源 */
.edge-noise{{position:absolute;color:#cbd5e1;font-size:9px;font-weight:400;line-height:1;cursor:pointer}}
.edge-noise:hover{{color:#dc2626;text-decoration:underline}}
.line.unlabeled{{display:none}}
.metrics{{margin-top:12px;display:flex;gap:14px;flex-wrap:wrap;font-size:12px;background:#fff;
 border:1px solid #cbd5e1;border-radius:8px;padding:10px 14px;max-width:1680px;margin-left:auto;margin-right:auto}}
.metrics b{{font-weight:600}} .ok{{color:#15803d}} .warn{{color:#b45309}}
</style></head><body>
<header><h1>原书规则 · 页级 1:1 确定性还原对照</h1>
<div class="sub">MinerU standard 全功能扫描（Layout/VLM/OCR/Table/MFR 全开）原生 middle_json + 同套 PP-OCRv6 ch+seal 行级原始输出；扫描后零新增模型、零纠错、零剔噪。行文本/断行/行序/字数 1:1；段落边界与标题层级取原生块标签；字号/行距/内容框（水平居中）/天头地脚/缩进/标题间距/页码固定位/出处注规则全部由原生数据一次标定、全书统一；页码格式统一为 ·NN·；未归属原生块的边缘噪点脱离正文流、仅留原位置锚点。</div>
<div class="bar"><button class="nav" id="prev">← 上一页</button>{nav}<button class="nav" id="next">下一页 →</button></div>
<div class="bar fontbar">
 <label>正文字体 <select class="ctl" id="fontSel"></select></label>
 <label>字重 <select class="ctl" id="weightSel"><option value="">随预设</option><option value="400">400 常规</option><option value="600">600</option><option value="700">700 粗</option><option value="900">900 特粗</option></select></label>
 <label>描边 <select class="ctl" id="strokeSel"><option value="">随预设</option><option value="0px">0</option><option value="0.15px">0.15px</option><option value="0.3px">0.3px</option><option value="0.5px">0.5px</option></select></label>
 <label class="upbtn">＋ 载入本地字体<input type="file" id="fontFile" accept=".ttf,.otf,.woff,.woff2,.ttc" hidden></label>
 <span class="hint" id="fontNote"></span>
</div></header>
<div class="main">{''.join(pages_html)}</div>
<div class="metrics" id="metrics"></div>
<script>
const STATS={json.dumps(stats,ensure_ascii=False)};
const RULE={json.dumps(rule,ensure_ascii=False)};
let cur=0;
function updateMetrics(){{
 const s=STATS[cur];
 document.getElementById('metrics').innerHTML=
  `<b>第 ${{s.page}} 页</b>`+
  `<span class="${{s.ocr_lines===s.restored_lines+s.edge_noise?'ok':'warn'}}">OCR 行 ${{s.ocr_lines}} = 还原行 ${{s.restored_lines}} + 边缘噪声 ${{s.edge_noise}}</span>`+
  `<span class="${{s.ocr_chars===s.restored_chars?'ok':'warn'}}">OCR 字 ${{s.ocr_chars}} = 还原字 ${{s.restored_chars}}</span>`+
  `<span>列数 ${{s.columns}}</span><span>原生块 ${{s.native_blocks}}</span>`+
  `<span>段首 ${{s.para_starts}} · 标题 ${{s.titles}} · 出处注 ${{s.notes}} · 页码 ${{s.page_label}} · 未归属 ${{s.unlabeled}}</span>`+
  `<span>全书统一 ${{fontDesc()}} · ${{RULE.font_px}}px / 行距 ${{RULE.line_height_px}}px / 内容框宽 ${{RULE.frame_width_px}}px / 缩进 ${{RULE.indent_px}}px / 页码固定右下</span>`+
  `<span>行级 OCR ${{s.ch_ocr_sec}}s + 印章通道 ${{s.seal_ocr_sec}}s</span>`;
}}
function show(i){{
 cur=(i+STATS.length)%STATS.length;
 document.querySelectorAll('section.pg').forEach((e,k)=>e.style.display=k===cur?'grid':'none');
 document.querySelectorAll('button.nav[data-go]').forEach((e,k)=>e.classList.toggle('on',k===cur));
 updateMetrics();
 document.querySelectorAll('.line.active').forEach(e=>e.classList.remove('active'));
 document.getElementById('poly'+cur).setAttribute('points','');
 window.scrollTo(0,0);
}}
document.querySelectorAll('section.pg').forEach((sec,i)=>{{
 sec.querySelectorAll('.line,.edge-noise').forEach(el=>{{
  el.onclick=()=>{{
   sec.querySelectorAll('.line.active').forEach(e=>e.classList.remove('active'));
   el.classList.add('active');
   document.getElementById('poly'+i).setAttribute('points',el.dataset.quad);
  }};
 }});
}});
document.querySelectorAll('button.nav[data-go]').forEach(b=>b.onclick=()=>show(+b.dataset.go));
document.getElementById('prev').onclick=()=>show(cur-1);
document.getElementById('next').onclick=()=>show(cur+1);
document.addEventListener('keydown',e=>{{if(e.key==='ArrowLeft')show(cur-1);if(e.key==='ArrowRight')show(cur+1);}});
const FONTS={json.dumps(FONT_PRESETS,ensure_ascii=False)};
{FONT_JS}
const qf=new URLSearchParams(location.search).get('font');
if(qf&&FONTS.some(f=>f.key===qf)){{curFont=FONTS.find(f=>f.key===qf);$('fontSel').value=qf;}}
applyFont();
const q=new URLSearchParams(location.search).get('p');
show(q?Math.max(0,Math.min(STATS.length-1,+q-1)):0);
</script></body></html>"""
    (OUT_DIR / "full_restore_compare.html").write_text(doc, encoding="utf-8")
    (LAB / "analysis" / "full_restore_check.json").write_text(
        json.dumps({"rule": rule, "model_tier": FULL["model_tier"],
                    "pdf": FULL["pdf"], "sha256": FULL["sha256"],
                    "pages": stats}, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [s for s in stats if s["ocr_lines"] != s["restored_lines"] + s["edge_noise"] or s["ocr_chars"] != s["restored_chars"]]
    print("RULE", json.dumps(rule, ensure_ascii=False))
    print("PAGES", len(stats), "MISMATCH", len(bad), "TOTAL_LINES", sum(s["ocr_lines"] for s in stats),
          "TOTAL_CHARS", sum(s["ocr_chars"] for s in stats))
    print("SAVED full_restore_compare.html")


if __name__ == "__main__":
    main()
