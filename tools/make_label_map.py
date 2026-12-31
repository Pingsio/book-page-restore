"""把 60 页真实缩略图按主标签分组排成对照图，标注对应信号命中/漏检。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import pypdfium2 as pdfium  # noqa: E402

setup_env()

LABELS = json.loads((LAB / "samples" / "labels.json").read_text(encoding="utf-8"))["labels"]
FEATS = json.loads((LAB / "analysis" / "page_features.json").read_text(encoding="utf-8"))
STD = [f for f in FEATS if f["run_id"].startswith("A_")]
SAMPLES = {
    "A_hongqi": "红旗", "A_xuexi": "学习与批判", "A_zhaoxia": "朝霞",
    "A_shiwange": "十万个为什么", "A_zhusuan": "珠算", "A_mks": "马恩选集",
    "A_mulu": "马恩全集目录", "A_ziran": "自然辩证法", "A_wenyi": "文艺",
}
REL = {
    "A_hongqi": "红旗/1967/红旗1967-15.pdf",
    "A_xuexi": "学习与批判/1974/学习与批判1974.01.pdf",
    "A_zhaoxia": "朝霞/1975/朝霞1975.01.pdf",
    "A_shiwange": "十万个为什么/十万个为什么(1).pdf",
    "A_zhusuan": "青年自学丛书/珠算.pdf",
    "A_mks": "原著/马克思恩格斯选集.pdf",
    "A_mulu": "书目列表/马恩全集目录.pdf",
    "A_ziran": "《自然辩证法》杂志/自然辩证法1979-01.pdf",
    "A_wenyi": "其他/文艺资料.pdf",
}
import csv
rels = {}
with open(LAB / "samples" / "overview" / "overview_meta.json", encoding="utf-8") as fh:
    meta = json.load(fh)
for tag, info in meta.items():
    rels["A_" + tag] = info["rel"]

TAG_CN = {
    "toc": "目录", "blank": "空白", "table": "表格", "formula": "公式",
    "illustration": "插图", "cover": "封面", "title_page": "扉页",
    "quote_page": "语录页", "watermark_seal": "水印印章",
    "body_double": "双栏正文", "body_single": "单栏正文",
}
PRIORITY = ["toc", "table", "blank", "formula", "illustration", "cover",
            "title_page", "quote_page", "watermark_seal", "body_double", "body_single"]
SIGNAL_FOR = {
    "toc": "has_index", "blank": "low_chars_le30", "table": "has_table",
    "formula": "has_equation", "illustration": "has_image", "cover": "is_first_page",
    "body_double": "col_split",
}

items = []
for f in STD:
    p = str(f["pdf_page_1based"])
    tags = LABELS[f["run_id"]].get(p, [])
    main = min(tags, key=lambda t: PRIORITY.index(t)) if tags else "?"
    sig = SIGNAL_FOR.get(main)
    hit = None
    if sig == "col_split":
        hit = bool(f["col_split"]) or (f["type_counts"].get("ref_text", 0) >= 3 and f["type_counts"].get("text", 0) == 0)
    elif sig == "is_first_page":
        hit = f["pdf_page_1based"] == 1
    elif sig == "low_chars_le30":
        hit = f["body_chars"] <= 30
    elif sig:
        hit = bool(f[sig])
    items.append((main, f["run_id"], f["pdf_page_1based"], hit, f))

items.sort(key=lambda x: (PRIORITY.index(x[0]) if x[0] in PRIORITY else 99, x[1], x[2]))

FONT = "C:/Windows/Fonts/msyh.ttc"
f12 = ImageFont.truetype(FONT, 12)
f13 = ImageFont.truetype(FONT, 13)
f11 = ImageFont.truetype(FONT, 11)

CW, CH = 200, 272
COLS = 5
PER_SHEET = 30
GREEN = (26, 140, 88)
RED = (196, 62, 54)
GRAY = (140, 140, 140)
INK = (30, 30, 30)
MUTED = (110, 110, 110)
LINE = (205, 205, 205)
BG = (250, 250, 250)

pdfs = {}
for rid in rels:
    pdfs[rid] = pdfium.PdfDocument(str(SOURCE_ROOT / rels[rid]))

for sheet_idx in range(2):
    part = items[sheet_idx * PER_SHEET:(sheet_idx + 1) * PER_SHEET]
    rows = (len(part) + COLS - 1) // COLS
    W = COLS * CW + 20
    H = 46 + rows * CH + 14
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)
    d.text((14, 12), f"MinerU 4.4.6 页面预分类 · 60 页人工标签与信号命中 / 漏检 ({sheet_idx + 1}/2)", font=f13, fill=INK)
    d.text((14, 30), "绿点 = 对应信号命中    红点 = 漏检    灰点 = 无对应信号；括号内为识别字数", font=f11, fill=MUTED)
    for i, (main, rid, pno, hit, f) in enumerate(part):
        x = 10 + (i % COLS) * CW
        y = 44 + (i // COLS) * CH
        d.rectangle((x, y, x + CW - 6, y + CH - 6), fill="white", outline=LINE)
        img = pdfs[rid][pno - 1].render(scale=0.5).to_pil().convert("RGB")
        img.thumbnail((CW - 20, 212))
        sheet.paste(img, (x + (CW - 6 - img.width) // 2, y + 5))
        d.line((x + 6, y + 222, x + CW - 12, y + 222), fill=LINE)
        d.text((x + 8, y + 226), f"{SAMPLES.get(rid, rid)} p{pno} · {f['body_chars']}字", font=f11, fill=MUTED)
        col = GREEN if hit else RED if hit is False else GRAY
        mark = "命中" if hit else "漏检" if hit is False else "无信号"
        d.ellipse((x + 8, y + 246, x + 16, y + 254), fill=col)
        d.text((x + 21, y + 242), f"{TAG_CN.get(main, main)}  {mark}", font=f12, fill=INK)
    out = LAB / "samples" / "overview" / f"label_map_{sheet_idx + 1}.png"
    sheet.save(out)
    print("SAVED", out, sheet.size)

for pdf in pdfs.values():
    pdf.close()
