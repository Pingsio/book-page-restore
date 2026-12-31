"""按「恢复原书结构 + 规范版式」生成对照样张；坐标只用于剔噪，不参与排版。"""
from __future__ import annotations

import csv
import html
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

setup_env()
RID = "N_hongqi76_01"
REL = "红旗/1976/1976-01.pdf"
unpacked = LAB / "runs" / RID / "unpacked"
noise = json.loads((LAB / "analysis" / "noise_report.json").read_text(encoding="utf-8"))[RID]
md = (unpacked / "markdown.md").read_text(encoding="utf-8")
mj = json.loads((unpacked / "middle_json.json").read_text(encoding="utf-8"))

# 1. 由坐标噪声报告反查被判为噪声的图片素材（坐标只做这一步）
noise_keys = {(n["type"], tuple(n["bbox"])) for items in noise["noise_by_page"].values() for n in items}
noise_imgs: set[str] = set()
keep_imgs: set[str] = set()
for pg in mj["pages"]:
    for b in pg.get("blocks", []):
        c = b.get("content")
        paths = []
        if isinstance(c, list):
            for x in c:
                if isinstance(x, dict):
                    if x.get("image_path"):
                        paths.append(x["image_path"])
                    sub = x.get("content")
                    if isinstance(sub, list):
                        for y in sub:
                            if isinstance(y, dict) and y.get("image_path"):
                                paths.append(y["image_path"])
        key = (b.get("type"), tuple(b["bbox"]))
        for p in paths:
            (noise_imgs if key in noise_keys else keep_imgs).add(p)

# 2. 切出一章（原书结构）
CHAPTER = "# 无产阶级专政与文化大革命"
start = md.index(CHAPTER)
nxt = md.find("\n# ", start + len(CHAPTER))
raw = md[start:nxt if nxt != -1 else len(md)]

# 3. 清洗：去页脚页码标记、去噪声图片
raw = re.sub(r"<small>.*?</small>", "", raw, flags=re.S)
lines = []
for ln in raw.splitlines():
    m = re.search(r"!\[\]\((images/[^)]+)\)", ln)
    if m:
        if m.group(1) in noise_imgs:
            continue
        lines.append(ln)
    elif ln.strip():
        lines.append(ln.strip())

# 4. 转流式 HTML
out_dir = LAB / "notes" / "clean_img"
out_dir.mkdir(parents=True, exist_ok=True)
for old in out_dir.glob("*"):
    old.unlink()

def render(lines: list[str], page_breaks: bool = False) -> str:
    parts, cur_page = [], 1
    for ln in lines:
        m = re.search(r"!\[\]\((images/[^)]+)\)", ln)
        if m:
            src = unpacked / m.group(1)
            if src.exists():
                dst = out_dir / src.name
                shutil.copy(src, dst)
                parts.append(f'<figure><img src="clean_img/{src.name}" alt="图版"></figure>')
            continue
        if ln.startswith("# "):
            if page_breaks and parts:
                parts.append(f'<div class="pbreak">原扫描页边界 {cur_page}</div>')
            parts.append(f"<h1>{html.escape(ln[2:].strip())}</h1>")
        elif ln.startswith("## "):
            parts.append(f"<h2>{html.escape(ln[3:].strip())}</h2>")
        elif len(ln) <= 12 and not ln.endswith(("。", "！", "？")):
            parts.append(f'<p class="byline">{html.escape(ln)}</p>')
        else:
            parts.append(f'<p class="body">{html.escape(ln)}</p>')
    return "\n".join(parts)

flow_html = render(lines, False)
paged_html = render(lines, True)

# 5. 渲染原扫描页（正文起始页附近，按正文页码 32 -> PDF 页约 34）
manifest = list(csv.DictReader(open(r"E:\F\资料库_文本化\index\library_manifest.csv", encoding="utf-8-sig")))
rel = next(r["rel"] for r in manifest if r["rel"].replace("\\", "/").endswith(REL))
pdf = pdfium.PdfDocument(str(SOURCE_ROOT / rel))
scan_pages = []
for pno in (34, 35):
    im = pdf[pno - 1].render(scale=1.0).to_pil().convert("RGB")
    name = f"scan_p{pno}.jpg"
    im.save(out_dir / name, quality=85, optimize=True)
    scan_pages.append(f'<img class="scan" src="clean_img/{name}" alt="原扫描页 {pno}">')
pdf.close()

body_chars = sum(len(ln) for ln in lines if not ln.startswith("#") and not ln.startswith("!"))
doc = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>数字化重制版：结构恢复与规范版式对照</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#f1f5f9;color:#111827;font-family:"Microsoft YaHei",system-ui,sans-serif}}
header{{background:white;border-bottom:1px solid #cbd5e1;padding:18px 28px}}
h1.top{{font-size:20px;font-weight:500;margin:0 0 6px}} .sub{{font-size:13px;color:#64748b}}
.tabs{{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}}
.tab{{border:1px solid #cbd5e1;background:white;border-radius:8px;padding:7px 14px;font-size:13px;cursor:pointer}}
.tab.on{{background:#1d4ed8;color:white;border-color:#1d4ed8}}
.wrap{{padding:24px 28px;max-width:1500px;margin:auto}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start}}
.panel{{background:white;border:1px solid #cbd5e1;border-radius:10px;padding:20px 24px}}
.panel h3{{font-size:13px;font-weight:500;color:#475569;margin:0 0 14px;padding-bottom:8px;border-bottom:1px solid #e2e8f0}}
.paper{{font-family:"SimSun","Songti SC",serif;color:#1a1a1a;background:white;padding:36px 48px;line-height:2.0;font-size:17px;text-align:justify}}
.paper h1{{font-family:"SimHei","Microsoft YaHei",sans-serif;font-size:24px;font-weight:500;text-align:center;letter-spacing:2px;margin:0 0 12px}}
.paper h2{{font-family:"SimHei","Microsoft YaHei",sans-serif;font-size:19px;font-weight:500;margin:26px 0 12px}}
.paper p.body{{text-indent:2em;margin:0 0 14px}}
.paper p.byline{{text-align:center;color:#475569;margin:0 0 24px;font-size:15px}}
.paper figure{{margin:18px auto;text-align:center}} .paper figure img{{max-width:70%;height:auto}}
.pbreak{{font-family:"Microsoft YaHei",sans-serif;font-size:11px;color:#94a3b8;text-align:center;border-top:1px dashed #cbd5e1;margin:26px 0 18px;padding-top:6px}}
.scan{{display:block;width:100%;height:auto;border:1px solid #e2e8f0;margin-bottom:16px}}
.note{{font-size:12px;color:#64748b;margin-top:12px;line-height:1.7}}
</style></head><body>
<header><h1 class="top">数字化重制版对照样张 · 红旗 1976.01</h1>
<div class="sub">只恢复原书逻辑结构并统一版式；坐标仅用于剔除印章/版权条/小墨点，绝不用于排版。章节正文 {body_chars} 字，噪声图片剔除 {len(noise_imgs)} 个。</div>
<div class="tabs"><button class="tab on" data-i="0">原扫描页 vs 规范重制</button><button class="tab" data-i="1">按章流式 vs 保留页边界</button></div></header>
<div class="wrap">
<div id="v0" class="cols"><div class="panel"><h3>原扫描件（PDF 第 34–35 页）</h3>{''.join(scan_pages)}</div>
<div class="panel"><h3>规范化重制（真文本可选中 · 统一字号/缩进/居中）</h3><div class="paper">{flow_html}</div></div></div>
<div id="v1" class="cols" style="display:none"><div class="panel"><h3>按章流式：跨页断段合并，不插硬分页</h3><div class="paper">{flow_html}</div></div>
<div class="panel"><h3>保留页边界：每页单独排，页尾仍断句</h3><div class="paper">{paged_html}</div></div></div>
<div class="note">读法：左侧扫描页的字号、歪斜、页边距、印章与版权条都是拍摄缺陷；右侧按原书章节与段落结构重排，标题居中、段首缩进 2em、字号行距全书统一。切换到第二个标签可直接比较「流式」与「保留页边界」的阅读差异。</div>
</div>
<script>
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{{
 document.querySelectorAll('.tab').forEach((x,i)=>x.classList.toggle('on',i===+b.dataset.i));
 document.getElementById('v0').style.display=b.dataset.i==='0'?'grid':'none';
 document.getElementById('v1').style.display=b.dataset.i==='1'?'grid':'none';
}});
</script></body></html>"""
(LAB / "notes" / "clean_compare.html").write_text(doc, encoding="utf-8")
print("chapter_chars", body_chars, "noise_imgs", len(noise_imgs), "keep_imgs", len(keep_imgs))
print("SAVED clean_compare.html")
