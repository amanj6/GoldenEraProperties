"""PaddleOCR reading service: one long-lived process, run with the Python of the separate
environment PaddleOCR is installed in (scripts/setup-ocr). Standalone: imports nothing from
the app, so it runs in that environment as a plain script.

* Listens on 127.0.0.1 only, on a random port, and accepts only clients that know the random
  key it was started with (multiprocessing.connection's HMAC handshake). Messages are JSON
  bytes, never pickles.
* Models are loaded from the local folder given at start (downloaded once at setup); it never
  downloads anything itself.
* Only one language's models are loaded at a time. After OCR_IDLE_MINUTES without work the
  process exits and frees its memory; the app starts it again when needed.
* Never prints or logs document text. The first stdout line is the port; nothing else is
  written there.

Request:  {"image": "<path to a PNG in the app's private temp folder>", "lang": "en" | "ar_en"}
Reply:    {"lines": [...], "words": [[x0, y0, x1, y1, text, conf], ...], "size": [w, h]}
          or {"error": "<type name>"}
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from multiprocessing.connection import Listener

MODELS = {
    "en": ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"),
    "ar_en": ("PP-OCRv5_server_det", "arabic_PP-OCRv5_mobile_rec"),
}
if os.environ.get("OCR_PADDLE_EN_MODELS"):  # benchmark only: e.g. the Small models as a reference
    MODELS["en"] = tuple(os.environ["OCR_PADDLE_EN_MODELS"].split(","))[:2]


def model_dir(root: str, name: str, runtime: str) -> str:
    return os.path.join(root, "official_models", name + ("_onnx" if runtime == "onnxruntime" else ""))


class Reader:
    def __init__(self, root: str, runtime: str, limit: int):
        self.root, self.runtime, self.limit = root, runtime, limit
        self.lang = None
        self.ocr = None

    def load(self, lang: str):
        if self.lang == lang and self.ocr is not None:
            return self.ocr
        self.ocr = None  # free the other language's models first
        import gc

        gc.collect()
        from paddleocr import PaddleOCR

        det, rec = MODELS[lang]
        kw = dict(
            use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
            text_detection_model_name=det, text_recognition_model_name=rec,
            text_detection_model_dir=model_dir(self.root, det, self.runtime),
            text_recognition_model_dir=model_dir(self.root, rec, self.runtime),
            text_det_limit_side_len=self.limit, text_det_limit_type="max", return_word_box=True,
        )
        if self.runtime != "paddle":
            kw["engine"] = self.runtime
        self.ocr = PaddleOCR(**kw)
        self.lang = lang
        return self.ocr

    def read(self, path: str, lang: str) -> dict:
        from PIL import Image

        with Image.open(path) as im:
            size = [im.width, im.height]
        res = self.load(lang).predict(path)[0]
        lines, words = [], []
        texts, scores = res["rec_texts"], res["rec_scores"]
        word_texts = res.get("text_word") or [[] for _ in texts]
        word_regions = res.get("text_word_region") or [[] for _ in texts]
        polys = res["rec_polys"]
        for i, (t, s) in enumerate(zip(texts, scores)):
            s = float(s)
            lines.append({"text": str(t), "conf": round(s, 3)})
            ws, rs = word_texts[i] if i < len(word_texts) else [], word_regions[i] if i < len(word_regions) else []
            if ws and len(ws) == len(rs):
                # Join pieces into words split at spaces (the model returns spaces as their own pieces).
                cur, box = "", None
                for piece, reg in list(zip(ws, rs)) + [(" ", None)]:
                    if piece.strip() == "" or reg is None:
                        if cur.strip():
                            words.append([*box, cur.strip(), round(s, 3)])
                        cur, box = "", None
                        continue
                    xs = [p[0] for p in reg]
                    ys = [p[1] for p in reg]
                    b = [min(xs), min(ys), max(xs), max(ys)]
                    box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
                    cur += piece
            else:
                xs = [float(p[0]) for p in polys[i]]
                ys = [float(p[1]) for p in polys[i]]
                words.append([min(xs), min(ys), max(xs), max(ys), str(t), round(s, 3)])
        words = [[round(float(v), 1) if j < 4 else v for j, v in enumerate(w)] for w in words]
        return {"lines": lines, "words": words, "size": size}


def main() -> None:
    root = os.environ["OCR_MODELS_DIR"]
    runtime = os.environ.get("OCR_PADDLE_RUNTIME", "onnxruntime")
    idle = float(os.environ.get("OCR_IDLE_MINUTES", "10")) * 60
    limit = int(os.environ.get("OCR_PADDLE_LIMIT", "1600"))
    key = bytes.fromhex(os.environ.pop("OCR_PADDLE_KEY"))
    os.environ["PADDLE_PDX_CACHE_HOME"] = root
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    reader = Reader(root, runtime, limit)
    last = [time.time()]
    busy = [False]

    def watchdog():
        while True:
            time.sleep(5)
            if not busy[0] and time.time() - last[0] > idle:
                os._exit(0)  # idle: free the memory

    threading.Thread(target=watchdog, daemon=True).start()
    with Listener(("127.0.0.1", 0), authkey=key) as listener:
        sys.stdout.write(f"{listener.address[1]}\n")
        sys.stdout.flush()
        while True:
            try:
                conn = listener.accept()
            except Exception:  # failed handshake (wrong key): ignore
                continue
            with conn:
                try:
                    req = json.loads(conn.recv_bytes(1_000_000))
                    busy[0] = True
                    if req.get("ping"):
                        out = {"ok": True, "lang": reader.lang}
                    elif req.get("warm") in MODELS:
                        reader.load(req["warm"])
                        out = {"ok": True}
                    else:
                        lang = req.get("lang") if req.get("lang") in MODELS else "en"
                        out = reader.read(str(req["image"]), lang)
                except Exception as exc:  # type only: never echo content
                    out = {"error": type(exc).__name__}
                finally:
                    busy[0] = False
                    last[0] = time.time()
                try:
                    conn.send_bytes(json.dumps(out).encode())
                except Exception:
                    pass


if __name__ == "__main__":
    main()
