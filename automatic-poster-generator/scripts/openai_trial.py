"""Milestone 1A: family/developer command for the optional OpenAI trial (laptop only).

    python scripts/openai_trial.py status
    python scripts/openai_trial.py plan                  # what the pilot would authorise; spends nothing
    python scripts/openai_trial.py [--mock] standard | submit | edit | copy   # pilot envelope only
    python scripts/openai_trial.py --mock mock-finish    # synthetic batches complete (mock only)
    python scripts/openai_trial.py render                # newest trial picture -> trial renders folder
    python scripts/openai_trial.py resume [JOB]          # allowed while disabled or frozen
    python scripts/openai_trial.py cancel JOB
    python scripts/openai_trial.py reconcile SPEND_ID (--actual-usd X | --unbilled) [--note "what you checked"]
    python scripts/openai_trial.py clear-freeze
    python scripts/openai_trial.py enable | disable      # new spending switch (openai_enabled)
    python scripts/openai_trial.py set-key | remove-key  # getpass; never in a browser or chat
    python scripts/openai_trial.py live-on | live-off    # the laptop's live setting (openai_live)
    python scripts/openai_trial.py preflight             # every live condition, offline; only looks, never opens the key
    python scripts/openai_trial.py ledger-identity       # the trusted ledger's full fingerprint, for a reviewed approval
    python scripts/openai_trial.py init-live-ledger first-time   # deliberate, once per installation

Reading one developer flyer (2A; both deal switches must be set in this window as well):
    python scripts/openai_trial.py read-prepare DEAL                 # saves the exact picture to look at; sends nothing
    python scripts/openai_trial.py [--mock] read-count DEAL --picture FINGERPRINT
    python scripts/openai_trial.py [--mock] read-flyer DEAL --picture FINGERPRINT   # after the count is settled
    python scripts/openai_trial.py preflight count|read DEAL --picture FINGERPRINT  # ready? and, separately, permitted? only looks
    python scripts/openai_trial.py count-recover DEAL                # an interrupted count; never sends, needs no live switch
    python scripts/openai_trial.py read-recover DEAL                 # an interrupted reading; never sends
    python scripts/openai_trial.py read-tidy DEAL                    # deletes the private files once all costs are settled
The suggestions appear on the deal's own screen. Live use is refused in code: the amounts are provisional too.

Artwork and designs (2C; GEP_CREATIVE_DESIGN=1 in this window as well). None of it is approved for live use:
    python scripts/openai_trial.py art-approval art|scene THEME PALETTE --mode batch|standard   # the exact approval entry; opens and sends nothing
    python scripts/openai_trial.py [--mock] art-ask art|scene THEME PALETTE [--mode batch|standard]   # batch unless told; reuses artwork that exists
    python scripts/openai_trial.py [--mock] art-recover              # finishes what is saved here; asks nobody, never sends
    python scripts/openai_trial.py art-recover --retrieve            # also collects finished work from OpenAI (needs a permission in the code); never sends
    python scripts/openai_trial.py art-recover --by-hand             # a batch from more than a day ago: hand its amount to a person (reconcile)
    python scripts/openai_trial.py art-recover --look-again          # accepted artwork that is missing after an older backup waits again
    python scripts/openai_trial.py [--mock] design-ask deal|regular ID     # one suggestion per kind of advert
    python scripts/openai_trial.py clean-prepare DEAL                # saves the exact picture to look at; sends nothing
    python scripts/openai_trial.py [--mock] clean-ask DEAL --picture FINGERPRINT
    python scripts/openai_trial.py clean-tidy DEAL
A person accepts artwork under Family tools, and compares a cleaned area on the deal's own screen.

Live work stays refused in code (LIVE_AUTHORISED = False, PILOT_MANIFEST = None): no switch, key
or command here can enable it. A missing ledger is reported, never recreated.

Every paid command here uses the PILOT envelope (USD 1 in total, for ever) and refuses when it is
used up: it never falls back to the monthly envelope. Live work is refused in code (USD 0 is
authorised). ``--mock`` runs against a synthetic stand-in and is refused unless GEP_DATA_DIR,
GEP_SECRETS_DIR and GEP_AI_TRIAL_DIR all point inside .local/tmp.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import ai_budget, ai_copy, ai_jobs, ai_trial, cleanup_ai, config, creative, creative_ai, db, deals, flyer_openai, posts  # noqa: E402
from app.providers import openai_mock, secrets  # noqa: E402

PILOT_PROMPT = ("Golden-hour view across a modern Dubai waterfront skyline, calm water, no text, no logos, "
                "no people, photographic, space at the bottom for a caption band")
FIXTURE_FACTS = {"topic": "Five costs to budget when buying in Dubai (synthetic fixture)",
                 "costs": ["Dubai Land Department transfer fee 4%", "agency fee", "mortgage registration",
                           "service charges", "moving costs"],
                 "audience": "first-time buyers", "source": "synthetic fixture, not for publication"}


MOCK_DRAFT = {"id": "copy-fixture-1", "audience": "First-time buyers",
              "takeaway": "Budget for the transfer fee and running costs before you sign.",
              "headline": "Five costs to budget", "caption": "Buying your first home in Dubai? Plan for the 4% "
              "transfer fee, agency fee, mortgage registration, service charges and moving costs.",
              "invitation": "Message us and we will list the costs for the home you have in mind.",
              "hashtags": ["#DubaiProperty", "#FirstHome"], "visual_brief": "Calm waterfront skyline at golden hour"}


# A made-up answer for --mock only. It was not read from any picture.
MOCK_READING = {"kind": "one_offer", "conditions": ["Selected units only"], "small_print_readable": True, "agent_wording": [], "contacts": [],
                "permit": "seen", "facts": [{"field": f, "text": t, "line": t, "clear": True} for f, t in (
                    ("project", "Demo Tower"), ("developer", "Sample Developers"), ("location", "Dubai Marina"),
                    ("price", "From AED 1.2 million"), ("plan", "60/40"), ("end_date", "31 January 2099"))]}


def trial_comp() -> dict:
    """A synthetic composition drawn over a trial picture (trial renders folder only)."""
    return {"layout": "skyline", "palette": "navy_gold", "format": "portrait",
            "text": {"kicker": "Trial only", "headline": "Five costs to budget", "accent": "before you buy",
                     "cta": "Message us to learn more"},
            "logo": {"x": 0.06, "y": 0.03, "w": 0.13}, "show_wordmark": True, "show_footer": True,
            "contact": {}, "qr": {}, "illustrative_tag": True, "brand_level": "light"}


def _isolated() -> bool:
    """All three folders resolve (symlinks included) inside the permitted .local/tmp test tree,
    and config agrees, so a mock command can never touch real settings, keys or the ledger."""
    tmp = (ROOT.parent / ".local" / "tmp").resolve()
    for var in ("GEP_DATA_DIR", "GEP_SECRETS_DIR", "GEP_AI_TRIAL_DIR"):
        v = os.environ.get(var)
        if not v or not Path(v).resolve().is_relative_to(tmp):
            return False
    return all(Path(p).resolve().is_relative_to(tmp)
               for p in (config.DATA_DIR, config.secrets_dir(), config.ai_trial_dir()))


def _transport(args):
    if not args.mock:
        return None                                   # live path: refused in code
    assert _isolated()                                # checked in main() before anything else
    fake = openai_mock.FakeOpenAI(config.ai_trial_dir() / "mock_openai_state.json")
    return fake


def _print(x) -> None:
    print(json.dumps(x, indent=1, default=str))


def synthetic_flyer() -> bytes:
    import io
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1024, 1280), (24, 38, 64))
    d = ImageDraw.Draw(im)
    d.rectangle([80, 400, 944, 600], fill=(200, 160, 70))
    d.rectangle([0, 1130, 1024, 1280], fill=(230, 230, 230))      # an "agent card" strip to remove
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def specs(kind: str) -> list[dict]:
    import hashlib
    if kind == "edit":
        png = synthetic_flyer()
        return [{"target": "trial:synthetic-flyer", "target_version": "v1",
                 "prompt": "Remove the bottom contact strip and extend the background. Change nothing else.",
                 "source": {"id": "synthetic-flyer", "sha256": hashlib.sha256(png).hexdigest(), "png": png}}]
    return [{"target": "trial:waterfront", "target_version": "v1", "prompt": PILOT_PROMPT}]


CANDIDATES = (("batch-generation", "generate", "batch"), ("standard-generation", "generate", "standard"),
              ("batch-edit", "edit", "batch"))


def pilot_candidates() -> list[dict]:
    """The four Stage A fixtures as a candidate list for a future, separately authorised pilot.
    Only a reviewed subset may ever be put in openai_api.PILOT_MANIFEST (with the ledger identity)."""
    import hashlib
    out = []
    for name, kind, mode in CANDIDATES:
        ep, prep = ai_jobs._prepare(kind, mode, specs(kind), ai_jobs.BATCH_IMAGE_MODEL, "medium")
        p = prep[0]
        row = {"name": name, "envelope": "pilot", "purpose": "image", "kind": kind, "mode": mode, "endpoint": ep,
               "model": ai_jobs.BATCH_IMAGE_MODEL, "payload_sha256": ai_jobs.payload_digest(p["body"]),
               "count": 1, "max_micro": p["authorised"]}
        if kind == "edit":
            row["source_sha256"] = hashlib.sha256(synthetic_flyer()).hexdigest()
        out.append(row)
    body = ai_copy.request_body(FIXTURE_FACTS)
    out.append({"name": "standard-copy", "envelope": "pilot", "purpose": "writing", "kind": "copy",
                "mode": "standard", "endpoint": "/v1/responses", "model": ai_copy.MODEL,
                "payload_sha256": ai_jobs.payload_digest(body), "count": 1,
                "max_micro": ai_budget.authorise_text(ai_copy.MODEL, body)})
    return out


def cmd_preflight(s: dict, kind: str | None = None, pid: str = "", picture: str = "") -> dict:
    """Offline and read only (app/ai_preflight.py): what is missing, and separately what is not permitted."""
    from app import ai_preflight
    return ai_preflight.report(s, kind, pid, picture)


def _look(cmd: str, args) -> int:
    """The commands that only look. They run before the ordinary settings are opened, which would create or update files."""
    from app import ai_preflight
    if cmd == "ledger-identity":
        _print({"identity": ai_budget.live_identity(), "note": "The fingerprint of this trusted ledger and installation, for a reviewed approval. It allows nothing by itself."})
        return 0
    s = ai_preflight.settings()
    if cmd == "status":
        st = ai_budget.status()
        _print({"open_jobs": "unknown: the ledger is not available"} | st | {"enabled": ai_preflight.switch(s, "openai_enabled"), "live_setting": ai_preflight.switch(s, "openai_live")})
        return 0
    if args.arg and (args.arg not in ("count", "read") or len(args.more) != 1):
        print("Refused: ask 'preflight', or 'preflight count|read DEAL --picture FINGERPRINT'.", file=sys.stderr)
        return 2
    _print(cmd_preflight(s, args.arg, (args.more or [""])[0], args.picture or ""))
    return 0


def cmd_plan() -> dict:
    """The pilot's authorised amounts (enforced) and typical estimates (information only)."""
    rows, total = [], 0
    for kind, mode in (("generate", "standard"), ("generate", "batch"), ("edit", "batch")):
        ep, prep = ai_jobs._prepare(kind, mode, specs(kind), ai_jobs.BATCH_IMAGE_MODEL, "medium")
        rows.append({"request": f"{kind} {mode}", "authorised": ai_budget.usd(prep[0]["authorised"]),
                     "estimate": ai_budget.usd(prep[0]["estimate"])})
        total += prep[0]["authorised"]
    copy = ai_budget.authorise_text(ai_copy.MODEL, ai_copy.request_body(FIXTURE_FACTS))
    rows.append({"request": "copy fixture standard", "authorised": ai_budget.usd(copy)})
    total += copy
    return {"pilot": rows, "total_authorised": ai_budget.usd(total), "pilot_limit": ai_budget.usd(ai_budget.PILOT),
            "fits": total <= ai_budget.PILOT}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mock", action="store_true", help="synthetic stand-in, isolated folders only")
    ap.add_argument("command")
    ap.add_argument("arg", nargs="?")
    ap.add_argument("more", nargs="*")
    ap.add_argument("--variant", type=int, default=1, help="with --mock art-ask only: another version of a stand-in")
    ap.add_argument("--mode", help="batch or standard, for art-approval and art-ask")
    ap.add_argument("--retrieve", action="store_true", help="with art-recover: ask OpenAI for finished work")
    ap.add_argument("--by-hand", action="store_true", help="with art-recover: settle an old batch by hand")
    ap.add_argument("--look-again", action="store_true", help="with art-recover: accepted artwork that is missing here")
    ap.add_argument("--actual-usd", type=float)
    ap.add_argument("--unbilled", action="store_true")
    ap.add_argument("--note", help="with reconcile: what you checked and when; kept with the amount (no names or keys)")
    ap.add_argument("--quality", default="medium")
    ap.add_argument("--picture", help="the fingerprint read-prepare printed for the picture you looked at")
    args = ap.parse_args(argv)
    cmd = args.command
    # Checked before anything is read or changed (settings, ledger, keys or files).
    if args.mock and not _isolated():
        print("Refused: --mock needs GEP_DATA_DIR, GEP_SECRETS_DIR and GEP_AI_TRIAL_DIR inside .local/tmp. "
              "Nothing was read or changed.", file=sys.stderr)
        return 2
    if args.mock and cmd in ("set-key", "remove-key"):
        print("Refused: key commands are never run in mock mode. Nothing was changed.", file=sys.stderr)
        return 2
    if cmd == "mock-finish" and not args.mock:
        print("Refused: mock-finish needs --mock.", file=sys.stderr)
        return 2
    if args.actual_usd is not None and args.unbilled:
        print("Refused: give either --actual-usd or --unbilled, not both. Nothing was changed.", file=sys.stderr)
        return 2
    if args.mock and cmd in ("live-on", "live-off", "init-live-ledger"):
        print("Refused: live settings and the live ledger are never touched in mock mode.", file=sys.stderr)
        return 2
    if not args.mock and args.quality != "medium" and cmd in ("standard", "submit", "edit"):
        print("Refused: the pilot requests are approved at medium quality only. Nothing was sent.", file=sys.stderr)
        return 2
    if args.mock:
        ai_budget.AUTO_MOCK_LEDGER = True               # isolated folders were checked above
    try:
        return _run(cmd, args)
    except ai_budget.BudgetRefused as e:
        print(f"Refused: {e.message}", file=sys.stderr)
        return 2
    except (deals.DealError, creative.CreativeError, posts.Conflict) as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2
    except KeyError:
        print("Refused: not found.", file=sys.stderr)
        return 2


def _read_flyer(cmd: str, args, transport) -> int:
    if not args.arg:
        print("Refused: name the deal (the last part of its web address).", file=sys.stderr)
        return 2
    if cmd == "read-prepare":
        _print(flyer_openai.prepare(args.arg))
    elif cmd in ("read-recover", "read-tidy", "count-recover"):
        _print({"read-recover": flyer_openai.recover, "read-tidy": flyer_openai.tidy, "count-recover": flyer_openai.recover_count}[cmd](args.arg))
    elif not args.picture:
        print("Refused: look at the picture from read-prepare first, then give its fingerprint with --picture.", file=sys.stderr)
        return 2
    else:
        _print((flyer_openai.count if cmd == "read-count" else flyer_openai.read_deal)(args.arg, args.picture, transport))
    return 0


# Made-up suggestions for --mock only: known parts, not chosen by any AI.
MOCK_DESIGNS = {"deal": [{"layout": "story", "frame": "double", "art": "rays", "palette": "burgundy_cream"}, {"layout": "framed", "frame": "corners", "art": "library", "palette": "navy_gold"}]}


def _artwork(args) -> tuple[str, str, str]:
    theme, palette = (args.more + ["", ""])[:2]
    return {"art": creative.ART, "scene": creative.SCENE}.get(args.arg, ""), theme, palette


def _creative(cmd: str, args, fake, transport) -> int:
    if cmd == "art-recover":
        _print(creative_ai.recover(transport, retrieve=args.retrieve or args.mock, by_hand=args.by_hand, look_again=args.look_again))
    elif not args.arg:
        print("Refused: say what it is for (see --help).", file=sys.stderr)
        return 2
    elif cmd == "art-ask":
        if args.mode not in (None, "batch", "standard"):
            raise creative.CreativeError("Use --mode batch or --mode standard.")
        _print(creative_ai.ask_picture(*_artwork(args), variant=args.variant, transport=transport, batch=args.mode != "standard"))
    elif cmd == "design-ask":
        p = posts.get((args.more or [""])[0])
        if not p or args.arg not in ("deal", "regular"):
            raise KeyError
        if args.arg == "deal":
            d, comp = deals._deal(p["id"])[1], p["composition"]
            shape = creative.shape_of(d, comp.get("picture") if comp.get("style") == "clean" else None)
        else:
            if creative.regular_ok(p):
                raise creative.CreativeError(creative.regular_ok(p))
            shape = creative.regular_shape(p)
        if fake:
            fake.copy_output = {"designs": MOCK_DESIGNS["deal"] if args.arg == "deal" else
                                [{"layout": shape["layouts"][0], "palette": "burgundy_cream", "background": "keep" if shape["photo"] else "library"}]}
        _print(creative_ai.ask_recipe(args.arg, shape, transport=transport))
    elif cmd == "clean-prepare":
        _print(cleanup_ai.prepare(args.arg))
    elif cmd == "clean-tidy":
        _print(cleanup_ai.tidy(args.arg))
    elif not args.picture:
        print("Refused: look at the picture from clean-prepare first, then give its fingerprint with --picture.", file=sys.stderr)
        return 2
    else:
        _print(cleanup_ai.ask(args.arg, args.picture, transport=transport))
    return 0


def _run(cmd: str, args) -> int:
    if cmd in ("status", "preflight", "ledger-identity"):
        return _look(cmd, args)
    if cmd == "art-approval":                                    # before the settings: nothing at all is opened
        if args.variant != 1:
            raise creative.CreativeError("Another version would be the very same request, so there is nothing more to approve.")
        _print(creative_ai.approval(*_artwork(args), args.mode))
        return 0
    s = db.get_settings()
    if cmd == "plan":
        _print(cmd_plan() | {"candidates": [{k: (v[:12] + "…" if k.endswith("sha256") else v) for k, v in r.items()}
                                            for r in pilot_candidates()]})
    elif cmd in ("live-on", "live-off"):
        if config.PHONE_MODE:
            print("Refused: never on the phone.", file=sys.stderr)
            return 2
        db.set_settings({"openai_live": cmd == "live-on"})
        print(f"The laptop's live setting is now {'on' if cmd == 'live-on' else 'off'}. Live work is still refused "
              "in code unless a reviewed pilot approval exists.")
    elif cmd == "init-live-ledger":
        if args.arg != "first-time":
            print("Refused: run 'init-live-ledger first-time' deliberately, once per installation.", file=sys.stderr)
            return 2
        _print(ai_budget.init_ledger("live"))
    elif cmd in ("enable", "disable"):
        db.set_settings({"openai_enabled": cmd == "enable"})
        print(f"New OpenAI spending is now {'allowed (within every limit)' if cmd == 'enable' else 'switched off'}.")
    elif cmd == "clear-freeze":
        _print(ai_budget.clear_freeze("command line"))
    elif cmd == "reconcile":
        note = (args.note or "").strip()
        actual = None if args.actual_usd is None else int(round(args.actual_usd * ai_budget.USD))
        _print(ai_budget.reconcile_manually(args.arg, actual, args.unbilled, note))
    elif cmd == "set-key":
        import getpass
        secrets.save_openai_key(getpass.getpass("OpenAI project key (not shown): "))
        print("Saved in", config.secrets_dir(), "(never in backups or sync). Live use is still off.")
    elif cmd == "remove-key":
        print("Removed." if secrets.remove_openai_key() else "No key was stored.")
    else:
        fake = _transport(args)
        t = fake.transport() if fake else None
        if fake:
            fake.copy_output = MOCK_READING if cmd == "read-flyer" else MOCK_DRAFT
        if cmd in ("read-prepare", "read-count", "read-flyer", "read-recover", "read-tidy", "count-recover"):
            return _read_flyer(cmd, args, t)
        if cmd in ("art-ask", "art-recover", "design-ask", "clean-prepare", "clean-ask", "clean-tidy"):
            if fake:
                fake.draw = openai_mock.stand_in_picture
            return _creative(cmd, args, fake, t)
        if cmd in ("submit", "edit"):
            _print(ai_jobs.submit_batch("generate" if cmd == "submit" else "edit", specs("generate" if cmd == "submit" else "edit"),
                                        envelope="pilot", settings=s, transport=t, quality=args.quality, label="pilot"))
        elif cmd == "standard":
            _print(ai_jobs.submit_standard("generate", specs("generate")[0], envelope="pilot", settings=s, transport=t,
                                           quality=args.quality, label="pilot comparison"))
        elif cmd == "copy":
            _print(ai_copy.draft(FIXTURE_FACTS, target="trial:copy-fixture", target_version="v1", envelope="pilot",
                                 settings=s, transport=t))
        elif cmd == "resume":
            _print(ai_jobs.resume(args.arg, settings=s, transport=t))
        elif cmd == "cancel":
            _print(ai_jobs.cancel(args.arg, settings=s, transport=t))
        elif cmd == "mock-finish" and fake:
            for b in list(fake.batches):
                if fake.batches[b]["status"] not in ai_jobs.TERMINAL_BATCH:
                    fake.draw = openai_mock.stand_in_picture if creative.on() else None
                    fake.finish(b)
            print("Synthetic batches finished.")
        elif cmd == "render":
            r = next((x for x in reversed(ai_trial.results()) if x["file"] and not x["stale"] and not str(x["target"]).startswith("creative")), None)
            if not r:
                sys.exit("No fresh trial picture yet: the app keeps using local designs.")
            out, images, info = ai_trial.render_trial(r["id"], trial_comp(), s)
            _print({"render": str(out), "size": images[0].size, "warnings": [w["code"] for w in info["warnings"]]})
        else:
            ap.error(f"unknown command {cmd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
