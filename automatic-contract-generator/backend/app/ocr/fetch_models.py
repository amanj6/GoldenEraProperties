"""Download the pinned PaddleOCR models once, at setup. Run with the OCR environment's Python:

    <ocr-python> -I fetch_models.py <models-folder> [onnxruntime|paddle]

Standalone (imports nothing from the app). Downloads from PaddleOCR's official model host into
<models-folder>/official_models, then the app only ever loads them from there.
"""
from __future__ import annotations

import os
import sys

MODELS = {
    "en": ("PP-OCRv6_medium_det", "PP-OCRv6_medium_rec"),
    "ar_en": ("PP-OCRv5_server_det", "arabic_PP-OCRv5_mobile_rec"),
}


def main() -> int:
    root = os.path.abspath(sys.argv[1])
    runtime = sys.argv[2] if len(sys.argv) > 2 else "onnxruntime"
    os.makedirs(root, exist_ok=True)
    os.environ["PADDLE_PDX_CACHE_HOME"] = root
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "huggingface")
    from paddleocr import PaddleOCR

    for lang, (det, rec) in MODELS.items():
        kw = dict(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
                  text_detection_model_name=det, text_recognition_model_name=rec)
        if runtime != "paddle":
            kw["engine"] = runtime
        print(f"Downloading {lang}: {det}, {rec}", flush=True)
        PaddleOCR(**kw)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
