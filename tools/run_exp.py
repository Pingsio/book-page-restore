"""独立 MinerU 实验执行器：跑指定页集，采集耗时/GPU/CPU/输出，解压 zip 留档。"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import LAB, PY, SOURCE_ROOT, mineru_cmd, setup_env  # noqa: E402


def gpu_sample() -> tuple[float, float]:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu",
             "--format=csv,nounits,noheader"], text=True, timeout=3).strip()
        vals = [float(x.strip()) for x in out.split(",")[:2]]
        return vals[0], vals[1]
    except Exception:
        return -1.0, -1.0


class Monitor:
    def __init__(self) -> None:
        self.stop = threading.Event()
        self.mem: list[float] = []
        self.util: list[float] = []
        self.cpu: list[float] = []
        self.rss: list[float] = []
        self.thread: threading.Thread | None = None

    def start(self, proc: subprocess.Popen) -> None:
        self.thread = threading.Thread(target=self._loop, args=(proc,), daemon=True)
        self.thread.start()

    def _loop(self, proc: subprocess.Popen) -> None:
        while not self.stop.is_set() and proc.poll() is None:
            m, u = gpu_sample()
            if m >= 0:
                self.mem.append(m)
                self.util.append(u)
            try:
                p = psutil.Process(proc.pid)
                children = p.children(recursive=True)
                procs = [p] + children
                self.cpu.append(sum(x.cpu_percent(interval=None) for x in procs))
                self.rss.append(sum(x.memory_info().rss for x in procs) / (1024 ** 2))
            except Exception:
                pass
            time.sleep(0.5)

    def finish(self) -> dict:
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
        return {
            "gpu_mem_peak_mib": round(max(self.mem), 1) if self.mem else -1,
            "gpu_mem_avg_mib": round(sum(self.mem) / len(self.mem), 1) if self.mem else -1,
            "gpu_util_avg_pct": round(sum(self.util) / len(self.util), 1) if self.util else -1,
            "host_cpu_avg_pct": round(sum(self.cpu) / len(self.cpu), 1) if self.cpu else -1,
            "host_rss_peak_mib": round(max(self.rss), 1) if self.rss else -1,
            "samples": len(self.mem),
        }


def parse_pages(s: str) -> list[int]:
    out: list[int] = []
    for part in s.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        elif part:
            out.append(int(part))
    return out


def run_one(cfg: dict) -> dict:
    rid = cfg["id"]
    src = SOURCE_ROOT / cfg["rel"]
    if not src.is_file():
        raise SystemExit(f"source missing: {src}")
    setup_env()
    out = LAB / "runs" / rid
    out.mkdir(parents=True, exist_ok=True)
    log = LAB / "logs" / f"{rid}.log"
    cmd = mineru_cmd(
        src, out / "raw", pages=cfg.get("pages"),
        tier=cfg.get("tier", "standard"), ocr_mode=cfg.get("ocr_mode", "ocr"),
        fmt=cfg.get("format", "zip"),
        disable_image_analysis=cfg.get("disable_image_analysis", False),
    )
    t0 = dt.datetime.now(dt.timezone.utc)
    ts = time.perf_counter()
    with open(log, "w", encoding="utf-8") as f:
        f.write("CMD: " + " ".join(cmd) + "\n")
        f.flush()
        proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT)
        mon = Monitor()
        mon.start(proc)
        rc = proc.wait()
        stats = mon.finish()
    sec = time.perf_counter() - ts
    log_txt = log.read_text(encoding="utf-8", errors="replace")
    zips = sorted((out / "raw").glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True) if (out / "raw").is_dir() else []
    zip_ok = bool(zips) and zipfile.is_zipfile(zips[0])
    cleanup_blocked = (rc != 0 and "[safe-delete]" in log_txt and "model_list infer finished" in log_txt and zip_ok)
    unpacked = out / "unpacked"
    files = []
    if zip_ok:
        unpacked.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zips[0]) as zf:
            zf.extractall(unpacked)
            files = zf.namelist()
    pages_list = parse_pages(cfg["pages"]) if cfg.get("pages") else []
    rec = {
        "id": rid,
        "source_rel": cfg["rel"],
        "source_pages": pages_list,
        "n_pages": len(pages_list),
        "tier": cfg.get("tier", "standard"),
        "ocr_mode": cfg.get("ocr_mode", "ocr"),
        "disable_image_analysis": cfg.get("disable_image_analysis", False),
        "started_at": t0.isoformat(),
        "elapsed_sec": round(sec, 2),
        "sec_per_page": round(sec / len(pages_list), 2) if pages_list else None,
        "engine_exit_code": rc,
        "cleanup_blocked": cleanup_blocked,
        "zip_ok": zip_ok,
        "zip_path": str(zips[0]) if zips else None,
        "zip_mb": round(zips[0].stat().st_size / (1024 ** 2), 2) if zips else None,
        "zip_entries": len(files),
        "log": str(log),
        **stats,
    }
    (out / "metrics.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: rec[k] for k in
                      ["id", "n_pages", "elapsed_sec", "sec_per_page", "engine_exit_code",
                       "cleanup_blocked", "zip_ok", "zip_mb", "gpu_mem_peak_mib",
                       "gpu_util_avg_pct", "host_rss_peak_mib"]}, ensure_ascii=False), flush=True)
    if not zip_ok:
        print("LOG_TAIL:\n" + log_txt[-1500:], flush=True)
    return rec


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("usage: run_exp.py <config.json> [run_id ...]")
    cfg_path = Path(sys.argv[1])
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    only = set(sys.argv[2:])
    results = []
    for r in cfg["runs"]:
        if only and r["id"] not in only:
            continue
        results.append(run_one(r))
    print("DONE", len(results))
    return 0 if all(r["zip_ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
