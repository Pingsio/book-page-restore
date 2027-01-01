"""一键新册全流程：MinerU standard 扫描（如缺）→ 行级全量抽取 → 逆向标定+渲染 → DOM 实测验收。

跨册复用入口。全部步骤幂等：已有产物自动跳过，可直接断点重跑。
用法：
  python -I tools/run_volume.py "摘译/摘译  外国哲学历史经济  1975第3期 (上海外国哲学历史经济著作编译组编) (z-lib.org).pdf"
  python -I tools/run_volume.py <pdf_rel> --run-id O_xxx_hash        # 显式指定册号（默认按路径 slug）
  python -I tools/run_volume.py <pdf_rel> --no-render               # 只补扫描与抽取
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, PY, SOURCE_ROOT  # noqa: E402
from overnight_precompute import slug  # noqa: E402


def sh(args: list[str]) -> None:
    print("+", " ".join(args), flush=True)
    r = subprocess.run(args)
    if r.returncode != 0:
        raise SystemExit(f"[run_volume] 步骤失败 rc={r.returncode}: {' '.join(args)}")


def main() -> None:
    ap = argparse.ArgumentParser(description="新册全流程：扫描→抽取→渲染→审计")
    ap.add_argument("pdf_rel", help="相对资料库根的 PDF 路径")
    ap.add_argument("--run-id", default=None, help="册号（默认按 PDF 路径 slug，与批量预跑一致）")
    ap.add_argument("--no-render", action="store_true", help="只做扫描与抽取，不渲染")
    ap.add_argument("--no-audit", action="store_true", help="渲染后跳过 DOM 审计")
    a = ap.parse_args()

    pdf = SOURCE_ROOT / a.pdf_rel
    if not pdf.is_file():
        raise SystemExit(f"找不到 PDF：{pdf}")
    rid = a.run_id or slug(a.pdf_rel)
    print(f"[book] {a.pdf_rel}\n[run ] {rid}")

    # 1) MinerU standard 全功能扫描（断点续跑：已有 unpacked 产物则跳过，不重复烧 GPU）
    middle = LAB / "runs" / rid / "unpacked" / "middle_json.json"
    if not middle.is_file():
        import tempfile
        cfg = {"experiment": "run_volume",
               "runs": [{"id": rid, "rel": a.pdf_rel, "tier": "standard",
                         "ocr_mode": "ocr", "format": "zip"}]}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                         encoding="utf-8", dir=LAB / "config") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
            cfg_path = Path(f.name)
        sh([str(PY), "-I", str(LAB / "tools" / "run_exp.py"), str(cfg_path), rid])
        cfg_path.unlink(missing_ok=True)
    if not middle.is_file():
        raise SystemExit(f"扫描产物缺失：{middle}（查看 logs/{rid}.log）")

    # 2) 行级全量抽取（middle_json + PP-OCRv6 ch/seal → full_ocr.json）
    out_dir = LAB / "exp_overnight" / rid
    full = out_dir / "full_ocr.json"
    if not full.is_file():
        sh([str(PY), "-I", str(LAB / "tools" / "extract_full_ocr_batch.py"),
            a.pdf_rel, rid, str(out_dir)])

    # 3) 逆向标定 + 渲染 + 守恒校验
    if not a.no_render:
        sh([str(PY), "-I", str(LAB / "tools" / "restore_full_book.py"),
            "--run-id", rid, "--html-only"])

    # 4) DOM 实测验收
    if not (a.no_render or a.no_audit):
        sh([str(PY), "-I", str(LAB / "tools" / "dom_audit.py"), "--book", rid])

    # 5) 汇报关键指标
    check = LAB / "analysis" / rid / "full_book_check.json"
    if check.is_file():
        c = json.loads(check.read_text(encoding="utf-8"))
        t = c["totals"]
        print("\n[守恒] pages=%s ocr_lines=%s flow=%s table=%s pageno=%s anchor=%s mismatch=%s" % (
            t.get("pages"), t.get("ocr_lines"), t.get("flow_lines"), t.get("table_lines"),
            t.get("pageno_lines"), t.get("anchor_lines"), t.get("mismatch")))
        print("[工作台]", LAB / "notes" / rid / "full_book_compare.html")


if __name__ == "__main__":
    main()
