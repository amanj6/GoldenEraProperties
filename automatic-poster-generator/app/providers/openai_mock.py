"""Milestone 1A: a synthetic stand-in for the OpenAI endpoints the trial uses, served through
``httpx.MockTransport``. No network, no key, no cost. Used by the tests and by
``scripts/openai_trial.py --mock`` (isolated folders only).

Behaviour can be scripted per custom_id or per call so that every recovery path can be shown:
out-of-order lines, expiry and cancellation, a corrupt picture, missing usage, timeouts, spend-limit
refusals, refusals while retrieving, and lost batch ids.
"""
from __future__ import annotations

import base64
import io
import json
import uuid
from pathlib import Path

import httpx
from PIL import Image

TEXT_TOKENS = 60          # synthetic usage figures
IMAGE_IN_TOKENS = 1_500
OUTPUT_TOKENS = 4_160
STANDARD = "__standard__"   # the custom_id used to script a standard (non-Batch) request


def png_b64(color=(40, 70, 110), size=(1024, 1280)) -> str:
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


def color_for(cid: str | None) -> tuple[int, int, int]:
    """A distinct synthetic colour per custom_id, so tests can see which line became which result."""
    import hashlib
    h = hashlib.sha256(str(cid).encode()).digest()
    return (h[0], h[1], h[2])


def _font(size: int):
    from .. import config
    from PIL import ImageFont
    files = sorted(config.FONT_DIR.glob("*.ttf"))
    return ImageFont.truetype(str(files[0]), size) if files else ImageFont.load_default()


def stand_in_picture(body: dict) -> str:
    """Milestone 2C: a drawn stand-in for artwork, a scene or a cleaned area. NOT made by AI, and no sign of what AI would
    make. Artwork and scenes say so on the picture; a cleaned area is a plain repeat of the pattern beside it."""
    import hashlib
    import math
    from PIL import ImageChops, ImageDraw, ImageStat
    if body.get("images"):
        im = Image.open(io.BytesIO(base64.b64decode(body["images"][0]["image_url"].split(",", 1)[1]))).convert("RGB")
        flat = ImageChops.difference(im, Image.new("RGB", im.size, (127, 127, 127))).convert("L", (1, 1, 1, 0))
        grey = Image.eval(flat, lambda v: 0 if v else 255)
        cx, cy = im.width // 2, im.height // 2
        x0, x1, y0, y1 = cx, cx, cy, cy
        while x0 > 0 and grey.getpixel((x0 - 1, cy)):
            x0 -= 1
        while x1 < im.width - 1 and grey.getpixel((x1 + 1, cy)):
            x1 += 1
        while y0 > 0 and grey.getpixel((cx, y0 - 1)):
            y0 -= 1
        while y1 < im.height - 1 and grey.getpixel((cx, y1 + 1)):
            y1 += 1
        h = y1 - y0 + 1
        near = y0 - 8                                          # past the soft edge of the hidden area
        top = near - 1
        while top > max(0, y0 - h) and not grey.getpixel((cx, top - 1)):       # only real pattern, never another hidden part
            top -= 1
        above = im.crop((x0, top + 4, x1 + 1, near))
        y = y0
        while y <= y1:                                         # repeat what is beside it, downwards
            im.paste(above.crop((0, 0, above.width, min(above.height, y1 + 1 - y))), (x0, y))
            y += max(1, above.height)
        ImageDraw.Draw(im).rectangle([0, 0, 40, 40], fill=(255, 0, 0))       # a change outside the area, which must never be used
        return _b64(im)
    prompt = str(body.get("prompt"))
    seed = hashlib.sha256(prompt.encode()).digest()
    pairs = {"navy": ((14, 27, 51), (201, 162, 75)), "burgundy": ((86, 25, 35), (213, 173, 92)), "slate": ((50, 60, 70), (207, 164, 76)),
             "sand": ((233, 221, 201), (158, 122, 47)), "ivory": ((246, 241, 231), (169, 130, 53))}
    base, gold = next((v for k, v in pairs.items() if k in prompt), ((23, 23, 26), (205, 165, 78)))
    im = Image.new("RGB", (1024, 1280), base)
    d = ImageDraw.Draw(im)
    if "Abstract" in prompt:
        step = 40 + seed[0] % 40
        for i in range(-1280, 2304, step):
            d.line([(i, 0), (i + 640 + seed[1], 1280)], fill=gold, width=2)
            d.line([(i + 640 + seed[2], 0), (i, 1280)], fill=gold, width=1)
    else:
        for y in range(1280):
            t = y / 1280
            d.line([(0, y), (1024, y)], fill=tuple(int(a + (b - a) * (0.2 + 0.6 * t)) for a, b in zip(base, (240, 200, 160))))
        d.ellipse([360, 420, 664, 724], fill=(250, 225, 180))
        d.rectangle([0, 900, 1024, 1280], fill=tuple(max(0, c - 10) for c in base))
        for i in range(12):
            d.line([(0, 930 + i * 28), (1024, 930 + i * 28 + int(12 * math.sin(i)))], fill=(200, 170, 130), width=2)
    f = _font(54)
    for y in (180, 1060):
        d.text((512, y), "STAND-IN, NOT AI", font=f, fill=tuple(int(v) for v in ImageStat.Stat(im).mean) if "Abstract" in prompt else (120, 30, 30), anchor="mm",
               stroke_width=3, stroke_fill=gold)
    return _b64(im)


def _b64(im: Image.Image) -> str:
    b = io.BytesIO()
    im.save(b, "PNG")
    return base64.b64encode(b.getvalue()).decode()


class FakeOpenAI:
    def __init__(self, state_path: Path | None = None):
        self.state_path = state_path
        self.files: dict[str, bytes] = {}
        self.batches: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        # scripted behaviour
        self.reverse_order = True            # output lines never in input order
        self.expire: set[str] = set()        # custom_ids left unfinished when a batch expires/cancels
        self.corrupt: set[str] = set()       # billed, but the picture cannot be decoded
        self.no_usage: set[str] = set()      # completed line without usage
        self.drop: set[str] = set()          # in neither output nor error file
        self.fail_next: dict[str, list] = {}  # "METHOD path-prefix" -> [status|"timeout", ...]
        self.lose_answer: set[str] = set()    # "METHOD path": done on the server, then the answer is lost
        self.line_errors: dict[str, str] = {}  # custom_id -> error code put in the batch error file
        self.image_usage: dict | None = None  # replaces the usage of every picture answer
        self.text_usage: dict | None = None   # replaces the usage of the copy answer
        self.output_tokens = OUTPUT_TOKENS
        self.copy_output: dict | None = None
        self.count_tokens: int = 6_000        # what counting a flyer request answers (synthetic)
        self.response_extra: dict = {}        # replaces fields of a Responses answer (status, model, service_tier...)
        self.draw = None                      # 2C: draws the picture for a request (stand_in_picture)
        self.sent: list[dict] = []            # bodies of flyer, copy and picture requests, as they arrived
        self._load()

    # ---- persistence (only for the command-line mock demo)
    def _load(self):
        if self.state_path and self.state_path.exists():
            s = json.loads(self.state_path.read_text("utf-8"))
            self.files = {k: base64.b64decode(v) for k, v in s["files"].items()}
            self.batches = s["batches"]

    def _save(self):
        if self.state_path:
            self.state_path.write_text(json.dumps({"files": {k: base64.b64encode(v).decode() for k, v in self.files.items()},
                                                   "batches": self.batches}), "utf-8")

    # ---- helpers for tests
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def fail(self, key: str, *outcomes) -> None:
        self.fail_next.setdefault(key, []).extend(outcomes)

    def finish(self, batch_id: str, status: str = "completed") -> None:
        """Run the batch: every line completes, except those listed in `expire` when the batch
        expires or is cancelled."""
        b = self.batches[batch_id]
        lines = [json.loads(x) for x in self.files[b["input_file_id"]].decode().splitlines() if x.strip()]
        out, err = [], []
        for ln in lines:
            cid = ln["custom_id"]
            if cid in self.drop:
                continue
            if cid in self.line_errors:
                err.append({"id": "req_" + uuid.uuid4().hex[:8], "custom_id": cid, "response": None,
                            "error": {"code": self.line_errors[cid], "message": "synthetic line error"}})
                continue
            if status in ("expired", "cancelled") and cid in self.expire:
                err.append({"id": "req_" + uuid.uuid4().hex[:8], "custom_id": cid, "response": None,
                            "error": {"code": "batch_expired" if status == "expired" else "batch_cancelled",
                                      "message": "not run"}})
                continue
            out.append({"id": "req_" + uuid.uuid4().hex[:8], "custom_id": cid,
                        "response": {"status_code": 200, "body": self._image_body(ln["url"], ln["body"], cid)},
                        "error": None})
        if self.reverse_order:
            out.reverse()
        if out:
            fid = "file-out-" + uuid.uuid4().hex[:8]
            self.files[fid] = ("\n".join(json.dumps(x) for x in out) + "\n").encode()
            b["output_file_id"] = fid
        if err:
            fid = "file-err-" + uuid.uuid4().hex[:8]
            self.files[fid] = ("\n".join(json.dumps(x) for x in err) + "\n").encode()
            b["error_file_id"] = fid
        b["status"] = status
        b["request_counts"] = {"total": len(lines), "completed": len(out), "failed": len(err)}
        self._save()

    def _usage(self, url: str, body: dict) -> dict:
        img = IMAGE_IN_TOKENS * len(body.get("images") or []) if url.endswith("/edits") else 0
        return {"input_tokens": TEXT_TOKENS + img, "output_tokens": self.output_tokens,
                "total_tokens": TEXT_TOKENS + img + self.output_tokens,
                "input_tokens_details": {"text_tokens": TEXT_TOKENS, "image_tokens": img}}

    def _image_body(self, url: str, body: dict, cid: str | None) -> dict:
        data = "bm90IGEgcGljdHVyZQ==" if cid in self.corrupt else self.draw(body) if self.draw else png_b64(color_for(cid))
        out = {"created": 1, "data": [{"b64_json": data}]}
        if cid not in self.no_usage:
            out["usage"] = self.image_usage if self.image_usage is not None else self._usage(url, body)
        return out

    # ---- the fake HTTP API
    def handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append((method, str(request.url)))
        if request.url.host != "api.openai.com":
            raise AssertionError(f"Unexpected host {request.url.host}")
        for key, outcomes in self.fail_next.items():
            km, kp = key.split(" ", 1)
            if km == method and path.startswith(kp) and outcomes:
                o = outcomes.pop(0)
                if o == "timeout":
                    raise httpx.ReadTimeout("synthetic timeout", request=request)
                if isinstance(o, tuple):                      # (status, code)
                    status, code = o
                else:
                    code = {429: "api_key_spend_limit_exceeded"}.get(o, f"http_{o}") if isinstance(o, int) else o
                    status = o if isinstance(o, int) else 429
                return httpx.Response(status, json={"error": {"code": code, "message": "synthetic refusal"}})
        if method == "POST" and path == "/v1/files":
            body = request.content
            start = body.find(b"\r\n\r\n", body.find(b'filename="batch.jsonl"')) + 4
            end = body.find(b"\r\n--", start)
            fid = "file-in-" + uuid.uuid4().hex[:8]
            self.files[fid] = body[start:end]
            self._save()
            return httpx.Response(200, json={"id": fid, "purpose": "batch"})
        if method == "POST" and path == "/v1/batches":
            j = json.loads(request.content)
            bid = "batch_" + uuid.uuid4().hex[:10]
            self.batches[bid] = {"id": bid, "status": "validating", "endpoint": j["endpoint"],
                                 "input_file_id": j["input_file_id"], "metadata": j.get("metadata") or {},
                                 "output_file_id": None, "error_file_id": None}
            self._save()
            if "POST /v1/batches" in self.lose_answer:
                self.lose_answer.discard("POST /v1/batches")
                raise httpx.ReadTimeout("synthetic lost answer", request=request)
            return httpx.Response(200, json=self.batches[bid])
        if method == "GET" and path == "/v1/batches":
            data = sorted(self.batches.values(), key=lambda b: b["id"], reverse=True)
            return httpx.Response(200, json={"data": data, "has_more": False})
        if path.startswith("/v1/batches/"):
            parts = path.split("/")
            b = self.batches.get(parts[3])
            if not b:
                return httpx.Response(404, json={"error": {"code": "not_found", "message": "no batch"}})
            if method == "POST" and path.endswith("/cancel"):
                b["status"] = "cancelling"
                self._save()
            return httpx.Response(200, json=b)
        if method == "GET" and path.startswith("/v1/files/") and path.endswith("/content"):
            fid = path.split("/")[3]
            if fid not in self.files:
                return httpx.Response(404, json={"error": {"code": "not_found", "message": "no file"}})
            return httpx.Response(200, content=self.files[fid])
        if method == "POST" and path in ("/v1/images/generations", "/v1/images/edits"):
            j = json.loads(request.content)
            self.sent.append(j)
            if "POST " + path in self.lose_answer:
                self.lose_answer.discard("POST " + path)
                raise httpx.ReadTimeout("synthetic lost answer", request=request)
            return httpx.Response(200, json=self._image_body(path, j, STANDARD))  # script with STANDARD in a set
        if method == "POST" and path == "/v1/responses/input_tokens":
            self.sent.append(json.loads(request.content))
            if "POST " + path in self.lose_answer:
                self.lose_answer.discard("POST " + path)
                raise httpx.ReadTimeout("synthetic lost answer", request=request)
            return httpx.Response(200, json={"object": "response.input_tokens", "input_tokens": self.count_tokens})
        if method == "POST" and path == "/v1/responses":
            j = json.loads(request.content)
            self.sent.append(j)
            if "POST " + path in self.lose_answer:
                self.lose_answer.discard("POST " + path)
                raise httpx.ReadTimeout("synthetic lost answer", request=request)
            text = json.dumps(self.copy_output or {})
            return httpx.Response(200, json={"id": "resp_" + uuid.uuid4().hex[:8], "model": j["model"], "status": "completed",
                                             "service_tier": j.get("service_tier", "default"),
                                             "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
                                             "usage": self.text_usage if self.text_usage is not None else
                                             {"input_tokens": 900, "output_tokens": 700,
                                              "output_tokens_details": {"reasoning_tokens": 300}}} | self.response_extra)
        return httpx.Response(404, json={"error": {"code": "unknown_endpoint", "message": path}})
