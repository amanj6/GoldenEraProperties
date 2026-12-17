"""Install and check the reading engines on the computer that hosts the app.

    python -m app.cli setup-ocr [--skip-paddle] [--runtime onnxruntime|paddle]
    python -m app.cli check-ocr [--test]

setup-ocr (run once; scripts/setup-ocr.sh and .ps1 call it):
  1. checks free disk space and memory, and stops with a clear message if they're short;
  2. creates a separate Python environment for PaddleOCR (OCR_VENV_DIR, default .ocr-venv)
     and installs the pinned packages from requirements-ocr.txt;
  3. downloads the pinned models once into OCR_MODELS_DIR and verifies their checksums;
  4. adds Tesseract's Arabic language pack (checksum-verified) for "Arabic and English";
  5. runs a short self-test on a synthetic image and prints the settings to put in .env.

Phones and laptops only open the app in a browser: nothing is installed on them. No document
is sent anywhere; the only downloads are the packages and models, from their official hosts.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from .. import config

ROOT = Path(config.BASE_DIR).parent.parent  # the project folder
LOCK = Path(__file__).with_name("paddle_models.lock.json")
REQS = Path(config.BASE_DIR).parent / "requirements-ocr.txt"
NEED_DISK_MB = 1500  # environment ~610 MB + models ~235 MB + room for pip's downloads
NEED_RAM_MB = 4000  # total memory; PaddleOCR itself peaks at ~1.2-1.8 GB per page on our tests
TESS_ARA = {
    "url": "https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/ara.traineddata",
    "sha256": "e3206d3dc87fd50c24a0fb9f01838615911d25168f4e64415244b67d2bb3e729",
    "bytes": 1432056,
}


class SetupError(Exception):
    pass


def venv_dir() -> Path:
    return Path(os.environ.get("OCR_VENV_DIR", str(ROOT / ".ocr-venv")))


def venv_python(v: Path | None = None) -> Path:
    v = v or venv_dir()
    return v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def total_memory_mb() -> int | None:
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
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
            return int(m.ullTotalPhys // (1024 * 1024))
        elif sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout
            return int(out.strip()) // (1024 * 1024)
    except Exception:
        return None
    return None


def _free_disk_mb(p: Path) -> int:
    p = p if p.exists() else next((q for q in p.parents if q.exists()), Path("."))
    return shutil.disk_usage(p).free // (1024 * 1024)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_models(models: Path | None = None) -> list[str]:
    """Problems with the installed model files (empty list: all present and matching)."""
    models = models or config.settings.ocr_models_dir
    lock = json.loads(LOCK.read_text())
    probs = []
    for rel, want in lock["files"].items():
        p = models / rel
        if not p.exists():
            probs.append(f"missing: {rel}")
        elif p.stat().st_size != want["bytes"] or _sha(p) != want["sha256"]:
            probs.append(f"different from the tested file: {rel}")
    return probs


def system_tessdata() -> Path | None:
    tess = shutil.which(config.settings.tesseract_cmd)
    if not tess:
        return None
    out = subprocess.run([tess, "--list-langs"], capture_output=True, text=True, timeout=20)
    first = (out.stdout or out.stderr).splitlines()[:1]
    if first and '"' in first[0]:
        p = Path(first[0].split('"')[1])
        return p if p.is_dir() else None
    return None


def app_tessdata(models: Path | None = None) -> Path:
    return (models or config.settings.ocr_models_dir) / "tessdata"


def _ssl_context():
    """The system's certificates, or the bundle that ships with pip when Python has none
    (common with the python.org installers)."""
    import ssl

    ctx = ssl.create_default_context()
    if ctx.get_ca_certs() or ctx.cert_store_stats().get("x509_ca"):
        return ctx
    for mod in ("certifi", "pip._vendor.certifi"):
        try:
            return ssl.create_default_context(cafile=__import__(mod, fromlist=["where"]).where())
        except Exception:
            continue
    return ctx


def _download(url: str, dest: Path, sha256: str) -> None:
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=120, context=_ssl_context()) as r, open(tmp, "wb") as fh:  # noqa: S310
        shutil.copyfileobj(r, fh)
    if _sha(tmp) != sha256:
        tmp.unlink(missing_ok=True)
        raise SetupError(f"The download from {url} didn't match the expected checksum, so it wasn't used.")
    tmp.replace(dest)


def setup_tesseract_arabic(models: Path) -> str:
    src = system_tessdata()
    if src is None:
        return "Tesseract isn't installed, so its Arabic pack was skipped (install Tesseract first)."
    dst = app_tessdata(models)
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("eng.traineddata", "osd.traineddata"):
        if (src / name).exists() and not (dst / name).exists():
            shutil.copy2(src / name, dst / name)
    ara = dst / "ara.traineddata"
    if not ara.exists() or _sha(ara) != TESS_ARA["sha256"]:
        _download(TESS_ARA["url"], ara, TESS_ARA["sha256"])
    return f"Tesseract Arabic pack installed in {dst}."


def _run(cmd: list[str], quiet: bool = False) -> None:
    print("  $ " + " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], capture_output=quiet, text=True)
    if r.returncode != 0:
        if quiet:
            print("\n".join((r.stdout + r.stderr).splitlines()[-15:]))
        raise SetupError(f"This step failed (exit code {r.returncode}): {' '.join(str(c) for c in cmd[:4])} …")


def self_test(py: Path, models: Path, runtime: str) -> dict:
    """Read a synthetic image with the installed PaddleOCR: time and peak memory."""
    from PIL import Image, ImageDraw, ImageFont

    with tempfile.TemporaryDirectory() as td:
        img = Image.new("RGB", (1400, 400), "white")
        d = ImageDraw.Draw(img)
        try:
            import pymupdf

            font = ImageFont.truetype(__import__("io").BytesIO(pymupdf.Font("notos").buffer), 44)
        except Exception:
            font = ImageFont.load_default()
        d.text((40, 60), "SYNTHETIC TEST 784-1990-0000002-2", fill="black", font=font)
        d.text((40, 200), "Annual Rent AED 85,000", fill="black", font=font)
        p = Path(td) / "t.png"
        img.save(p)
        code = (
            "import json,os,sys,time,resource\n" if os.name != "nt" else "import json,os,sys,time\n"
        ) + (
            "sys.path.insert(0, sys.argv[1])\n"
            "import paddle_server as s\n"
            "t=time.time(); r=s.Reader(sys.argv[2], sys.argv[3], 1600); out=r.read(sys.argv[4],'en'); dt=time.time()-t\n"
            "t=time.time(); r.read(sys.argv[4],'en'); dt2=time.time()-t\n"
        ) + (
            "peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss; peak = peak/1e6 if sys.platform=='darwin' else peak/1e3\n"
            if os.name != "nt" else "peak=None\n"
        ) + "print(json.dumps({'first_s':round(dt,1),'again_s':round(dt2,1),'peak_mb':peak and round(peak),'text':[l['text'] for l in out['lines']]}))\n"
        env = {**os.environ, "PADDLE_PDX_CACHE_HOME": str(models), "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}
        r = subprocess.run([str(py), "-I", "-c", code, str(Path(__file__).parent), str(models), runtime, str(p)],
                           capture_output=True, text=True, env=env, timeout=600)
        if r.returncode != 0:
            raise SetupError("PaddleOCR's self-test didn't run. " + (r.stderr.strip().splitlines() or [""])[-1][:300])
        res = json.loads(r.stdout.strip().splitlines()[-1])
        res["ok"] = "784-1990-0000002-2" in " ".join(res["text"])
        return res


def setup(skip_paddle: bool = False, runtime: str = "onnxruntime") -> int:
    s = config.settings
    models = s.ocr_models_dir
    v = venv_dir()
    print("Golden Era contracts: reading engines setup\n")
    tess = shutil.which(s.tesseract_cmd)
    print(f"- Tesseract: {'found at ' + tess if tess else 'NOT FOUND (install it first; see README)'}")
    ram = total_memory_mb()
    disk = min(_free_disk_mb(models), _free_disk_mb(v))
    print(f"- Memory: {ram or '?'} MB in total; free disk: {disk} MB")
    if not skip_paddle:
        if disk < NEED_DISK_MB:
            raise SetupError(f"Not enough free disk space for PaddleOCR: {disk} MB free, about {NEED_DISK_MB} MB needed. "
                             "Free some space, or run with --skip-paddle to keep using Tesseract only.")
        if ram is not None and ram < NEED_RAM_MB:
            raise SetupError(f"This computer has {ram} MB of memory; PaddleOCR needs about {NEED_RAM_MB} MB in total "
                             "to run alongside the app. Run with --skip-paddle to keep using Tesseract only.")
        print(f"\n1. PaddleOCR environment in {v}")
        if not venv_python(v).exists():
            _run([sys.executable, "-m", "venv", v])
        _run([venv_python(v), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", REQS])
        if runtime == "paddle":
            _run([venv_python(v), "-m", "pip", "install", "--disable-pip-version-check", "-q", "paddlepaddle==3.3.1"])
        print(f"\n2. Models (downloaded once) into {models}")
        models.mkdir(parents=True, exist_ok=True)
        _run([venv_python(v), "-I", Path(__file__).with_name("fetch_models.py"), models, runtime], quiet=True)
        if runtime == "onnxruntime":
            probs = verify_models(models)
            if probs:
                raise SetupError("The downloaded models don't match the tested versions:\n  " + "\n  ".join(probs))
            print("  Models verified against the tested checksums.")
    print("\n3. Tesseract Arabic language pack")
    try:
        print("  " + setup_tesseract_arabic(models))
    except Exception as exc:
        print(f"  Skipped: {exc}")
    if not skip_paddle:
        print("\n4. Self-test (synthetic image)")
        t = self_test(venv_python(v), models, runtime)
        print(f"  First read {t['first_s']} s (includes loading the models), again {t['again_s']} s, "
              f"peak memory {t['peak_mb'] or '?'} MB: {'OK' if t['ok'] else 'TEXT NOT READ CORRECTLY'}")
        if not t["ok"]:
            raise SetupError("PaddleOCR ran but didn't read the test text correctly. Keep using Tesseract.")
    print("\nDone. Add these lines to the .env file, then restart the app:\n")
    if not skip_paddle:
        print("OCR_PADDLE_ENABLED=true")
        print(f"OCR_PADDLE_PYTHON={venv_python(v)}")
        if runtime != "onnxruntime":
            print(f"OCR_PADDLE_RUNTIME={runtime}")
    print(f"OCR_MODELS_DIR={models}")
    print("OCR_DEFAULT_ENGINE=tesseract   # change to paddle only if you decide to, after the comparison")
    return 0


def photo_formats() -> str:
    """Which photo decoders this install has (JPEG/PNG always; AVIF, WebP and HEIC need decoders)."""
    from PIL import features

    from .extract import heic_supported

    have = {"AVIF": features.check("avif"), "WebP": features.check("webp"), "HEIC/HEIF": heic_supported()}
    return "JPEG, PNG, " + ", ".join(f"{k} {'yes' if v else 'NO'}" for k, v in have.items())


def check(run_test: bool = False) -> int:
    s = config.settings
    ok = True
    tess = shutil.which(s.tesseract_cmd)
    print(f"Tesseract: {'OK, ' + tess if tess else 'not found'}")
    td = app_tessdata()
    print(f"Tesseract Arabic pack: {'installed' if (td / 'ara.traineddata').exists() else 'not installed'}")
    py = Path(s.ocr_paddle_python) if s.ocr_paddle_python else venv_python()
    print(f"PaddleOCR switched on: {'yes' if s.ocr_paddle_enabled else 'no'} (OCR_PADDLE_ENABLED)")
    print(f"PaddleOCR environment: {'OK, ' + str(py) if py.exists() else 'not installed'}")
    probs = verify_models()
    size = sum(f.stat().st_size for f in s.ocr_models_dir.rglob("*") if f.is_file()) if s.ocr_models_dir.exists() else 0
    print(f"PaddleOCR models: {'OK, verified' if not probs else '; '.join(probs[:3])} ({size // (1024 * 1024)} MB in {s.ocr_models_dir})")
    print(f"Default engine: {s.ocr_default_engine}")
    print(f"Photo formats: {photo_formats()}")
    from .paddle_client import free_memory_mb

    print(f"Free memory now: {free_memory_mb() or '?'} MB; total {total_memory_mb() or '?'} MB")
    if s.ocr_paddle_enabled and (probs or not py.exists()):
        ok = False
    if run_test and py.exists() and not probs:
        t = self_test(py, s.ocr_models_dir, os.environ.get("OCR_PADDLE_RUNTIME", "onnxruntime"))
        print(f"Self-test: first {t['first_s']} s, again {t['again_s']} s, peak {t['peak_mb'] or '?'} MB, "
              f"{'read correctly' if t['ok'] else 'NOT read correctly'}")
        ok = ok and t["ok"]
    return 0 if ok else 1

