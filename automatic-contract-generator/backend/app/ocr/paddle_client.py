"""Starts and supervises the PaddleOCR reading service (paddle_server.py) for the web app.

* Started on first use, in its own process (the separate Python environment it's installed in),
  never inside the web server.
* Checked before each use; restarted if it has exited (idle unload or a crash).
* Before starting it, free memory is checked; if it's too low, Tesseract is used instead.
* The extraction worker talks to it directly with the address and key from `endpoint()`.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
from pathlib import Path

from .. import config

MODEL_FILES = {
    "en": ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"),
    "ar_en": ("PP-OCRv5_server_det", "arabic_PP-OCRv5_mobile_rec"),
}
MIN_FREE_MB = 1500

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_port: int | None = None
_key: str | None = None


def _python() -> str:
    return config.settings.ocr_paddle_python or sys.executable


def _runtime() -> str:
    r = os.environ.get("OCR_PADDLE_RUNTIME", "onnxruntime")
    return r if r in ("onnxruntime", "paddle") else "onnxruntime"


def model_dir(name: str) -> Path:
    return config.settings.ocr_models_dir / "official_models" / (name + ("_onnx" if _runtime() == "onnxruntime" else ""))


def models_present(lang: str = "en") -> bool:
    for name in MODEL_FILES[lang]:
        d = model_dir(name)
        if not d.is_dir() or not any(d.glob("inference.*")):
            return False
    return True


def free_memory_mb() -> int | None:
    """Memory available to new programs, or None if it can't be told on this system."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
        elif sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return int(m.ullAvailPhys // (1024 * 1024))
        elif sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = 16384 if "page size of 16384" in out else 4096
            pages = 0
            for line in out.splitlines():
                if line.split(":")[0] in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
                    pages += int(line.split(":")[1].strip().rstrip("."))
            return pages * page // (1024 * 1024)
    except Exception:
        return None
    return None


def available() -> tuple[bool, str]:
    py = _python()
    if config.settings.ocr_paddle_python and not Path(py).exists():
        return False, "PaddleOCR's Python environment wasn't found (OCR_PADDLE_PYTHON)."
    if not models_present("en"):
        return False, "PaddleOCR's models aren't installed (run scripts/setup-ocr)."
    return True, ""


def _alive() -> bool:
    return _proc is not None and _proc.poll() is None


def stop() -> None:
    global _proc, _port, _key
    with _lock:
        if _alive():
            _proc.kill()
            try:
                _proc.wait(timeout=5)
            except Exception:
                pass
        _proc = _port = _key = None


def endpoint() -> tuple[tuple[str, int], str] | str:
    """Start the service if needed. Returns ((host, port), key-hex), or a short reason why
    PaddleOCR can't be used right now."""
    global _proc, _port, _key
    ok, why = available()
    if not ok:
        return why
    with _lock:
        if _alive() and _port:
            return ("127.0.0.1", _port), _key
        free = free_memory_mb()
        if free is not None and free < MIN_FREE_MB:
            return f"There isn't enough free memory for PaddleOCR right now ({free} MB free; it needs about {MIN_FREE_MB} MB)."
        s = config.settings
        key = secrets.token_hex(32)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "OCR_MODELS_DIR": str(s.ocr_models_dir),
            "OCR_PADDLE_RUNTIME": _runtime(),
            "OCR_IDLE_MINUTES": str(s.ocr_idle_minutes),
            "OCR_PADDLE_KEY": key,
            "OMP_NUM_THREADS": os.environ.get("OCR_THREADS", "4"),
            "PYTHONUTF8": "1",
            "TMPDIR": str(s.tmp_dir),
            "TEMP": str(s.tmp_dir),
            "TMP": str(s.tmp_dir),
        }
        for k in ("SYSTEMROOT", "SystemRoot", "WINDIR", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
                  "OCR_PADDLE_EN_MODELS"):
            if k in os.environ:
                env[k] = os.environ[k]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen([_python(), "-I", str(Path(__file__).with_name("paddle_server.py"))],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env=env, creationflags=flags)
        line = proc.stdout.readline().decode().strip() if proc.stdout else ""
        if not line.isdigit():
            proc.kill()
            return "PaddleOCR couldn't start on this computer."
        _proc, _port, _key = proc, int(line), key
        return ("127.0.0.1", _port), _key
