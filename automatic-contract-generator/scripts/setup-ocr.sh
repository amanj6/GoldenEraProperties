#!/usr/bin/env bash
# Install the reading engines on the computer that hosts the app (Mac or Linux).
#   scripts/setup-ocr.sh                # Tesseract Arabic pack + optional PaddleOCR and its models
#   scripts/setup-ocr.sh --skip-paddle  # Tesseract only
# Needs Tesseract already installed, and the app's environment (.venv) set up.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
exec "$ROOT/.venv/bin/python" -m app.cli setup-ocr "$@"
