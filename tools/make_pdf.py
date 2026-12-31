"""把页级 1:1 确定性还原结果输出为固定物理尺寸 PDF（字体以 pt 固化，不随视口缩放重排）。

路线：复用 restore_from_full 的同一套 RULE 与 render_page() 生成打印版 HTML，
全部尺寸从 CSS px 等比换算为 mm（物理尺寸 130mm × 191mm，32 开比例），
再由 Edge 打印引擎输出 PDF —— 字形与文字层由打印引擎生成，可检索可复制。
支持两种正文书宋：simsun（系统 SimSun 合成粗体）、fandol（开源 FandolSong Bold 真粗书宋）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from restore_from_full import (  # noqa: E402
    LAB, PAGES, calibrate, render_page,
)

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
PAGE_W_MM = 130.0
PRINT_HTML = LAB / "notes" / "_print_pdf.html"

FONTS = {
    "simsun": {
        "face": 'SimSun, "宋体", serif',
        "weight": 700,
        "out": LAB / "notes" / "full_restore_v10.pdf",
        "extra_css": "",
    },
    "fandol": {
        "face": 'FandolSongBold, serif',
        "weight": 400,
        "out": LAB / "notes" / "full_restore_v10_fandol.pdf",
        "extra_css": '@font-face{{font-family:FandolSongBold;src:url("_fonts/FandolSong-Bold.otf") format("opentype")}}',
    },
}


def build(key: str) -> None:
    spec = FONTS[key]
    rule = calibrate()
    mm_per_px = PAGE_W_MM / rule["paper_width_px"]
    page_h_mm = PAGE_W_MM * PAGES[0]["height"] / PAGES[0]["width"]

    def mm(v_px: float) -> str:
        return f"{v_px * mm_per_px:.4f}mm"

    body_style = (
        f'--fs:{mm(rule["font_px"])};--lh:{mm(rule["line_height_px"])};'
        f'--pl:{mm(rule["frame_left_px"])};--pr:{mm(rule["frame_right_px"])};'
        f'--pt:{mm(rule["frame_top_px"])};--pb:{mm(rule["frame_bottom_px"])};'
        f'--ind:{mm(rule["indent_px"])};--pg:{mm(rule["para_gap_px"])};'
        f'--tt:{mm(rule["title_gap_top_px"])};--tb:{mm(rule["title_gap_bottom_px"])};'
        f'--pn:{mm(rule["pageno_bottom_px"])};--nfs:{mm(rule["note_font_px"])};'
        f'--nind:{rule["note_indent_em"]}em;--tfs:{mm(rule["title_font_px"])}'
    )
    papers = []
    for p in PAGES:
        body, _ = render_page(p, rule)
        papers.append(f'<div class="paper" style="{body_style}">{body}</div>')

    doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>原书规则 1:1 确定性还原（实验阶段）</title>
<style>
{spec["extra_css"]}
@page{{size:{PAGE_W_MM:.3f}mm {page_h_mm:.3f}mm;margin:0}}
*{{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
html,body{{margin:0;padding:0;background:#fff}}
.paper{{font-family:{spec["face"]};font-weight:{spec["weight"]};font-size:var(--fs);
 line-height:var(--lh);background:#fff;position:relative;
 width:{PAGE_W_MM:.3f}mm;height:{page_h_mm:.3f}mm;page-break-after:always;break-after:page;overflow:hidden;color:#000}}
.paper:last-child{{page-break-after:auto;break-after:auto}}
.frame{{position:absolute;left:var(--pl);right:var(--pr);top:var(--pt);bottom:var(--pb)}}
.line{{white-space:nowrap;color:#000;margin:0}}
.line.cells{{display:flex;align-items:baseline;text-align:left}}
.line.cells>span{{display:inline-block;text-align:center}}
.line.para-start{{padding-left:var(--ind);margin-top:var(--pg)}}
.line.title{{text-align:center;font-weight:{spec["weight"]};font-size:var(--tfs);line-height:1;margin:var(--tt) 0 var(--tb)}}
.line.title+.line{{margin-top:0}}
.line.note{{font-size:var(--nfs);padding-left:var(--nind);line-height:var(--lh)}}
.line.pageno{{position:absolute;right:0;bottom:var(--pn);font-size:.86em;line-height:1;
 color:#000;font-weight:{spec["weight"]}}}
.line.unlabeled,.edge-noise{{display:none}}
</style></head><body>{"".join(papers)}</body></html>"""
    PRINT_HTML.write_text(doc, encoding="utf-8")
    out = spec["out"]
    if out.exists():
        out.unlink()
    cmd = [
        str(EDGE), "--headless", "--disable-gpu", "--no-sandbox",
        "--no-pdf-header-footer", "--disable-http-cache",
        "--virtual-time-budget=6000",
        f'--print-to-pdf={out}',
        PRINT_HTML.as_uri(),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180)
    if not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError(f"PDF 生成失败: {r.returncode} {r.stderr[-500:]}")
    print(key, out, f"{PAGE_W_MM:.2f}x{page_h_mm:.2f}mm",
          f"font={rule['font_px']*mm_per_px*72/25.4:.3f}pt",
          f"size={out.stat().st_size}")


if __name__ == "__main__":
    for k in (sys.argv[1:] or list(FONTS)):
        build(k)
    PRINT_HTML.unlink(missing_ok=True)
