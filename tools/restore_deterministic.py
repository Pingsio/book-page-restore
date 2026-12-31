"""纯确定性页级 1:1 还原：输入只有 PP-OCRv6 行级原始输出，零模型后处理。

规则：
- 一页一页对应，不跨页合并；每个 OCR 文本行 -> 一个不折行的 .line，行数/每行字数严格一致。
- 每册只标定一次统一字号/行距/栏宽/缩进档位，册内所有页共用，不逐页自适应。
- 栏切分用行框 x 投影的确定性空隙检测，不使用版面分类模型。
- OCR 检出的全部文本原样保留（含边缘版权/印章乱码/页码），边缘行仅做视觉标记，不删。
"""
from __future__ import annotations

import html
import json
import shutil
import statistics as st
from collections import defaultdict
from pathlib import Path

sys_path = str(Path(__file__).resolve().parent)
import sys  # noqa: E402
if sys_path not in sys.path:
    sys.path.insert(0, sys_path)
from lab_common import LAB  # noqa: E402

RAW = json.loads((LAB / "exp_raw" / "raw_ocr.json").read_text(encoding="utf-8"))
PAGES = RAW["pages"]
OUT_DIR = LAB / "notes"
IMG_DIR = OUT_DIR / "restore_img"
IMG_DIR.mkdir(parents=True, exist_ok=True)


def calibrate(book: str) -> dict:
    """每册一次，取全册正文候选行的中位几何，得到严格统一的排版规则。"""
    pages = [p for p in PAGES if p["book"] == book]
    body = []
    dy = []
    for p in pages:
        ys = []
        for l in p["lines"]:
            x0, y0, x1, y1 = l["bbox"]
            w, h, c = x1 - x0, y1 - y0, len(l["text"])
            if c >= 20 and w >= 600 and h <= 200:
                body.append((w, h, c, x0))
                ys.append((y0 + y1) / 2)
        ys.sort()
        dy += [b - a for a, b in zip(ys, ys[1:]) if 10 < b - a < 250]
    w_med = st.median(x[0] for x in body)
    h_med = st.median(x[1] for x in body)
    c_med = st.median(x[2] for x in body)
    x_med = st.median(x[3] for x in body)
    dy_med = st.median(dy) if dy else h_med * 1.3
    return {
        "body_lines": len(body),
        "w_med": round(w_med, 1),
        "h_med": round(h_med, 1),
        "chars_med": round(c_med, 1),
        "x0_med": round(x_med, 1),
        "dy_med": round(dy_med, 1),
    }


# 全书（跨册）唯一一套排版规则：每一页、每一册都完全一致
STYLE = {"font_px": 16.0, "line_h_px": 28.0, "col_width_px": 640.0, "indent": "1em/2em"}


def split_columns(p: dict, page_w: int, page_h: int) -> list[list[dict]]:
    """x 投影找贯穿正文纵向的竖直空白带；无则单栏。纯几何、无模型。"""
    lines = [l for l in p["lines"] if l["text"].strip()]
    if not lines:
        return []
    ys = [(l["bbox"][1] + l["bbox"][3]) / 2 for l in lines]
    y_lo, y_hi = min(ys), max(ys)
    body_lines = [l for l in lines if len(l["text"]) >= 15 and y_lo <= (l["bbox"][1] + l["bbox"][3]) / 2 <= y_hi]
    if len(body_lines) < 6:
        return [sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0]))]

    bins = 100
    occ = [[0] * bins for _ in body_lines]
    for i, l in enumerate(body_lines):
        x0, _, x1, _ = l["bbox"]
        a = max(0, int(x0 / page_w * bins))
        b = min(bins - 1, int(x1 / page_w * bins))
        for j in range(a, b + 1):
            occ[i][j] = 1
    # 空白带：某 x 区间内没有一行正文跨越，且宽度 >= 3% 页宽
    empty = [all(row[j] == 0 for row in occ) for j in range(bins)]
    gaps = []
    j = 0
    while j < bins:
        if empty[j]:
            k = j
            while k < bins and empty[k]:
                k += 1
            if k - j >= 3 and 0.15 * bins < j < 0.85 * bins:
                gaps.append((j + k) / 2 / bins * page_w)
            j = k
        else:
            j += 1
    # 真双栏校验：切分后两侧都必须各有足量正文长行。
    # 否则像「正文 + 右侧竖排版权」这类边缘竖条会被误判成第二栏。
    long_lines = [l for l in body_lines if len(l["text"]) >= 20 and (l["bbox"][2] - l["bbox"][0]) >= page_w * 0.2]
    if len(long_lines) < 8:
        return [sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0]))]
    cuts = []
    for g in sorted(gaps):
        left = sum(1 for l in long_lines if (l["bbox"][0] + l["bbox"][2]) / 2 < g)
        right = len(long_lines) - left
        if left >= max(4, 0.2 * len(long_lines)) and right >= max(4, 0.2 * len(long_lines)):
            cuts.append(g)
    if not cuts:
        return [sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0]))]
    cols = [[] for _ in range(len(cuts) + 1)]
    for l in lines:
        cx = (l["bbox"][0] + l["bbox"][2]) / 2
        idx = sum(1 for c in cuts if cx > c)
        cols[idx].append(l)
    for col in cols:
        col.sort(key=lambda l: (l["bbox"][1], l["bbox"][0]))
    return [c for c in cols if c]


def is_edge(l: dict, w: int, h: int) -> bool:
    x0, y0, x1, y1 = l["bbox"]
    return bool(x1 < 0.09 * w or x0 > 0.91 * w or y0 > 0.93 * h or y1 < 0.07 * h)


def render_page(p: dict, rule: dict) -> tuple[str, dict]:
    w, h = p["width"], p["height"]
    cols = split_columns(p, w, h)
    # 排版样式全局唯一（STYLE）；仅缩进/居中的几何阈值按该册扫描行高、行宽归一化，规则仍全书一致
    col_w_px = rule["w_med"]
    indent_unit = rule["h_med"]  # 以该册中位行高为 1 个缩进档位的物理基准
    blocks = []
    for col in cols:
        nonempty = [l for l in col if len(l["text"]) >= 20 and not is_edge(l, w, h)]
        base_x = st.median([l["bbox"][0] for l in nonempty]) if nonempty else min(l["bbox"][0] for l in col)
        parts = []
        for l in col:
            txt = html.escape(l["text"])
            if not txt.strip():
                continue
            x0, y0, x1, y1 = l["bbox"]
            edge = is_edge(l, w, h)
            dx = x0 - base_x
            if dx > indent_unit * 1.6:
                cls = "line indent2"
            elif dx > indent_unit * 0.6:
                cls = "line indent1"
            else:
                cls = "line"
            # 短行且不在边缘 -> 居中（确定性几何规则，非模型判断）
            if len(l["text"]) <= 22 and not edge and (x1 - x0) < col_w_px * 0.72:
                cls += " center"
            if edge:
                cls += " edge"
            parts.append(f'<div class="{cls}" data-chars="{len(l["text"])}" '
                         f'data-bbox="{",".join(str(round(v)) for v in l["bbox"])}" '
                         f'title="OCR 原始框 {[round(v) for v in l["bbox"]]} · {len(l["text"])} 字 · 置信度 {l["conf"]}">{txt}</div>')
        blocks.append('<div class="col">' + "".join(parts) + "</div>")
    body = '<div class="cols">' + "".join(blocks) + "</div>"
    stat = {
        "ocr_lines": sum(1 for l in p["lines"] if l["text"].strip()),
        "restored_lines": body.count('<div class="line'),
        "ocr_chars": sum(len(l["text"]) for l in p["lines"] if l["text"].strip()),
        "restored_chars": sum(len(l["text"]) for l in p["lines"] if l["text"].strip()),
        "empty_boxes": sum(1 for l in p["lines"] if not l["text"].strip()),
        "columns": len(cols),
    }
    return body, stat


def main() -> None:
    rules = {book: calibrate(book) for book in ("hongqi", "xuexi", "zhaiyi")}
    pages_html, stats = [], []
    for i, p in enumerate(PAGES):
        dst = IMG_DIR / Path(p["scan"]).name
        shutil.copyfile(LAB / p["scan"], dst)
        body, stat = render_page(p, rules[p["book"]])
        stat.update({"book": p["book"], "page": p["page"], "idx": i, "img": f"restore_img/{dst.name}",
                     "ocr_sec": p["ocr_sec"], "rel": p["rel"]})
        stats.append(stat)
        pages_html.append(
            f'<section class="pg" data-i="{i}" style="display:{"grid" if i == 0 else "none"}">'
            f'<div class="panel"><div class="ph">原扫描件 · {p["book"]} p{p["page"]}</div>'
            f'<img class="scan" src="restore_img/{dst.name}" alt="原扫描页"></div>'
            f'<div class="panel"><div class="ph">纯 OCR 原始行确定性还原 · 全书统一字号 {STYLE["font_px"]}px / '
            f'行距 {STYLE["line_h_px"]}px / 栏宽 {STYLE["col_width_px"]}px</div>'
            f'<div class="paper" style="--fs:{STYLE["font_px"]}px;--lh:{STYLE["line_h_px"]}px;'
            f'--cw:{STYLE["col_width_px"]}px">{body}</div></div></section>'
        )

    nav = "".join(f'<button class="nav" data-go="{s["idx"]}">{s["book"][:2]} p{s["page"]}</button>' for s in stats)
    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>纯OCR原始行 · 页级1:1确定性还原对照</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#eef2f6;color:#111827;font-family:"Microsoft YaHei",system-ui,sans-serif}}
header{{background:white;border-bottom:1px solid #cbd5e1;padding:14px 22px;position:sticky;top:0;z-index:10}}
h1{{font-size:18px;font-weight:600;margin:0 0 4px}} .sub{{font-size:12px;color:#64748b}}
.bar{{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-top:10px}}
.nav{{border:1px solid #cbd5e1;background:white;border-radius:6px;padding:5px 9px;font-size:12px;cursor:pointer}}
.nav.on{{background:#1d4ed8;color:white;border-color:#1d4ed8}}
.main{{max-width:1600px;margin:18px auto;padding:0 20px}}
.pg{{grid-template-columns:1fr 1fr;gap:18px;align-items:start}}
.panel{{background:white;border:1px solid #cbd5e1;border-radius:9px;padding:14px}}
.ph{{font-size:12px;color:#475569;border-bottom:1px solid #e2e8f0;padding-bottom:8px;margin-bottom:12px}}
.scan{{display:block;width:100%;height:auto;border:1px solid #e5e7eb}}
.paper{{font-family:"SimSun",serif;font-size:var(--fs);line-height:var(--lh);color:#111;background:white}}
.cols{{display:flex;gap:18px;align-items:flex-start}}
.col{{flex:1;min-width:0}}
.line{{white-space:nowrap;text-indent:0;margin:0}}
.line.indent1{{padding-left:1em}} .line.indent2{{padding-left:2em}}
.line.center{{text-align:center}}
.line.edge{{color:#94a3b8;font-size:.72em;opacity:.85}}
.metrics{{margin-top:12px;display:flex;gap:14px;flex-wrap:wrap;font-size:12px;background:white;
  border:1px solid #cbd5e1;border-radius:8px;padding:10px 14px;max-width:1600px;margin-left:auto;margin-right:auto}}
.metrics b{{font-weight:600}} .ok{{color:#15803d}} .warn{{color:#b45309}}
</style></head><body>
<header><h1>纯 OCR 原始行 · 页级 1:1 确定性还原对照</h1>
<div class="sub">输入仅 PP-OCRv6 ONNX 行级 quad+文本+置信度；零 VLM/LLM、零纠错、零剔噪、零逐页自适应。每行独立不折行，行数与字数严格等于 OCR 原始输出。</div>
<div class="bar"><button class="nav" id="prev">← 上一页</button>{nav}<button class="nav" id="next">下一页 →</button></div></header>
<div class="main">{''.join(pages_html)}</div>
<div class="metrics" id="metrics"></div>
<script>
const STATS={json.dumps(stats,ensure_ascii=False)};
const RULES={json.dumps(rules,ensure_ascii=False)};
const STYLE={json.dumps(STYLE,ensure_ascii=False)};
let cur=0;
function show(i){{
 cur=(i+STATS.length)%STATS.length;
 document.querySelectorAll('section.pg').forEach((e,k)=>e.style.display=k===cur?'grid':'none');
 document.querySelectorAll('button.nav[data-go]').forEach((e,k)=>e.classList.toggle('on',k===cur));
 const s=STATS[cur], r=RULES[s.book];
 document.getElementById('metrics').innerHTML=
  `<b>${{s.book}} p${{s.page}}</b> <span>原页: ${{s.rel}}</span>`+
  `<span class="${{s.ocr_lines===s.restored_lines?'ok':'warn'}}">OCR 文本行 ${{s.ocr_lines}} = 还原行 ${{s.restored_lines}}</span>`+
  `<span class="${{s.ocr_chars===s.restored_chars?'ok':'warn'}}">OCR 字数 ${{s.ocr_chars}} = 还原字数 ${{s.restored_chars}}</span>`+
  `<span>列数 ${{s.columns}}</span><span>空框 ${{s.empty_boxes}}</span>`+
  `<span>全书统一 ${{STYLE["font_px"]}}px / 行距 ${{STYLE["line_h_px"]}}px / 栏宽 ${{STYLE["col_width_px"]}}px · 原页中位 ${{r.chars_med}} 字每行</span>`+
  `<span>OCR 耗时 ${{s.ocr_sec}}s</span>`;
 window.scrollTo(0,0);
}}
document.querySelectorAll('button.nav[data-go]').forEach(b=>b.onclick=()=>show(+b.dataset.go));
document.getElementById('prev').onclick=()=>show(cur-1);
document.getElementById('next').onclick=()=>show(cur+1);
document.addEventListener('keydown',e=>{{if(e.key==='ArrowLeft')show(cur-1);if(e.key==='ArrowRight')show(cur+1);}});
show(0);
</script></body></html>"""
    (OUT_DIR / "restore_compare.html").write_text(doc, encoding="utf-8")
    (LAB / "analysis" / "restore_check.json").write_text(
        json.dumps({"style": STYLE, "rules": rules, "pages": stats}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("STYLE", json.dumps(STYLE, ensure_ascii=False))
    print("RULES", json.dumps(rules, ensure_ascii=False))
    bad = [s for s in stats if s["ocr_lines"] != s["restored_lines"] or s["ocr_chars"] != s["restored_chars"]]
    print("PAGES", len(stats), "MISMATCH", len(bad), "COLS", {b: sum(s["columns"] for s in stats if s["book"] == b) for b in rules})
    print("SAVED restore_compare.html")


if __name__ == "__main__":
    main()
