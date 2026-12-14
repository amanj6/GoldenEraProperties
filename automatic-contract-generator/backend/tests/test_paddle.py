"""The optional PaddleOCR engine, end to end through the app. Synthetic documents only.

Skipped unless PaddleOCR is installed: set OCR_TEST_PADDLE_PYTHON (its environment's Python)
and OCR_TEST_MODELS_DIR (the downloaded models), as scripts/setup-ocr prints them.
"""
import os

import pytest
from conftest import new_draft
from test_ocr import synthetic_id_card, upload
from test_scan import phone_photo

PY = os.environ.get("OCR_TEST_PADDLE_PYTHON", "")
MODELS = os.environ.get("OCR_TEST_MODELS_DIR", "")
pytestmark = pytest.mark.skipif(not (PY and MODELS), reason="PaddleOCR isn't installed for tests")


@pytest.fixture()
def paddle_env(app_env, monkeypatch):
    from app import config
    from app.ocr import paddle_client

    monkeypatch.setenv("OCR_PADDLE_ENABLED", "true")
    monkeypatch.setenv("OCR_PADDLE_PYTHON", PY)
    monkeypatch.setenv("OCR_MODELS_DIR", MODELS)
    monkeypatch.setenv("OCR_DEFAULT_ENGINE", "paddle")
    config.reload_settings()
    yield
    paddle_client.stop()


def test_paddle_reads_an_id_photo_into_the_right_fields(make_client, paddle_env):
    c = make_client()
    d = new_draft(c)
    r = upload(c, d, [("id.jpg", synthetic_id_card(), "image/jpeg")], "emirates_id", "tenant")
    assert r.status_code == 200, r.text
    res = r.json()["results"][0]
    assert res["status"] == "done" and res["engine"] == "paddle", res
    vals = {s["field"]: s["value"] for s in r.json()["draft"]["data"]["suggestions"]}
    assert vals.get("tenant_eid") == "784-1990-0000002-2"
    assert vals.get("tenant_name") == "Sample Q Tenantson"
    assert not [k for k in vals if not k.startswith("tenant_")]


def test_paddle_edited_photo_and_fallback(make_client, paddle_env, monkeypatch):
    from app import config

    c = make_client()
    d = new_draft(c)
    up = c.post(f"/api/drafts/{d['id']}/scans", files=[("file", ("p.jpg", phone_photo(), "image/jpeg"))], json=None).json()
    edit = {"corners": up["corners"], "rotate": 0, "tilt": 0, "enhance": "gentle"}
    body = {"doc_type": "emirates_id", "role": "tenant", "language": "en", "edit": edit}
    r = c.post(f"/api/drafts/{d['id']}/scans/{up['hold_id']}/read", json=body)
    assert r.status_code == 200 and r.json()["result"]["engine"] == "paddle", r.text
    # Models missing: Tesseract reads it instead, and says why.
    monkeypatch.setenv("OCR_MODELS_DIR", str(config.settings.data_dir / "nothing-here"))
    config.reload_settings()
    r = c.post(f"/api/drafts/{d['id']}/scans/{up['hold_id']}/read", json={**body, "retry_of": r.json()["result"]["id"]})
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["engine"] == "tesseract" and "models aren't installed" in res["engine_note"]
