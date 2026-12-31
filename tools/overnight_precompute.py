"""夜间 OCR 预跑调度器：把 MinerU standard 全功能 + 同套行级原始数据批量落盘，
供次日直接基于原始数据讨论、改流程、做还原实验，不必等待模型。

每册独立子进程、可断点续跑、带超时与磁盘/异常熔断。全部属实验阶段产物。
用法：
  python -I overnight_precompute.py [--until 2026-12-30T08:00] [--min-free-gb 30]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, PY, SOURCE_ROOT, setup_env  # noqa: E402

RUNS = LAB / "runs"
EXPOUT = LAB / "exp_overnight"
INDEX = LAB / "analysis" / "overnight_index.json"
PROGRESS = LAB / "analysis" / "overnight_progress.jsonl"
SINGLE_CFG = LAB / "config" / "_overnight_single.json"
LOG = LAB / "logs" / "overnight.log"

# 优先级：跨类别代表册，与既有 A/C/E/G 实验可直接对照
PRIORITY = [
    "红旗/1976/1976-01.pdf",
    "学习与批判/学习与批判1974.03.pdf",
    "摘译/摘译 外国自然科学哲学 专辑一 遗传工程专辑 1975.pdf",
    "朝霞/朝霞1976.04.pdf",
    "十万个为什么/十万个为什么5化学.pdf",
    "青年自学丛书/珠算基础知识 青年自学丛书.pdf",
    "《自然辩证法》杂志/自然辩证法杂志 1974年 第2期.pdf",
    "书目列表/文艺评论集1974.pdf",
    "红旗/1967/1967-15.pdf",
    "书目列表/马恩全集目录.pdf",
    "原著/马克思恩格斯/马克斯恩格斯全集[第二版-1985后]/马克思恩格斯全集 第十四卷（下）.pdf",
]


def slug(rel: str) -> str:
    h = hashlib.sha256(rel.encode("utf-8")).hexdigest()[:8]
    stem = Path(rel).stem[:24]
    ascii_stem = "".join(c if (c.isascii() and (c.isalnum() or c in "-_")) else "_" for c in stem)
    return f"O_{ascii_stem.strip('_') or 'doc'}_{h}"


def queue(series: list[str] | None = None) -> list[tuple[str, str]]:
    all_pdfs = sorted(p.relative_to(SOURCE_ROOT).as_posix()
                      for p in SOURCE_ROOT.rglob("*.pdf") if p.is_file())
    if series:
        wanted = set(series)
        picked = sorted(r for r in all_pdfs if r.split("/")[0] in wanted)
        # 系列按用户指定顺序，系列内把既有实验代表册提到最前
        order = {name: i for i, name in enumerate(series)}
        picked.sort(key=lambda r: (order.get(r.split("/")[0], 99),
                                   0 if r in PRIORITY else 1, r))
        return [(slug(r), r) for r in picked]
    seen = set()
    out = []
    for rel in PRIORITY:
        if rel in all_pdfs and rel not in seen:
            out.append((slug(rel), rel))
            seen.add(rel)
    for rel in all_pdfs:
        if rel not in seen:
            out.append((slug(rel), rel))
            seen.add(rel)
    return out


def done(rid: str) -> bool:
    m = RUNS / rid / "metrics.json"
    f = EXPOUT / rid / "full_ocr.json"
    if not (m.is_file() and f.is_file()):
        return False
    try:
        return json.loads(m.read_text(encoding="utf-8")).get("zip_ok", False)
    except Exception:
        return False


def append_progress(rec: dict) -> None:
    with open(PROGRESS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if INDEX.is_file():
        try:
            idx = json.loads(INDEX.read_text(encoding="utf-8"))
        except Exception:
            idx = {"schema": "overnight-index-v1", "items": {}}
    else:
        idx = {"schema": "overnight-index-v1", "items": {}}
    idx["items"][rec["id"]] = rec
    idx["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    INDEX.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")


def run_cmd(cmd: list[str], timeout: int, log_path: Path) -> tuple[int, str]:
    t0 = time.perf_counter()
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("CMD: " + " ".join(cmd) + "\n")
        f.flush()
        try:
            p = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=timeout)
            rc = p.returncode
        except subprocess.TimeoutExpired:
            f.write(f"\n[overnight] TIMEOUT after {timeout}s\n")
            rc = 124
    return rc, f"{time.perf_counter() - t0:.1f}s"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="2026-12-30T08:00")
    ap.add_argument("--min-free-gb", type=float, default=30.0)
    ap.add_argument("--max-books", type=int, default=0, help="0 = 不限")
    ap.add_argument("--series", default="", help="逗号分隔，只跑这些顶层系列，如 摘译,朝霞,学习与批判")
    args = ap.parse_args()
    series = [s.strip() for s in args.series.split(",") if s.strip()]
    deadline = dt.datetime.fromisoformat(args.until)
    setup_env()
    EXPOUT.mkdir(parents=True, exist_ok=True)
    PROGRESS.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)

    q = queue(series or None)
    started = dt.datetime.now()
    n_done = n_skip = n_fail = n_blocked = 0
    streak_fail = streak_blocked = 0

    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"\n=== START {started.isoformat(timespec='seconds')} until={args.until} "
                f"series={series or 'ALL'} queue={len(q)} ===\n")

    for pos, (rid, rel) in enumerate(q, 1):
        now = dt.datetime.now()
        if now >= deadline:
            print(f"STOP reason=deadline at {now.isoformat(timespec='seconds')}", flush=True)
            break
        free_gb = shutil.disk_usage("E:/").free / (1024 ** 3)
        if free_gb < args.min_free_gb:
            print(f"STOP reason=disk free={free_gb:.1f}GB", flush=True)
            break
        if streak_fail >= 3:
            print("STOP reason=3 consecutive failures", flush=True)
            break
        if streak_blocked >= 2:
            print("STOP reason=safe-delete cleanup blocked twice", flush=True)
            break
        if args.max_books and (n_done + n_fail) >= args.max_books:
            print("STOP reason=max_books", flush=True)
            break
        if done(rid):
            n_skip += 1
            continue

        src = SOURCE_ROOT / rel
        try:
            import pypdfium2 as pdfium
            d = pdfium.PdfDocument(str(src))
            npages = len(d)
            d.close()
        except Exception as e:
            n_fail += 1
            streak_fail += 1
            rec = {"id": rid, "rel": rel, "status": "pdf_error", "error": str(e)[:300],
                   "ts": now.isoformat(timespec="seconds")}
            append_progress(rec)
            print(json.dumps(rec, ensure_ascii=False), flush=True)
            continue

        cfg = {"experiment": "overnight_precompute",
               "runs": [{"id": rid, "rel": rel, "tier": "standard",
                         "ocr_mode": "ocr", "format": "zip"}]}
        SINGLE_CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")

        msg = (f"[{pos}/{len(q)}] {rid} ({npages}p) {rel}")
        print(msg, flush=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(msg + "\n")

        mpath = RUNS / rid / "metrics.json"
        met = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else {}
        # 已有有效 zip + middle_json 时只补行级抽取，不重复烧 GPU
        skip_mineru = bool(met.get("zip_ok")) and (RUNS / rid / "unpacked" / "middle_json.json").is_file()
        if skip_mineru:
            rc1, dur1 = 0, "0.0s"
        else:
            rc1, dur1 = run_cmd(
                [str(PY), "-I", str(LAB / "tools" / "run_exp.py"), str(SINGLE_CFG), rid],
                timeout=max(600, 60 + npages * 8),
                log_path=LAB / "logs" / f"{rid}_mineru.log",
            )
            met = json.loads(mpath.read_text(encoding="utf-8")) if mpath.is_file() else {}
        blocked = bool(met.get("cleanup_blocked"))

        info = {}
        rc2, dur2 = -1, "0.0s"
        if rc1 == 0 and met.get("zip_ok"):
            rc2, dur2 = run_cmd(
                [str(PY), "-I", str(LAB / "tools" / "extract_full_ocr_batch.py"),
                 rel, rid, str(EXPOUT / rid)],
                timeout=max(600, 120 + npages * 8),
                log_path=LAB / "logs" / f"{rid}_lines.log",
            )
            if rc2 == 0:
                fp = EXPOUT / rid / "full_ocr.json"
                if fp.is_file():
                    pages_info = json.loads(fp.read_text(encoding="utf-8"))["pages"]
                    info = {"lines": sum(p["line_count"] for p in pages_info),
                            "chars": sum(p["char_count"] for p in pages_info)}

        ok = rc1 == 0 and rc2 == 0 and bool(info) and not blocked
        rec = {
            "id": rid, "rel": rel, "pages": npages, "status": "ok" if ok else "fail",
            "mineru_rc": rc1, "lines_rc": rc2, "cleanup_blocked": blocked,
            "mineru_sec": met.get("elapsed_sec"), "mineru_gpu_peak_mib": met.get("gpu_mem_peak_mib"),
            "lines_sec": float(dur2.rstrip("s")),
            "zip_mb": met.get("zip_mb"),
            "zip_path": met.get("zip_path"),
            "middle_json": str(RUNS / rid / "unpacked" / "middle_json.json"),
            "full_ocr": str(EXPOUT / rid / "full_ocr.json") if info else None,
            **info,
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
        }
        append_progress(rec)
        if ok:
            n_done += 1
            streak_fail = streak_blocked = 0
        else:
            n_fail += 1
            streak_fail += 1
            if blocked:
                streak_blocked += 1
                n_blocked += 1
        print(json.dumps({k: rec[k] for k in
                          ["id", "status", "pages", "lines", "chars", "mineru_sec",
                           "lines_sec", "cleanup_blocked"] if k in rec}, ensure_ascii=False),
              flush=True)

    summary = {"started_at": started.isoformat(timespec="seconds"),
               "ended_at": dt.datetime.now().isoformat(timespec="seconds"),
               "ok": n_done, "skipped": n_skip, "failed": n_fail, "blocked": n_blocked}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("=== END " + json.dumps(summary, ensure_ascii=False) + "\n")
    print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
