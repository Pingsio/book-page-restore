"""生成静态「原页 vs 识别框」并排对照图，便于直接查看与嵌入演示。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

cases = json.loads((LAB / "notes" / "cases.json").read_text(encoding="utf-8"))
img_dir = LAB / "notes" / "cases_img"
FONT = "C:/Windows/Fonts/msyh.ttc"
f_title = ImageFont.truetype(FONT, 18)
f_sub = ImageFont.truetype(FONT, 13)
f_lab = ImageFont.truetype(FONT, 12)


def hex_rgb(c: str) -> tuple[int, int, int]:
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


overview = []
for c in cases:
    orig = Image.open(img_dir / f"{c['id']}.png").convert("RGB")
    w, h = orig.size
    marked = orig.copy()
    draw = ImageDraw.Draw(marked, "RGBA")
    for b in c["blocks"]:
        x0, y0, x1, y1 = b["bbox"]
        box = (x0 * w, y0 * h, x1 * w, y1 * h)
        col = hex_rgb(b["color"])
        draw.rectangle(box, fill=col + (36,), outline=col + (255,), width=4)
        label = f"#{b['i']} {b['type']}"
        lx, ly = max(2, box[0] + 3), max(2, box[1] + 2)
        tw = draw.textlength(label, font=f_lab)
        draw.rectangle((lx - 2, ly - 1, lx + tw + 5, ly + 17), fill=col + (230,))
        draw.text((lx + 1, ly), label, font=f_lab, fill=(255, 255, 255, 255))
    gap = 16
    top = 68
    canvas = Image.new("RGB", (w * 2 + gap, top + h + 14), (245, 246, 248))
    cd = ImageDraw.Draw(canvas)
    cd.text((12, 10), f"{c['title']}  |  {c['book']} p{c['page']}", font=f_title, fill=(28, 36, 48))
    cd.text((12, 38), "人工标签：" + " / ".join(c["tags"]) +
            f"    MinerU 输出：{len(c['blocks'])} 块、{c['total_chars']} 字    "
            + "  ".join(f"{k}:{v}" for k, v in c["type_counts"].items()),
            font=f_sub, fill=(85, 100, 118))
    cd.text((12, top - 18), "原 PDF 扫描页", font=f_sub, fill=(60, 72, 90))
    cd.text((w + gap + 12, top - 18), "MinerU 识别区域（块级 bbox 叠加）", font=f_sub, fill=(60, 72, 90))
    canvas.paste(orig, (0, top))
    canvas.paste(marked, (w + gap, top))
    out = img_dir / f"{c['id']}_compare.png"
    canvas.save(out)
    overview.append(canvas)
    print("COMPARE", out.name, canvas.size)

# 总览：3 张最典型的案例纵向排
keys = {"toc_as_text", "table_as_image", "table_and_toc_lost"}
sel = [o for c, o in zip(cases, overview) if c["id"] in keys]
tw = 1100
parts = []
for im in sel:
    th = round(im.height * tw / im.width)
    parts.append(im.resize((tw, th), Image.LANCZOS))
tot = Image.new("RGB", (tw, sum(p.height for p in parts) + 20 * (len(parts) - 1)), (245, 246, 248))
y = 0
for p in parts:
    tot.paste(p, (0, y))
    y += p.height + 20
out_all = LAB / "notes" / "cases_img" / "top3_compare.png"
tot.save(out_all)
print("TOP3", out_all, tot.size)
