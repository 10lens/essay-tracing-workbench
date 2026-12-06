# -*- coding: utf-8 -*-
"""Windows EXE build helper. Kept in Python to avoid CMD Unicode parsing issues."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv_build"
VENV_PY = VENV_DIR / "Scripts" / "python.exe"
ENGLISH_TEMPLATE = ROOT / "answer_template.pdf"
CHINESE_TEMPLATE = ROOT / "答题卡模板.pdf"


def run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    # Avoid a globally configured Python path contaminating the isolated build.
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(args, cwd=ROOT, env=env, check=check)


def valid_python(exe: Path) -> bool:
    if not exe.is_file():
        return False
    result = subprocess.run(
        [str(exe), "-c", "import sys, encodings; print(sys.version)"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def prepare_venv() -> None:
    print("[1/5] Checking isolated build environment...", flush=True)
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11 or newer is required to build this application.")
    if valid_python(VENV_PY):
        return
    if VENV_DIR.exists():
        print("Removing an incomplete or invalid .venv_build...", flush=True)
        shutil.rmtree(VENV_DIR, ignore_errors=True)
    venv.EnvBuilder(with_pip=True, clear=False).create(VENV_DIR)
    if not valid_python(VENV_PY):
        raise RuntimeError("Could not create a working Python virtual environment.")


def install_dependencies() -> None:
    print("[2/5] Installing build dependencies...", flush=True)
    base = [str(VENV_PY), "-m", "pip", "install", "--disable-pip-version-check",
            "--retries", "2", "--timeout", "20"]
    packages = ["-r", str(ROOT / "requirements.txt"),
                "PyInstaller>=6.10,<7", "pyinstaller-hooks-contrib>=2025.0"]
    primary = base + ["--index-url", "https://pypi.org/simple"] + packages
    result = run(primary, check=False)
    if result.returncode == 0:
        return
    print("PyPI failed; retrying with the Aliyun mirror...", flush=True)
    mirror = base + ["--index-url", "https://mirrors.aliyun.com/pypi/simple/"] + packages
    result = run(mirror, check=False)
    if result.returncode != 0:
        raise RuntimeError("Dependency installation failed. Check Internet access and retry.")


def prepare_template() -> None:
    print("[3/5] Checking source files and normalizing the template filename...", flush=True)
    if not (ROOT / "app.py").is_file() or not (ROOT / "requirements.txt").is_file():
        raise RuntimeError("app.py or requirements.txt is missing. Extract the complete project ZIP.")
    if CHINESE_TEMPLATE.is_file():
        shutil.copy2(CHINESE_TEMPLATE, ENGLISH_TEMPLATE)
    elif not ENGLISH_TEMPLATE.is_file():
        raise RuntimeError("Template PDF not found. Keep the template PDF in the project folder.")
    result = run([str(VENV_PY), "-c",
                  "import fitz, PIL, PyInstaller; print('PyMuPDF', fitz.VersionBind); "
                  "print('Pillow', PIL.__version__); print('PyInstaller', PyInstaller.__version__)"] , check=False)
    if result.returncode != 0:
        raise RuntimeError("Dependency verification failed.")
    result = run([str(VENV_PY), "-m", "py_compile", "app.py", "build_exe.py"], check=False)
    if result.returncode != 0:
        raise RuntimeError("Python source syntax verification failed.")


def build_exe() -> Path:
    print("[4/5] Building the one-file Windows application...", flush=True)
    data_arg = "answer_template.pdf;."
    command = [
        str(VENV_PY), "-m", "PyInstaller", "--clean", "--noconfirm",
        "--onefile", "--windowed", "--name", "EssayTracingTool",
        "--add-data", data_arg,
        "--collect-all", "pymupdf",
        "--collect-all", "PIL",
        "--hidden-import", "fitz",
        "app.py",
    ]
    result = run(command, check=False)
    if result.returncode != 0:
        raise RuntimeError("PyInstaller failed. Review the build output above.")
    source = ROOT / "dist" / "EssayTracingTool.exe"
    target = ROOT / "dist" / "作文描摹工具.exe"
    print("[5/5] Checking and naming the executable...", flush=True)
    if not source.is_file() or source.stat().st_size < 1_000_000:
        raise RuntimeError("The generated EXE is missing or unexpectedly small.")
    if target.exists():
        target.unlink()
    source.rename(target)
    return target


def main() -> int:
    os.chdir(ROOT)
    try:
        prepare_venv()
        install_dependencies()
        prepare_template()
        executable = build_exe()
        size_mb = executable.stat().st_size / (1024 * 1024)
        print("\nBUILD SUCCEEDED.", flush=True)
        print(f"EXE: {executable}", flush=True)
        print(f"Size: {size_mb:.1f} MiB", flush=True)
        print("The PDF template is bundled; Python is not needed on the target PC.", flush=True)
        return 0
    except Exception as exc:
        print(f"\nBUILD FAILED: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
