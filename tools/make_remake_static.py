"""用 PIL 按同一套 bbox/字号绘制重制版近似静态对照图，供目检版式还原度。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

html = (LAB / "notes" / "remake_demo.html").read_text(encoding="utf-8")
m = re.search(r"const CASES=(\[.*?\]);", html, re.S)
cases = json.loads(m.group(1))
font_path = "C:/Windows/Fonts/simsun.ttc"
bold_path = "C:/Windows/Fonts/simhei.ttf"

rows = []
for c in cases:
    W, H = c["w"], c["h"]
    orig = Image.open(LAB / "notes" / c["orig"]).convert("RGB")
    orig = orig.resize((int(W), int(H)))
    remake = Image.new("RGB", (int(W), int(H)), "white")
    d = ImageDraw.Draw(remake)
    for e in c["elems"].splitlines():
        style = dict(re.findall(r"([a-z-]+):([^;\"]+)", e))
        x, y, w, h = (float(style[k].replace("px", "")) for k in ("left", "top", "width", "height"))
        if e.startswith("<img"):
            src = re.search(r'src="([^"]+)"', e).group(1)
            im = Image.open(LAB / "notes" / src).convert("RGB").resize((max(1, int(w)), max(1, int(h))))
            remake.paste(im, (int(x), int(y)))
        else:
            body = re.search(r">([^<]*)</div>$", e)
            txt = body.group(1).replace("&quot;", '"').replace("&amp;", "&") if body else ""
            fs = float(style["font-size"].replace("px", ""))
            fw = int(style["font-weight"])
            fnt = ImageFont.truetype(bold_path if fw >= 500 else font_path, int(round(fs)))
            lines, cur = [], ""
            for ch in txt:
                if d.textlength(cur + ch, font=fnt) > w and cur:
                    lines.append(cur)
                    cur = ch
                else:
                    cur += ch
            if cur:
                lines.append(cur)
            d.multiline_text((x, y), "\n".join(lines), font=fnt, fill="#111111", spacing=2)
    pair = Image.new("RGB", (int(W * 2 + 24), int(H + 44)), "#f8fafc")
    pd = ImageDraw.Draw(pair)
    pd.text((8, 8), f"{c['title']}  ·  原扫描页", fill="#111827")
    pd.text((int(W + 32), 8), "数字化重制版（真文本 + 裁切图版，已剔噪声）", fill="#111827")
    pair.paste(orig, (8, 36))
    pair.paste(remake, (int(W + 24), 36))
    rows.append(pair)

out = LAB / "notes" / "remake_static_compare.png"
sheet = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows) + 20), "white")
y = 0
for r in rows:
    sheet.paste(r, (0, y))
    y += r.height
sheet.save(out)
print("SAVED", out, sheet.size)
