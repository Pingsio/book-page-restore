"""工作台版本快照：把每次验收通过的渲染产物打包存档，带 Git 提交号与关键参数，支持列出/查看/对比/恢复。

背景：工作台 HTML（notes/）与验收 JSON（analysis/）属于运行产物，不进 Git；
代码改动由 Git 提交记录，渲染结果的历史则由本脚本留存（notes/_releases/）。

用法（在仓库根或任意目录）：
  python -I tools/checkpoint.py save "本次改了什么"        # 存档当前 HTML + 3 份验收 JSON，含 manifest
  python -I tools/checkpoint.py list                       # 列出全部快照
  python -I tools/checkpoint.py show 0003                  # 查看某次快照的完整 manifest
  python -I tools/checkpoint.py diff 0002 0003             # 对比两次快照的关键指标
  python -I tools/checkpoint.py restore 0002               # 把旧快照的 HTML/JSON 恢复到 notes/ 与 analysis/

纯回退代码：git log / git show <commit>；git revert <commit> 或 git checkout <commit> -- tools config
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB  # noqa: E402

OUT_DIR = LAB / "notes" / "_releases"
INDEX = OUT_DIR / "INDEX.md"

# 纳入快照的产物：工作台 + 标定/守恒/DOM 三份验收 JSON
def _artifacts(book: str | None) -> list[tuple[str, Path]]:
    """按册号返回产物清单；默认第一册沿用历史根目录，其他册在 notes/<book>/ 与 analysis/<book>/。"""
    lab = LAB
    if not book or book == "O_1975_1_8dd9a93f":
        return [
            ("full_book_compare.html", lab / "notes" / "full_book_compare.html"),
            ("full_book_check.json", lab / "analysis" / "full_book_check.json"),
            ("inverse_layout.json", lab / "analysis" / "inverse_layout.json"),
            ("dom_layout_audit.json", lab / "analysis" / "dom_layout_audit.json"),
        ]
    return [
        ("full_book_compare.html", lab / "notes" / book / "full_book_compare.html"),
        ("full_book_check.json", lab / "analysis" / book / "full_book_check.json"),
        ("inverse_layout.json", lab / "analysis" / book / "inverse_layout.json"),
        ("dom_layout_audit.json", lab / "analysis" / book / "dom_layout_audit.json"),
    ]


ARTIFACTS = _artifacts(None)  # 由 main() 按命令行 --book 覆盖
RULE_KEYS = [
    "glyph_scale", "normal_font_px", "normal_line_height_px", "dense_font_px",
    "dense_line_height_px", "frame_width_px", "frame_top_px", "pageno_top_px",
    "title_top_px", "title_sink_px", "small_font_px", "footnote_font_px",
]


def _git(*args: str) -> str:
    try:
        r = subprocess.run(["git", "-C", str(LAB), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshots() -> list[Path]:
    if not OUT_DIR.exists():
        return []
    return sorted(OUT_DIR.glob("[0-9][0-9][0-9][0-9]_*.zip"))


def _load_manifest(z: Path) -> dict:
    with zipfile.ZipFile(z) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))


def _find(key: str) -> Path:
    """按编号（0003 / 3）或文件名查找快照。"""
    snaps = _snapshots()
    k = key.strip()
    for z in snaps:
        if z.name.startswith(k) or z.stem.split("_")[0] == k.zfill(4):
            return z
    raise SystemExit(f"找不到快照 {key}；现有：{[z.stem for z in snaps]}")


def _collect() -> dict:
    missing = [str(p) for _, p in ARTIFACTS if not p.exists()]
    if missing:
        raise SystemExit("缺少产物（先跑 restore_full_book.py --html-only 与 dom_audit.py）：" + ", ".join(missing))
    check = json.loads(ARTIFACTS[1][1].read_text(encoding="utf-8"))
    inverse = json.loads(ARTIFACTS[2][1].read_text(encoding="utf-8"))
    dom = json.loads(ARTIFACTS[3][1].read_text(encoding="utf-8"))
    rule = inverse.get("rule", {})
    problems = dom.get("summary", {}).get("problems", {})
    return {
        "rule": {k: rule.get(k) for k in RULE_KEYS if k in rule},
        "totals": check.get("totals", {}),
        "audit_summary": inverse.get("summary", {}),
        "dom": {
            "problems": {k: len(v) for k, v in problems.items()},
            "fill_quantiles": dom.get("summary", {}).get("fill_quantiles"),
        },
    }


def cmd_save(note: str, book: str | None = None) -> None:
    global ARTIFACTS
    ARTIFACTS = _artifacts(book)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    info = _collect()
    seq = max((int(z.stem.split("_")[0]) for z in _snapshots()), default=0) + 1
    now = datetime.now()
    sid = f"{seq:04d}"
    name = f"{sid}_{now:%Y%m%d-%H%M}"
    dirty = [l for l in _git("status", "--porcelain").splitlines() if l.strip()]
    manifest = {
        "id": sid, "created": now.isoformat(timespec="seconds"), "note": note, "book": book,
        "git": {
            "commit": _git("rev-parse", "--short", "HEAD"),
            "commit_full": _git("rev-parse", "HEAD"),
            "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
            "dirty": bool(dirty), "dirty_files": [d[:120] for d in dirty],
        },
        "rule": info["rule"], "totals": info["totals"],
        "audit_summary": info["audit_summary"], "dom": info["dom"],
        "files": {n: {"sha256": _sha256(p), "bytes": p.stat().st_size} for n, p in ARTIFACTS},
    }
    zpath = OUT_DIR / f"{name}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        for n, p in ARTIFACTS:
            zf.write(p, arcname=n)
    t = info["totals"]
    problems = sum(info["dom"]["problems"].values())
    line = (f"| {sid} | {now:%Y-%m-%d %H:%M} | {note} | `{manifest['git']['commit']}`"
            f"{' ⚠脏' if dirty else ''} | {t.get('pages')} 页 / {t.get('ocr_lines')} 行 / "
            f"{t.get('ocr_chars')} 字 | mismatch {t.get('mismatch')} | DOM 问题 {problems} | "
            f"字形 ×{info['rule'].get('glyph_scale')} |")
    if not INDEX.exists():
        INDEX.write_text("# 工作台快照索引\n\n| 编号 | 时间 | 说明 | Git | 规模 | 守恒 | DOM | 字形倍率 |\n"
                         "|---|---|---|---|---|---|---|---|\n", encoding="utf-8")
    with INDEX.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    print("SAVED", zpath.name, f"({zpath.stat().st_size/1024:.0f} KB)")
    if dirty:
        print("WARN 工作区有未提交改动（快照已记录 dirty_files，但代码回退请以 commit 为准）：")
        for d in manifest["git"]["dirty_files"]:
            print("  ", d)


def cmd_list() -> None:
    snaps = _snapshots()
    if not snaps:
        print("（暂无快照）")
        return
    for z in snaps:
        m = _load_manifest(z)
        print(f"{m['id']}  {m['created'].replace('T', ' ')}  git:{m['git']['commit']}"
              f"{' dirty' if m['git']['dirty'] else ''}  {m['note']}")


def cmd_show(key: str) -> None:
    m = _load_manifest(_find(key))
    print(json.dumps(m, ensure_ascii=False, indent=2))


def cmd_diff(a: str, b: str) -> None:
    ma, mb = _load_manifest(_find(a)), _load_manifest(_find(b))
    print(f"对比 {ma['id']} ({ma['note']}) → {mb['id']} ({mb['note']})")
    for section in ("rule", "totals", "dom"):
        ka, kb = ma.get(section, {}), mb.get(section, {})
        for k in sorted(set(ka) | set(kb)):
            if ka.get(k) != kb.get(k):
                print(f"  {section}.{k}: {ka.get(k)!r} → {kb.get(k)!r}")
    if ma["git"]["commit"] != mb["git"]["commit"]:
        print(f"  git.commit: {ma['git']['commit']} → {mb['git']['commit']}")


def cmd_restore(key: str) -> None:
    z = _find(key)
    m = _load_manifest(z)
    backup = OUT_DIR / f"_before_restore_{datetime.now():%Y%m%d-%H%M%S}"
    backup.mkdir(parents=True, exist_ok=True)
    for n, p in ARTIFACTS:
        if p.exists():
            shutil.copy2(p, backup / n)
    with zipfile.ZipFile(z) as zf:
        for n, p in ARTIFACTS:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(zf.read(n))
    print(f"RESTORED {m['id']} ({m['created']}) 产物已恢复到 notes/ 与 analysis/；原产物备份在 {backup}")
    print(f"若需连代码一起回到那次：git -C \"{LAB}\" checkout {m['git']['commit']} -- tools config")
    print(f"注意：快照记录 commit {m['git']['commit']}；建议先 git stash 或新开分支，避免丢当前改动。")


def main() -> None:
    ap = argparse.ArgumentParser(description="工作台版本快照（notes/_releases）")
    ap.add_argument("--book", default=None, help="册号（exp_overnight/<run_id>），默认第一册")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("save"); p.add_argument("note"); p.set_defaults(fn=lambda a: cmd_save(a.note, a.book))
    sub.add_parser("list").set_defaults(fn=lambda a: cmd_list())
    p = sub.add_parser("show"); p.add_argument("id"); p.set_defaults(fn=lambda a: cmd_show(a.id))
    p = sub.add_parser("diff"); p.add_argument("a"); p.add_argument("b"); p.set_defaults(fn=lambda a: cmd_diff(a.a, a.b))
    p = sub.add_parser("restore"); p.add_argument("id"); p.set_defaults(fn=lambda a: cmd_restore(a.id))
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
