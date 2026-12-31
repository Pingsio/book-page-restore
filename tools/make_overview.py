"""为候选 PDF 生成均匀抽样页联系表，用于人工定位页面类型并挑实验页。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, SOURCE_ROOT, setup_env  # noqa: E402

SAMPLES = {
    "hongqi": "红旗/1967/1967-15.pdf",
    "xuexi": "学习与批判/学习与批判1974.01.pdf",
    "zhaoxia": "朝霞/朝霞1976.04.pdf",
    "shiwange": "十万个为什么/十万个为什么5化学.pdf",
    "zhusuan": "青年自学丛书/珠算基础知识 青年自学丛书.pdf",
    "mks": "原著/马克思恩格斯/马克斯恩格斯全集[第二版-1985后]/马克思恩格斯全集 第十四卷（下）.pdf",
    "mulu": "书目列表/马恩全集目录.pdf",
    "ziran": "《自然辩证法》杂志/自然辩证法杂志 1974年 第2期.pdf",
    "wenyi": "书目列表/文艺评论集1974.pdf",
}


def pick_pages(n: int, k: int = 24) -> list[int]:
    if n <= k:
        return list(range(1, n + 1))
    pages = {1, 2, 3, n}
    for i in range(k - 4):
        pages.add(round(1 + i * (n - 1) / (k - 5)))
    return sorted(p for p in pages if 1 <= p <= n)[:k]


def main() -> int:
    setup_env()
    out_dir = LAB / "samples" / "overview"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {}
    for tag, rel in SAMPLES.items():
        pdf_path = SOURCE_ROOT / rel
        if not pdf_path.is_file():
            print("MISSING", tag, pdf_path)
            continue
        pdf = pdfium.PdfDocument(str(pdf_path))
        n = len(pdf)
        pages = pick_pages(n)
        thumb_w, thumb_h = 230, 330
        cols, cell_h = 4, thumb_h + 26
        rows_n = (len(pages) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * thumb_w, rows_n * cell_h), "white")
        draw = ImageDraw.Draw(sheet)
        for idx, pno in enumerate(pages):
            page = pdf[pno - 1]
            img = page.render(scale=0.75).to_pil().convert("RGB")
            img.thumbnail((thumb_w - 8, thumb_h - 8))
            x = (idx % cols) * thumb_w
            y = (idx // cols) * cell_h
            sheet.paste(img, (x + (thumb_w - img.width) // 2, y + 4))
            draw.text((x + 6, y + thumb_h + 2), f"p{pno}/{n} {tag}", fill="black")
            page.close()
        pdf.close()
        dest = out_dir / f"{tag}.png"
        sheet.save(dest)
        meta[tag] = {"rel": rel, "pages": n, "sampled": pages, "sheet": str(dest)}
        print("OK", tag, n, "pages ->", dest)
    (out_dir / "overview_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
