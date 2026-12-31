"""独立实验工作区公共环境：只复用 E:/F/_runtime，不依赖旧工作区脚本或规则。"""
from __future__ import annotations

import os
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
# 源 PDF 库与运行环境（venv / 模型缓存）默认沿用本机目录，可用环境变量指向各自路径
SOURCE_ROOT = Path(os.environ.get("PAGE_RESTORE_SOURCE", "E:/F/资料库"))
RUNTIME = Path(os.environ.get("PAGE_RESTORE_RUNTIME", "E:/F/_runtime"))
PY = RUNTIME / "mineru-venv" / "Scripts" / "python.exe"
MINERU_CONFIG = LAB / "config" / "mineru.yaml"
RUN_ENTRY = LAB / "tools" / "entry.py"
TMP = RUNTIME / "tmp"


def setup_env() -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    os.environ["MINERU_CONFIG"] = str(MINERU_CONFIG)
    os.environ["TMP"] = str(TMP)
    os.environ["TEMP"] = str(TMP)
    os.environ["UV_CACHE_DIR"] = str(TMP / "uv-cache")
    os.environ["HF_HOME"] = str(RUNTIME / "hf-cache")
    os.environ["MODELSCOPE_CACHE"] = str(RUNTIME / "modelscope-cache")
    os.environ["XDG_CACHE_HOME"] = str(TMP)
    if os.name == "nt":
        site = RUNTIME / "mineru-venv" / "Lib" / "site-packages"
        dirs = sorted({p.parent for p in site.glob("*/*.dll")} | {p.parent for p in site.glob("*/*/*.dll")})
        for d in dirs:
            try:
                os.add_dll_directory(str(d))
            except OSError:
                pass
        path = os.environ.get("PATH", "")
        missing = [str(d) for d in dirs if str(d) not in path]
        if missing:
            os.environ["PATH"] = os.pathsep.join(missing + ([path] if path else []))


def mineru_cmd(pdf: Path, out: Path, pages: str | None = None,
               tier: str = "standard", ocr_mode: str = "ocr",
               fmt: str = "zip", disable_image_analysis: bool = False) -> list[str]:
    cmd = [str(PY), "-I", str(RUN_ENTRY), "mineru-kit", "parse", str(pdf),
           "-o", str(out), "--tier", tier, "--ocr-mode", ocr_mode, "--format", fmt]
    if pages:
        cmd += ["--pages", pages]
    if disable_image_analysis:
        cmd += ["--disable-image-analysis"]
    return cmd
