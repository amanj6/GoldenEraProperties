"""Start the app: python -m app.run

* listens on the home network (so the phone can connect), port 8765 by default;
  requests from public internet addresses are refused by the app itself, and the
  router never forwards outside traffic to the laptop unless someone sets that up;
* opens the laptop's browser automatically;
* on Windows, asks the system not to go to sleep while the app is running
  (the screen may still turn off).
"""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser

import uvicorn

from . import config


def keep_awake() -> None:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        except Exception:
            pass


def main() -> None:
    config.ensure_dirs()
    host = os.environ.get("GEP_HOST", "0.0.0.0")
    url = f"http://localhost:{config.PORT}"
    print("=" * 60)
    print(" Golden Era Posters is starting…")
    print(f" On this laptop open: {url}")
    print(" Keep this window open while you use the app.")
    print(" To stop the app, close this window.")
    print("=" * 60)
    keep_awake()
    if os.environ.get("GEP_NO_BROWSER") != "1":
        threading.Thread(target=lambda: (time.sleep(1.5), webbrowser.open(url)), daemon=True).start()
    uvicorn.run("app.main:app", host=host, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
