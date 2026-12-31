"""基于 MinerU middle_json + 原页图，生成「数字化重制版」原型（真文本 + 裁切图版）。"""
from __future__ import annotations

import csv
import json
import math
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402
from analyze_schema import block_text, bbox_of  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402
from PIL import Image  # noqa: E402

setup_env()
noise = json.loads((LAB / "analysis" / "noise_report.json").read_text(encoding="utf-8"))
meta = json.loads((LAB / "samples" / "overview" / "overview_meta.json").read_text(encoding="utf-8"))
manifest = list(csv.DictReader(open(r"E:\F\资料库_文本化\index\library_manifest.csv", encoding="utf-8-sig")))

RELS = {
    "N_hongqi76_01": "红旗/1976/1976-01.pdf",
    "N_zhaiyi": "摘译/摘译 外国自然科学哲学 专辑一 遗传工程专辑 1975.pdf",
    "N_xuexi74_03": "学习与批判/学习与批判1974.03.pdf",
}
CASES = [
    ("hongqi_p47", "N_hongqi76_01", 47, "红旗 1976.01 p47", "纯正文 + 标题 + 小圆圈墨点/印章/竖排版权"),
    ("zhaiyi_p73", "N_zhaiyi", 73, "摘译 遗传工程专辑 p73", "正文 + 3 个 DNA 图版（image 裁切素材）"),
    ("xuexi_p35", "N_xuexi74_03", 35, "学习与批判 1974.03 p35", "正文 + 标题 + 公式块（content 为空，需裁原图）"),
]

out_dir = LAB / "notes" / "remake_img"
out_dir.mkdir(parents=True, exist_ok=True)
for old in out_dir.glob("*"):
    old.unlink()

SCALE = 0.5  # 1266pt -> 633px


def img_path_in_content(b: dict) -> str | None:
    c = b.get("content")
    if not isinstance(c, list):
        return None
    for x in c:
        if isinstance(x, dict):
            p = x.get("image_path")
            if p:
                return p
            sub = x.get("content")
            if isinstance(sub, list):
                for y in sub:
                    if isinstance(y, dict) and y.get("image_path"):
                        return y["image_path"]
    return None


def estimate_font(txt: str, w: float, h: float, typ: str) -> float:
    if typ in ("doc_title", "paragraph_title"):
        return max(13, min(24, h * 0.68))
    if not txt.strip():
        return 12
    fs = 12.0
    for _ in range(4):
        cpl = max(4, w / (fs * 1.02))
        lines = max(1, math.ceil(len(txt) / cpl))
        fs = max(9.5, min(20.0, h / (lines * 1.48)))
    return round(fs, 1)


def build(cid, rid, pno, title, note):
    mj = LAB / "runs" / rid / "unpacked" / "middle_json.json"
    d = json.loads(mj.read_text(encoding="utf-8"))
    unpacked = mj.parent
    lay = next(x for x in d["extensions"]["docvortex_layout"]["pages"] if x["page_idx"] == pno - 1)
    W, H = lay["width_pt"] * SCALE, lay["height_pt"] * SCALE
    pg = next(x for x in d["pages"] if x["page_idx"] == pno - 1)
    noise_keys = {(n["type"], tuple(n["bbox"])) for n in noise[rid]["noise_by_page"].get(str(pno - 1), [])}

    pdf = pdfium.PdfDocument(str(SOURCE_ROOT / RELS[rid]))
    page_img = pdf[pno - 1].render(scale=1.35).to_pil().convert("RGB")
    pw, ph = page_img.size
    pdf.close()
    orig_name = f"{cid}_orig.png"
    page_img.save(out_dir / orig_name)

    elems, stats = [], {"text": 0, "crop": 0, "asset": 0, "noise": 0}
    for b in pg.get("blocks", []):
        bb = bbox_of(b)
        if not bb:
            continue
        key = (b.get("type"), tuple(bb))
        if key in noise_keys:
            stats["noise"] += 1
            continue
        x, y, w, h = bb[0] * W, bb[1] * H, (bb[2] - bb[0]) * W, (bb[3] - bb[1]) * H
        t = b.get("type")
        txt = block_text(b)
        asset = img_path_in_content(b)
        if asset:
            src = unpacked / asset
            if src.exists():
                dst = out_dir / f"{cid}_{Path(asset).name}"
                shutil.copy(src, dst)
                elems.append(f'<img src="remake_img/{dst.name}" style="left:{x:.1f}px;top:{y:.1f}px;width:{w:.1f}px;height:{h:.1f}px">')
                stats["asset"] += 1
                continue
        if t in ("image", "table", "equation", "equation_inline", "chart", "code") or (not txt.strip()):
            # 空内容公式/图版：直接从原页图按 bbox 裁切贴回
            crop = page_img.crop((int(bb[0] * pw), int(bb[1] * ph), int(bb[2] * pw), int(bb[3] * ph)))
            cname = f"{cid}_crop_{stats['crop']}.png"
            crop.save(out_dir / cname)
            elems.append(f'<img src="remake_img/{cname}" style="left:{x:.1f}px;top:{y:.1f}px;width:{w:.1f}px;height:{h:.1f}px">')
            stats["crop"] += 1
            continue
        fs = estimate_font(txt, w, h, t)
        weight = 500 if t in ("doc_title", "paragraph_title") else 400
        family = 'SimHei,Microsoft YaHei,sans-serif' if weight == 500 else 'SimSun,Songti SC,serif'
        align = "center" if t in ("doc_title", "paragraph_title") else "justify"
        elems.append(
            f'<div class="blk" style="left:{x:.1f}px;top:{y:.1f}px;width:{w:.1f}px;height:{h:.1f}px;'
            f'font-size:{fs}px;font-weight:{weight};font-family:{family};text-align:{align};line-height:1.48">{txt}</div>'
        )
        stats["text"] += 1
    return {"id": cid, "title": title, "note": note, "w": round(W, 1), "h": round(H, 1),
            "orig": f"remake_img/{orig_name}", "elems": "\n".join(elems), "stats": stats}


cases = [build(*c) for c in CASES]
tabs = "".join(f'<button class="tab" data-i="{i}">{c["title"]}</button>' for i, c in enumerate(cases))
html = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>数字化重制版原型</title>
<style>
body{{font-family:"Microsoft YaHei",system-ui,sans-serif;background:#f8fafc;margin:0;padding:24px;color:#111827}}
h1{{font-size:21px;margin:0 0 6px}} .sub{{color:#6b7280;font-size:13px;margin-bottom:16px}}
.tabs{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}}
.tab{{border:1px solid #cbd5e1;background:white;border-radius:8px;padding:8px 14px;cursor:pointer;font-size:13px}}
.tab.on{{background:#1d4ed8;color:white;border-color:#1d4ed8}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:20px;align-items:start}}
.col h3{{font-size:14px;margin:0 0 8px;font-weight:500}}
.canvas{{position:relative;background:white;border:1px solid #cbd5e1;overflow:hidden;margin:auto}}
.canvas img{{position:absolute;object-fit:fill}}
.blk{{position:absolute;color:#111;text-align:justify;word-break:break-all;overflow:visible}}
canvas, .orig{{max-width:100%}}
.orig{{display:block;width:100%;height:auto;border:1px solid #cbd5e1}}
.meta{{font-size:12px;color:#4b5563;margin-top:12px;background:white;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px}}
</style></head><body>
<h1>数字化重制版原型：原扫描页 vs 真文本重制</h1>
<div class="sub">右侧全部为可选中/可搜索的真文本与裁切图版，按 MinerU 块级 bbox 定位；已剔除印章、右侧竖排版权、页脚与扫描噪点。</div>
<div class="tabs">{tabs}</div>
<div id="view"></div>
<script>
const CASES={json.dumps(cases,ensure_ascii=False)};
function show(i){{
 const c=CASES[i];
 document.querySelectorAll('.tab').forEach((b,j)=>b.classList.toggle('on',j===i));
 document.getElementById('view').innerHTML=`
   <div class="row">
     <div class="col"><h3>原扫描页</h3><img class="orig" src="${{c.orig}}"></div>
     <div class="col"><h3>数字化重制版（真文本可选中）</h3>
       <div class="canvas" style="width:${{c.w}}px;height:${{c.h}}px">${{c.elems}}</div></div>
   </div>
   <div class="meta">${{c.title}} · ${{c.note}} ｜ 真文本块 ${{c.stats.text}} · 随附图版 ${{c.stats.asset}} · 原页裁切补图/公式 ${{c.stats.crop}} · 剔除装饰噪声 ${{c.stats.noise}}</div>`;
}}
document.querySelectorAll('.tab').forEach((b,i)=>b.onclick=()=>show(i));
show(0);
</script></body></html>"""
(LAB / "notes" / "remake_demo.html").write_text(html, encoding="utf-8")
for c in cases:
    print(c["title"], c["stats"])
print("SAVED remake_demo.html")
