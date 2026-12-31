"""生成逐页识别对照演示：原页图 + MinerU 块级 bbox 叠加 + 抽取文本明细 + 交互 HTML。"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402

from PIL import Image  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

setup_env()

LABELS = json.loads((LAB / "samples" / "labels.json").read_text(encoding="utf-8"))["labels"]
META = json.loads((LAB / "samples" / "overview" / "overview_meta.json").read_text(encoding="utf-8"))
REL = {"A_" + k: v["rel"] for k, v in META.items()}
BOOK_CN = {
    "A_hongqi": "红旗", "A_xuexi": "学习与批判", "A_zhaoxia": "朝霞",
    "A_shiwange": "十万个为什么", "A_zhusuan": "珠算", "A_mks": "马恩选集",
    "A_mulu": "马恩全集目录", "A_ziran": "自然辩证法", "A_wenyi": "文艺",
}
TAG_CN = {
    "toc": "目录", "blank": "空白", "table": "表格", "formula": "公式",
    "illustration": "插图", "cover": "封面", "title_page": "扉页",
    "quote_page": "语录页", "watermark_seal": "水印印章",
    "body_double": "双栏正文", "body_single": "单栏正文",
}

CASES = [
    ("toc_as_text", "A_hongqi", 23,
     "点线目录：有目录内容，无 index 块",
     "原页是带页码点线的目录，输出是 doc_title + 10 个 text 块，没有 index 块。文字被抽出来了，但目录结构没有被标成 index。"),
    ("table_as_image", "A_zhusuan", 53,
     "算盘图版：整页被 1 个 image 块覆盖",
     "原页是四幅算盘图版，输出是 1 个 image 块 + 页码，没有 table 块。页面本身是图版而非印刷表格，是否算漏检取决于是否要求解析图版内结构。"),
    ("image_false_positive", "A_hongqi", 2,
     "报头图案：image 检测正确，语义不同",
     "顶部报头含头像与花纹，被框成 1 个 image 块，检测本身正确；只是它属于刊头而非正文插图。拿 image 块直接推断「插图页」才会错配。"),
    ("mixed_hit_and_false", "A_wenyi", 1,
     "目录与藏书章：两项都识别正确",
     "目录是 1 个完整 index 块，右上藏书章是 1 个 image 块，与原页对应关系准确。可作为「页内同时有目录与图像资产」的正常参照。"),
    ("table_and_toc_lost", "A_wenyi", 152,
     "目录与表格式内容：只产出 2 个 text 块",
     "原页含条目与表格式排布，输出只有 2 个 text 块 + 页码，没有 index 或 table 块。可看右侧框覆盖范围判断哪些区域被合并/略过。"),
    ("illustration_hit", "A_zhaoxia", 63,
     "正面对照：页底小图框出 image",
     "与朝霞 p51 排版接近，这页产出了 image 块。说明同类小图的图像检测不稳定，不是一律识别不了。"),
]

COLORS = {
    "text": "#2563eb", "index": "#16a34a", "image": "#d97706",
    "equation": "#db2777", "doc_title": "#7c3aed", "paragraph_title": "#9333ea",
    "header": "#64748b", "footer": "#64748b", "page_number": "#94a3b8",
    "aside_text": "#0891b2", "ref_text": "#0891b2", "table": "#059669",
}


def flatten(x) -> str:
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        return flatten(x.get("content", ""))
    if isinstance(x, list):
        return " ".join(flatten(i) for i in x)
    return ""


out_dir = LAB / "notes" / "cases_img"
out_dir.mkdir(parents=True, exist_ok=True)
pdfs: dict[str, pdfium.PdfDocument] = {}
cases = []

for cid, rid, pno, title, note in CASES:
    if rid not in pdfs:
        pdfs[rid] = pdfium.PdfDocument(str(SOURCE_ROOT / REL[rid]))
    img = pdfs[rid][pno - 1].render(scale=1.35).to_pil().convert("RGB")
    img_path = out_dir / f"{cid}.png"
    img.save(img_path)
    w, h = img.size
    vb_w, vb_h = 1000, round(1000 * h / w)

    d = json.loads((LAB / "runs" / rid / "unpacked" / "middle_json.json").read_text(encoding="utf-8"))
    page = next((p for p in d["pages"] if p["page_idx"] == pno - 1), None)
    assert page is not None, (rid, pno)
    blocks = []
    for b in page["blocks"]:
        txt = flatten(b.get("content")).strip()
        blocks.append({
            "i": b.get("index", len(blocks)),
            "type": b.get("type", "?"),
            "bbox": b.get("bbox", [0, 0, 0, 0]),
            "text": txt,
            "color": COLORS.get(b.get("type", "?"), "#64748b"),
        })
    tc = dict(collections.Counter(b["type"] for b in blocks))
    total_chars = sum(len(b["text"]) for b in blocks)
    tags = LABELS[rid].get(str(pno), [])
    cases.append({
        "id": cid, "run": rid, "book": BOOK_CN.get(rid, rid), "page": pno,
        "title": title, "note": note, "tags": [TAG_CN.get(t, t) for t in tags],
        "img": f"cases_img/{cid}.png", "vb_w": vb_w, "vb_h": vb_h,
        "blocks": blocks, "type_counts": tc, "total_chars": total_chars,
    })
    print(f"{cid:24s} {BOOK_CN.get(rid)} p{pno} tags={tags} blocks={len(blocks)} chars={total_chars} types={tc}")

for pdf in pdfs.values():
    pdf.close()

(LAB / "notes" / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MinerU 4.4.6 逐页识别实况 · E:\F\_lab</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f5f6f8;color:#1c2430;font-family:"Microsoft YaHei","Segoe UI",sans-serif;font-size:14px;line-height:1.6}
.wrap{max-width:1400px;margin:0 auto;padding:24px 28px 60px}
h1{margin:0 0 6px;font-size:20px;font-weight:600}
.sub{color:#5c6978;font-size:13px;margin-bottom:18px}
.tabs{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:18px}
.tab{border:1px solid #d4dae2;background:#fff;color:#243040;border-radius:8px;padding:8px 13px;cursor:pointer;font-size:13px;transition:.12s}
.tab:hover{border-color:#2563eb}
.tab.on{background:#1d4ed8;color:#fff;border-color:#1d4ed8}
.head{background:#fff;border:1px solid #dde2e9;border-radius:12px;padding:16px 20px;margin-bottom:16px}
.head h2{margin:0 0 6px;font-size:17px;font-weight:600}
.head p{margin:0;color:#425266}
.meta{display:flex;flex-wrap:wrap;gap:10px;margin-top:10px;font-size:12px;color:#5c6978}
.pill{background:#eef2f7;border-radius:5px;padding:2px 8px}
.pill.bad{background:#fee2e2;color:#991b1b}
.pill.good{background:#dcfce7;color:#166534}
.stage{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.panel{background:#fff;border:1px solid #dde2e9;border-radius:12px;overflow:hidden}
.panel-h{padding:10px 14px;border-bottom:1px solid #e8ecf1;font-size:13px;font-weight:600;color:#334155;display:flex;justify-content:space-between;align-items:center}
.panel-b{padding:12px;background:#eef1f5;text-align:center}
img.page{display:block;width:100%;height:auto;box-shadow:0 1px 4px rgba(0,0,0,.12)}
.overlay{position:relative;display:block;width:100%;line-height:0}
.overlay svg{position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:auto}
.overlay rect{cursor:pointer;transition:stroke-width .12s, fill-opacity .12s}
.overlay rect:hover,.overlay rect.hi{stroke-width:7;fill-opacity:.32}
.legend{display:flex;flex-wrap:wrap;gap:12px;margin:14px 0;font-size:12px;color:#5c6978}
.legend span{display:flex;align-items:center;gap:5px}
.dot{width:10px;height:10px;border-radius:2px;display:inline-block}
.detail{margin-top:16px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
th,td{border-bottom:1px solid #e8ecf1;padding:7px 10px;text-align:left;vertical-align:top}
th{color:#5c6978;font-weight:600;background:#f8fafc;position:sticky;top:0}
tr.blk{cursor:pointer}
tr.blk:hover{background:#f1f5fb}
tr.blk.hi{background:#e0edff}
.code{font-family:Consolas,monospace;color:#5c6978}
.txt{color:#334155;max-width:720px;word-break:break-all}
.empty{color:#94a3b8;font-style:italic}
@media(max-width:900px){.stage{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="wrap">
  <h1>MinerU 4.4.6 逐页识别实况</h1>
  <div class="sub">左侧为原 PDF 扫描页，右侧叠加 MinerU 实际输出的块级 bbox 框（点击框或下方明细行可高亮对应区域，悬停看抽取文字）</div>
  <div style="background:#eff6ff;border:1px solid #bfdbfe;color:#1e40af;border-radius:8px;padding:10px 14px;margin-bottom:16px;font-size:13px">
    <strong>读图口径：</strong>右图只呈现 MinerU 实际输出的块级 bbox（text / index / image / 标题等）。块类型是布局检测结果，不等于页面语义标签：报头、印章被框成 image 是正确检测，不代表「这页有正文插图」。
  </div>
  <div class="tabs" id="tabs"></div>
  <div class="head" id="head"></div>
  <div class="stage">
    <div class="panel">
      <div class="panel-h"><span>原 PDF 扫描页</span><span id="orig_meta"></span></div>
      <div class="panel-b"><img class="page" id="orig" alt="原页"></div>
    </div>
    <div class="panel">
      <div class="panel-h"><span>MinerU 识别框（块级 bbox）</span><span id="box_meta"></span></div>
      <div class="panel-b"><div class="overlay" id="overlay"></div></div>
    </div>
  </div>
  <div class="legend" id="legend"></div>
  <div class="panel detail">
    <div class="panel-h"><span>逐块抽取结果</span><span id="detail_meta"></span></div>
    <div style="overflow:auto;max-height:420px">
      <table>
        <thead><tr><th style="width:52px">#</th><th style="width:130px">块类型</th><th style="width:170px">归一化坐标</th><th>抽取文本</th></tr></thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </div>
</div>
<script>
const CASES = __CASES__;
let cur = 0;
const $ = id => document.getElementById(id);
function esc(s){return s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function show(i){
  cur=i; const c=CASES[i];
  document.querySelectorAll('.tab').forEach((t,k)=>t.classList.toggle('on',k===i));
  $('head').innerHTML=`<h2>${esc(c.title)}</h2><p>${esc(c.note)}</p>
    <div class="meta"><span class="pill">${esc(c.book)} · 第 ${c.page} 页</span>
    <span class="pill">人工标签：${c.tags.map(esc).join(' / ')}</span>
    <span class="pill ${c.type_counts.table?'good':'bad'}">table 块：${c.type_counts.table||0}</span>
    <span class="pill ${c.type_counts.index?'good':'bad'}">index 块：${c.type_counts.index||0}</span>
    <span class="pill ${c.type_counts.image?'good':'bad'}">image 块：${c.type_counts.image||0}</span>
    <span class="pill">总块数：${c.blocks.length} · 抽取 ${c.total_chars} 字</span></div>`;
  $('orig').src=c.img;
  $('orig_meta').textContent=`${c.book} p${c.page}`;
  $('box_meta').textContent=`${c.blocks.length} 个块 / ${c.total_chars} 字`;
  $('overlay').innerHTML=`<img class="page" src="${c.img}" alt="叠加识别框的原页">
    <svg viewBox="0 0 ${c.vb_w} ${c.vb_h}" preserveAspectRatio="none">
    ${c.blocks.map((b,k)=>{const [x0,y0,x1,y1]=b.bbox;
      const x=x0*c.vb_w,y=y0*c.vb_h,w=(x1-x0)*c.vb_w,h=(y1-y0)*c.vb_h;
      return `<rect data-k="${k}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}"
        fill="${b.color}" fill-opacity=".16" stroke="${b.color}" stroke-width="2.5">
        <title>#${b.i} ${esc(b.type)}\n${esc(b.text.slice(0,160)||'(无文本)')}</title></rect>
        <text x="${(x+3).toFixed(1)}" y="${(y+13).toFixed(1)}" font-size="11" fill="#fff" stroke="${b.color}" stroke-width="4" paint-order="stroke">#${b.i} ${esc(b.type)}</text>`;
    }).join('')}</svg>`;
  $('legend').innerHTML=Object.entries({'text':'普通文本','index':'目录项','image':'图片块','doc_title/paragraph_title':'标题','header/footer/page_number':'页眉页脚页码','aside_text':'旁注','equation':'公式','table':'表格'}).map(([k,v])=>{
    const key=k.split('/')[0], col={'text':'#2563eb','index':'#16a34a','image':'#d97706','doc_title':'#7c3aed','header':'#64748b','aside_text':'#0891b2','equation':'#db2777','table':'#059669'}[key]||'#64748b';
    return `<span><i class="dot" style="background:${col}"></i>${esc(v)}</span>`;}).join('');
  $('detail_meta').textContent=`${c.blocks.length} 条`;
  $('tbody').innerHTML=c.blocks.map((b,k)=>`<tr class="blk" data-k="${k}">
    <td><i class="dot" style="background:${b.color}"></i> ${b.i}</td>
    <td style="color:${b.color};font-weight:600">${esc(b.type)}</td>
    <td class="code">[${b.bbox.map(v=>v.toFixed(2)).join(', ')}]</td>
    <td class="txt">${b.text?esc(b.text.slice(0,240))+(b.text.length>240?' …':''):'<span class="empty">(无文本)</span>'}</td></tr>`).join('');
  function hi(k,on){
    document.querySelectorAll(`[data-k="${k}"]`).forEach(el=>el.classList.toggle('hi',on));
  }
  $('overlay').addEventListener('mouseover',e=>{const r=e.target.closest('rect');if(r)hi(r.dataset.k,true)});
  $('overlay').addEventListener('mouseout',e=>{const r=e.target.closest('rect');if(r)hi(r.dataset.k,false)});
  $('tbody').addEventListener('mouseover',e=>{const r=e.target.closest('tr');if(r)hi(r.dataset.k,true)});
  $('tbody').addEventListener('mouseout',e=>{const r=e.target.closest('tr');if(r)hi(r.dataset.k,false)});
}
$('tabs').innerHTML=CASES.map((c,i)=>`<button class="tab" data-i="${i}">${i+1}. ${esc(c.title)}</button>`).join('');
$('tabs').addEventListener('click',e=>{const t=e.target.closest('.tab');if(t)show(+t.dataset.i)});
show(0);
</script>
</body>
</html>
""".replace("__CASES__", json.dumps(cases, ensure_ascii=False))

html_path = LAB / "notes" / "page_cases.html"
html_path.write_text(HTML, encoding="utf-8")
print("HTML", html_path, html_path.stat().st_size, "bytes")
