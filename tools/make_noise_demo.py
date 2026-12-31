"""生成「噪声块剔除」逐页直观演示：原页 vs 噪声/真内容框叠加。"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402
from noise_filter import area  # noqa: E402
from analyze_schema import block_text, bbox_of  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

setup_env()
noise = json.loads((LAB / "analysis" / "noise_report.json").read_text(encoding="utf-8"))

meta = json.loads((LAB / "samples" / "overview" / "overview_meta.json").read_text(encoding="utf-8"))
REL = {"N_hongqi76_01": "红旗/1976/1976-01.pdf",
       "N_xuexi74_03": "学习与批判/学习与批判1974.03.pdf",
       "A_zhaoxia": "A_zhaoxia"}

CASES = [
    ("hongqi_p47", "N_hongqi76_01", 47, "红旗 1976.01 p47",
     "左下角印章 + 右侧竖排版权 + 页脚刊期 + 文章标题 + 小圆圈墨点", "纯正文（带标题与印刷圆点）"),
    ("hongqi_p25", "N_hongqi76_01", 25, "红旗 1976.01 p25",
     "上述噪声 + 正文中的小圆圈墨点被误框成 image", "纯正文（含印刷圆点噪点）"),
    ("hongqi_p68", "N_hongqi76_01", 68, "红旗 1976.01 p68",
     "无标题，仅印章 + 竖排版权 + 小圆圈墨点", "纯正文（双栏）"),
    ("hongqi_p1", "N_hongqi76_01", 1, "红旗 1976.01 p1",
     "封面整版大图（面积 0.70），必须保留", "整版插图封面"),
    ("xuexi_p35", "N_xuexi74_03", 35, "学习与批判 1974.03 p35",
     "细长行内公式（宽高比约 20:1），不被小方块规则误删", "含公式需特殊处理"),
    ("zhaoxia_p21", "A_zhaoxia", 21, "朝霞 p21",
     "偶发小插图（仅 2 页出现，非重复噪点），保留", "含小插图需特殊处理"),
]

font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15)
font_sm = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 12)
out_dir = LAB / "notes" / "noise_img"
out_dir.mkdir(parents=True, exist_ok=True)


def draw_case(cid: str, rid: str, pno: int, title: str, note: str, truth: str):
    d = json.loads((LAB / "runs" / rid / "unpacked" / "middle_json.json").read_text(encoding="utf-8"))
    pg = next(x for x in d["pages"] if x["page_idx"] == pno - 1)
    rel = REL[rid]
    if rid.startswith("A_"):
        rel = meta[rid[2:]]["rel"]
    pdf = pdfium.PdfDocument(str(SOURCE_ROOT / rel))
    im = pdf[pno - 1].render(scale=1.2).to_pil().convert("RGB")
    pw, ph = im.size
    pdf.close()

    noise_list = noise[rid]["noise_by_page"].get(str(pno - 1), [])
    noise_keys = {(n["type"], tuple(n["bbox"])) for n in noise_list}
    noise_by_type = {}
    for n in noise_list:
        noise_by_type.setdefault(n["reason"], []).append(n)

    overlay = im.copy()
    draw = ImageDraw.Draw(overlay, "RGBA")
    kept = []
    for b in pg.get("blocks", []):
        bb = bbox_of(b)
        if not bb:
            continue
        box = [bb[0] * pw, bb[1] * ph, bb[2] * pw, bb[3] * ph]
        key = (b.get("type"), tuple(round(x, 3) for x in bb))
        if key in noise_keys or (b.get("type"), tuple(bb)) in noise_keys:
            # 噪声块：蓝色虚线（用实线浅蓝底模拟）
            draw.rectangle(box, fill=(59, 130, 246, 30), outline=(37, 99, 235, 220), width=3)
            txt = b.get("type")
            draw.rectangle([box[0], max(0, box[1] - 17), box[0] + len(txt) * 9 + 8, max(0, box[1] - 17) + 16],
                           fill=(37, 99, 235, 220))
            draw.text((box[0] + 4, max(0, box[1] - 16)), txt, font=font_sm, fill="white")
        else:
            kept.append(b)
            draw.rectangle(box, fill=(239, 68, 68, 35), outline=(220, 38, 38, 240), width=4)
            txt = b.get("type")
            draw.rectangle([box[0], max(0, box[1] - 17), box[0] + len(txt) * 9 + 8, max(0, box[1] - 17) + 16],
                           fill=(220, 38, 38, 230))
            draw.text((box[0] + 4, max(0, box[1] - 16)), txt, font=font_sm, fill="white")

    # 拼原页 + 叠加页
    W, H = 420, 590
    a, b = im.copy(), overlay
    a.thumbnail((W - 16, H - 16))
    b.thumbnail((W - 16, H - 16))
    canvas = Image.new("RGB", (W * 2, H + 96), "white")
    cd = ImageDraw.Draw(canvas)
    exotic = ("image", "table", "equation", "equation_inline", "index", "doc_title",
              "aside_text", "chart", "code")
    core = ("image", "table", "equation", "equation_inline", "index", "chart", "code")
    raw_flag = any(b.get("type") in exotic for b in pg.get("blocks", []))
    clean_flag = any(b.get("type") in core for b in kept)
    cd.text((12, 8), f"{title}  ·  原扫描页", font=font, fill="#111827")
    cd.text((W + 12, 8), "MinerU 块判定：蓝=噪声剔除  红=保留块", font=font, fill="#111827")
    canvas.paste(a, ((W - a.width) // 2, 36))
    canvas.paste(b, (W + (W - b.width) // 2, 36))
    cd.text((12, H + 4), f"真实内容：{truth}", font=font_sm, fill="#374151")
    cd.text((12, H + 24), note, font=font_sm, fill="#6b7280")
    n_reason = ", ".join(f"{k}:{len(v)}" for k, v in noise_by_type.items()) or "无"
    cd.text((12, H + 46), f"剔除 {len(noise_list)} 块（{n_reason}）；保留 {len(kept)} 块",
            font=font_sm, fill="#1d4ed8")
    cd.text((W + 12, H + 4),
            f"过滤前判定：{'需特殊处理' if raw_flag else '纯正文'}   →   过滤后：{'需特殊处理' if clean_flag else '纯正文'}",
            font=font_sm, fill="#b91c1c" if clean_flag else "#15803d")
    cd.text((W + 12, H + 24), "红框中的 doc_title 是可正常 OCR 的文本标题，不构成特殊处理信号",
            font=font_sm, fill="#6b7280")
    out = out_dir / f"{cid}.png"
    canvas.save(out)
    return {"id": cid, "title": title, "note": note, "truth": truth,
            "img": f"noise_img/{cid}.png", "noise_n": len(noise_list),
            "noise_by_reason": {k: len(v) for k, v in noise_by_type.items()},
            "noise_details": noise_list, "kept_n": len(kept),
            "raw_flag": raw_flag, "clean_flag": clean_flag}


cases = [draw_case(*c) for c in CASES]
(LAB / "notes" / "noise_cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")

# 静态三页拼图
sel = [cases[0], cases[1], cases[3]]
ims = [Image.open(LAB / "notes" / c["img"]) for c in sel]
tw = 760
scaled = [x.resize((tw, int(x.height * tw / x.width))) for x in ims]
sheet = Image.new("RGB", (tw, sum(x.height for x in scaled)), "white")
y = 0
for x in scaled:
    sheet.paste(x, (0, y))
    y += x.height
sheet.save(LAB / "notes" / "noise_demo_compare.png")

# 交互 HTML
tabs = "".join(f'<button class="tab" data-i="{i}">{c["title"]}</button>' for i, c in enumerate(cases))
html = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><title>噪声块剔除逐页演示</title>
<style>
body{{font-family:"Microsoft YaHei",system-ui,sans-serif;background:#f8fafc;margin:0;padding:24px;color:#111827}}
h1{{font-size:22px;margin:0 0 6px}} .sub{{color:#6b7280;font-size:13px;margin-bottom:16px}}
.tabs{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}}
.tab{{border:1px solid #cbd5e1;background:white;border-radius:8px;padding:8px 14px;cursor:pointer;font-size:13px}}
.tab.on{{background:#1d4ed8;color:white;border-color:#1d4ed8}}
.card{{background:white;border:1px solid #e2e8f0;border-radius:12px;padding:18px}}
.card img{{width:100%;max-width:1100px;display:block;margin:auto;border:1px solid #e5e7eb}}
.legend{{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;margin:10px 0}}
.sw{{display:inline-block;width:14px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:5px}}
table{{border-collapse:collapse;width:100%;font-size:12px;margin-top:14px}}
th,td{{border:1px solid #e5e7eb;padding:6px 8px;text-align:left}}
th{{background:#f1f5f9}} .tag{{display:inline-block;padding:2px 7px;border-radius:5px;font-size:11px;margin-right:4px}}
</style></head><body>
<h1>装饰性噪声块剔除：逐页识别实况</h1>
<div class="sub">左＝原 PDF 扫描页；右＝MinerU 块叠加。蓝框＝跨页重复/边缘小面积/重复小噪点，判为可忽略噪声并剔除；红框＝保留的真实特殊内容。</div>
<div class="tabs">{tabs}</div>
<div class="card" id="card"></div>
<script>
const CASES={json.dumps(cases,ensure_ascii=False)};
function show(i){{
  const c=CASES[i];
  document.querySelectorAll('.tab').forEach((b,j)=>b.classList.toggle('on',j===i));
  let rows=c.noise_details.map(n=>`<tr><td>${{n.type}}</td><td>${{n.reason}}</td><td>${{n.bbox.join(', ')}}</td><td>${{n.area}}</td><td>${{n.text||'(空)'}}</td></tr>`).join('');
  document.getElementById('card').innerHTML=`
    <div style="font-size:16px;font-weight:600">${{c.title}}</div>
    <div style="font-size:13px;color:#4b5563;margin:4px 0 10px">${{c.note}} · 真实内容：${{c.truth}}</div>
    <div class="legend"><span><i class="sw" style="background:#2563eb"></i>噪声剔除 ${{c.noise_n}} 块</span>
    <span><i class="sw" style="background:#dc2626"></i>真特殊内容保留 ${{c.kept_n}} 块</span></div>
    <img src="${{c.img}}">
    <table><thead><tr><th>块类型</th><th>判噪依据</th><th>归一化 bbox</th><th>面积</th><th>抽取文本</th></tr></thead><tbody>${{rows||'<tr><td colspan="5">无噪声块</td></tr>'}}</tbody></table>`;
}}
document.querySelectorAll('.tab').forEach((b,i)=>b.onclick=()=>show(i));
show(0);
</script></body></html>"""
(LAB / "notes" / "noise_demo.html").write_text(html, encoding="utf-8")
print("DONE", len(cases), "cases")
