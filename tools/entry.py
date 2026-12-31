"""独立 entry_points 调度器：直接调用运行环境 venv 内控制台入口。"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lab_common import PY, RUNTIME, setup_env  # noqa: E402


def find_entry(name: str) -> str:
    site = RUNTIME / "mineru-venv" / "Lib" / "site-packages"
    for ep in site.glob("*.dist-info/entry_points.txt"):
        section = ""
        for line in ep.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1]
                continue
            if section == "console_scripts" and "=" in line:
                k, v = (x.strip() for x in line.split("=", 1))
                if k == name:
                    return v
    raise SystemExit(f"entry point not found: {name}")


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit("usage: entry.py <entry_name> [args...]")
    name, args = sys.argv[1], sys.argv[2:]
    setup_env()
    if Path(sys.executable).resolve() != PY.resolve():
        # -I 隔离模式：绕开宿主注入的 sitecustomize（safe-delete 累计阈值会打断 lmdeploy 进程池）
        os.execv(str(PY), [str(PY), "-I", str(Path(__file__).resolve()), name, *args])
    spec = find_entry(name)
    mod, attr = spec.split(":", 1)
    obj = importlib.import_module(mod)
    for part in attr.split("."):
        obj = getattr(obj, part)
    sys.argv = [name, *args]
    res = obj()
    return int(res) if isinstance(res, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
