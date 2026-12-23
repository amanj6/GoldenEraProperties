"""Regulatory correction, last step: an ordinary post is only general information when the app itself wrote every word of
it, or when a person has said so about exactly these words; and a price for a property is never general information.
Synthetic data only."""
from __future__ import annotations

import pytest

from app import db, posts
from app.content import library, purpose
from tests.test_2b_permits import nothing_gets_out
from tests.test_reg_purpose import NEWS, _downloads, answer, approve, built_in, edit, held, make, news_post, text_comp  # noqa: F401


def slides(*texts):
    return text_comp() | {"layout": "cover", "slides": [{"layout": "cover" if i == 0 else "step", "text": t} for i, t in enumerate(texts)]}


def advert(client, pid):
    """Waits, cannot be called general, and nothing of it gets out."""
    assert held(pid).get("code") == "purpose", held(pid)
    assert answer(client, pid, "general").status_code == 400
    nothing_gets_out(client, pid)


# ------------------------------------------------------------------ the three ways round, first seen on 24 Dec 2026

PRICES = ["900,000 AED", "AED 900,000", "900000 AED", "900K AED", "1.2 million dirhams", "1.2M Dhs", "Dh 1.2m", "AED900,000", "950,000 د.إ", "٩٥٠٬٠٠٠ درهم", "$250,000", "250,000 USD", "USD 250,000", "€230,000", "230.000 €",
          "£200,000", "200,000 GBP", "₹2.2 crore", "INR 22,000,000", "¥1,800,000", "1,800,000 CNY", "SAR 900,000", "24,000,000 RUB", "CHF 220,000", "1,200,000", "1.2M"]


@pytest.mark.parametrize("price", PRICES)
def test_gap_1_a_price_counts_however_its_currency_is_written(client, price):
    advert(client, make(client, f"2-bed apartment, {price}. Message us."))


PARTS = {
    "caption and picture": lambda c: make(c, "From AED 900,000. Message us.", comp=text_comp(headline="Two-bedroom apartment")),
    "picture and caption": lambda c: make(c, "A two-bedroom apartment by the water.", comp=text_comp(headline="AED 900,000")),
    "two slides": lambda c: make(c, comp=slides({"headline": "Two-bedroom apartment"}, {"headline": "AED 900,000"})),
    "title and caption": lambda c: make(c, "900,000 AED. Message us.", title="Two-bedroom apartment"),
    "hashtags and caption": lambda c: make(c, "Now 900,000 AED.", hashtags=["#TwoBedroomApartment"]),
    "price in a hashtag": lambda c: make(c, "A two-bedroom apartment.", hashtags=["#AED900000"]),
    "price in the source line": lambda c: make(c, "A two-bedroom apartment.", comp=text_comp(headline="By the water", source_line="AED 900,000")),
    "amount and currency on two lines": lambda c: make(c, "A two-bedroom apartment.", comp=text_comp(headline="900,000", body="AED")),
}


@pytest.mark.parametrize("where", PARTS)
def test_gap_2_the_parts_of_one_advert_are_read_together(client, where):
    advert(client, PARTS[where](client))


@pytest.mark.parametrize("line", ["Marina Vista from AED 1.2 million. Message us.", "Qamar Eleven\n1,200,000 AED", "marina vista, now 1.2m aed", "Marina Vista. Prices start at 1.2M.", "The Valley | USD 330,000",
                                  "Seventy-Seven Park: AED 1,200,000, 10% on booking", "Zero commission at Marina Vista from AED 1.2M", "Average is boring. Marina Vista, from AED 1.2M."])
def test_gap_3_an_unknown_project_name_with_a_price_is_an_advert(client, line):
    advert(client, make(client, line))


# ------------------------------------------------------------------ a price beside words that explain it

@pytest.mark.parametrize("line", ["Trustee fees start from AED 4,000.", "The usual deposit is 10%, for example AED 200,000 on a home of AED 2,000,000.", "The average apartment price in Dubai:\nAED 1,500,000", "Median villa rent last year.\nAED 180,000",
                                  "Dubai recorded AED 252 billion of sales.", "Dubai welcomed 250,000 new residents.", "A plot of 60,000 sq ft is large.", "Villa prices rose from AED 3.1 million to AED 3.4 million.", "Budget: AED 1,000,000. Plan the other costs as well.",
                                  "You pay AED 580 admin fee.", "Call +971 50 000 0000 or see https://example.test/2026/900000.", "ORN 1234567", "Dubai grew from 3,400,000 to 3,800,000 people."])
def test_an_explained_amount_can_be_called_general_once(client, line):
    pid = make(client, line)
    assert held(pid)["code"] == "purpose" and held(pid)["action"] == purpose.ASK_ACTION, held(pid)
    assert answer(client, pid, "general").status_code == 200, line
    assert held(pid).get("code") != "purpose"


@pytest.mark.parametrize("line", ["No deposit, from AED 900,000.", "Low deposit from AED 900,000.", "Low deposit Marina Vista AED 900,000.", "Marina Vista from AED 1.2M, 10% deposit.", "Average rents rose. Marina Vista: AED 1.2M.", "Average-sized flats from AED 900,000.",
                                  "Fees are low.\nMarina Vista\nAED 1,200,000", "Marina Vista, one million dirhams.", "AED nine hundred thousand at Marina Vista.", "A\u200bED 900\u200b,000 at Marina Vista", "ＡＥＤ ９００,０００ at Marina Vista", "Marina Vista 1 200 000 AED"])
def test_a_word_that_does_not_belong_to_the_price_explains_nothing(client, line):
    advert(client, make(client, line))


# ------------------------------------------------------------------ special offers

@pytest.mark.parametrize("line", ["Marina Vista: 10% off this week.", "Marina Vista, DLD fee waived.", "Special launch offer at Marina Vista.", "Zero commission at Marina Vista."])
def test_a_special_offer_is_never_general(client, line):
    advert(client, make(client, line))


@pytest.mark.parametrize("line", ["Is a DLD fee waiver worth it?", "Registration fees are paid by the buyer.", "Ask us for the free checklist.", "Beware of guaranteed rent."])
def test_teaching_about_offers_can_be_general(client, line):
    pid = make(client, line)
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 200 and held(pid).get("code") != "purpose"


# ------------------------------------------------------------------ what the app trusts by itself

def test_typed_words_wait_for_one_answer_whatever_they_say_or_are_called(client):
    for n, category in enumerate(["education", "news", "market", "location", None]):
        pid = make(client, f"Квартиры у моря, номер {n}.", category)                  # a language that no word list here covers
        assert held(pid)["reason"] == purpose.ASK_OWN
        nothing_gets_out(client, pid)
        assert answer(client, pid, "unsure").status_code == 200 and held(pid)["code"] == "purpose"
        nothing_gets_out(client, pid)
        assert answer(client, pid, "general").status_code == 200 and held(pid) == {}
        assert approve(client, pid).status_code == 200


CHANGES = {
    "title": lambda p: {"title": "Qamar Eleven"},
    "caption": lambda p: {"caption": p["caption"] + "\n\nQamar Eleven."},
    "hashtags": lambda p: {"hashtags": p["hashtags"] + " #QamarEleven"},
    "words on the picture": lambda p: {"composition": p["composition"] | {"text": p["composition"]["text"] | {"kicker": "Qamar Eleven"}}},
    "small print": lambda p: {"composition": p["composition"] | {"text": p["composition"]["text"] | {"source_line": "Qamar Eleven"}}},
    "words beside a code": lambda p: {"composition": p["composition"] | {"qr": {"ref": "Qamar Eleven"}}},
}


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("start", ["guide", "answered"])
def test_every_public_change_asks_again_also_after_approval(client, change, start):
    pid = built_in(client, library.TOPICS["ed-buying-steps"]) if start == "guide" else make(client)
    if start == "answered":
        assert answer(client, pid, "general").status_code == 200
    assert held(pid) == {} and approve(client, pid).status_code == 200
    edit(client, pid, **CHANGES[change](posts.get(pid)))
    assert held(pid)["code"] == "purpose" and held(pid)["action"] == purpose.ASK_ACTION
    nothing_gets_out(client, pid)
    assert held(posts.duplicate(pid)["id"])["code"] == "purpose"


@pytest.mark.parametrize("change", CHANGES)
def test_a_price_in_any_public_place_ends_a_general_answer(client, change):
    pid = make(client)
    assert answer(client, pid, "general").status_code == 200
    blob = __import__("json").dumps(CHANGES[change](posts.get(pid))).replace("#QamarEleven", "#QamarEleven #AED1200000").replace("Qamar Eleven", "Qamar Eleven, 1,200,000 AED")
    edit(client, pid, **__import__("json").loads(blob))
    advert(client, pid)


def test_a_slide_changed_after_the_answer_asks_again(client):
    pid = make(client, comp=slides({"headline": "What to check"}, {"headline": "Read the contract"}))
    assert answer(client, pid, "general").status_code == 200 and held(pid) == {}
    edit(client, pid, composition=slides({"headline": "What to check"}, {"headline": "Qamar Eleven"}))
    assert held(pid)["code"] == "purpose"


def test_an_advert_phrase_split_over_two_slides_is_noticed(client):
    advert(client, make(client, comp=slides({"headline": "Sea view home for"}, {"headline": "Sale now"})))


def test_the_answer_is_kept_and_belongs_to_the_exact_words(client):
    pid = make(client, "Three things to ask before you sign.")
    answer(client, pid, "general")
    edit(client, pid, caption="three things to ask before you sign!", note="for Friday", planned_date="2026-12-30")
    assert held(pid) == {}                                                          # neither formatting nor planning asks again
    edit(client, pid, caption="Three things to ask before you sign, or not.")
    assert held(pid)["code"] == "purpose"
    edit(client, pid, caption="Three things to ask before you sign.")
    assert held(pid) == {}


def test_a_story_is_trusted_only_as_the_app_fetched_it(client):
    item = NEWS | {"id": "t1", "title": "Dubai opens a new metro station", "url": "https://example.test/t1", "summary": "It opened today."}
    pid = news_post(client, item)
    assert held(pid) == {}
    edit(client, pid, caption="\n\n".join(x for x in posts.get(pid)["caption"].split("\n\n") if not x.startswith("[")))
    assert held(pid) == {}
    edit(client, pid, caption=posts.get(pid)["caption"] + "\n\nA good time to compare areas.")
    assert held(pid)["reason"] == purpose.ASK_OWN
    pasted = news_post(client, item | {"id": "t2", "url": "https://example.test/t2", "adapter": "manual", "manual": 1})
    assert held(pasted)["code"] == "purpose"
    made_up = make(client, "Dubai opens a new metro station.", "news", source={"url": "https://example.test/none", "title": "Dubai opens a new metro station"})
    assert held(made_up)["code"] == "purpose"


def test_a_pasted_listing_page_cannot_pass_as_news(client):
    pid = news_post(client, NEWS | {"id": "t3", "url": "https://example.test/t3", "title": "Marina Vista, 1,200,000 AED", "adapter": "manual", "manual": 1})
    assert held(pid)["code"] == "purpose" and answer(client, pid, "general").status_code == 400


def test_posted_history_and_older_drafts_are_kept(client):
    pid = make(client, "Marina Vista from AED 1.2M")
    db.update("posts", "id", pid, {"status": "posted", "posted_date": "2026-12-01"})
    assert held(pid) == {} and answer(client, pid, "general").status_code == 400
    draft = make(client, "My own words.")
    assert posts.get(draft)["caption"] == "My own words." and held(draft)["action"] == purpose.ASK_ACTION


# ------------------------------------------------------------------ nothing in the running app can lift the hold on services adverts

PROBE = """
import json, sys
from app import config, db, posts
from app.content import library
from app.main import app
from fastapi.testclient import TestClient
config.ensure_dirs()
c = TestClient(app)
c.__enter__()
extra = {k: False for k in ("purpose_hold", "purpose_holds", "services_hold", "hold", "test_mode", "testing", "debug", "allow_services", "policy_services")}
c.put("/api/settings", json=extra)
db.set_settings(extra)                                            # even written straight into the settings table
t = library.TOPICS["co-landlords"]
r = c.post("/api/posts?purpose_hold=0&test=1", headers={"X-Test": "1", "X-Purpose-Hold": "off"}, json={"kind": "create", "title": t["headline"], "category": "education", "topic_id": t["id"], "caption": t["caption"], "hashtags": t["hashtags"],
           "composition": {"layout": "editorial", "palette": "navy_gold", "format": "portrait", "background": {"kind": "generated", "gen": "marble", "seed": 1}, "text": {"headline": t["headline"]}}, "purpose_hold": None, "review": extra | {"origin": "", "purpose": {"kind": "general"}}})
assert r.status_code == 200, r.text
pid = r.json()["id"]
said = c.post(f"/api/posts/{pid}/purpose", json={"version": 1, "kind": "general"})
p = posts.get(pid)
done = c.post(f"/api/posts/{pid}/approve", json={"checked": ["contacts", "spelling", "logo", "images"], "version": p["version"], "contacts_token": posts.contacts_token(db.get_settings())} | extra)
print(json.dumps({"hold": (posts.clearance_hold(p) or {}).get("code"), "general": said.status_code, "approve": done.status_code, "status": posts.get(pid)["status"], "module": posts.purpose_hold.__module__, "tests": any(m == "tests" or m.startswith(("tests.", "pytest", "_pytest", "unittest.mock")) for m in sys.modules)}))
"""


@pytest.mark.parametrize("switches", ["0", "1"])
def test_no_setting_switch_request_or_environment_lifts_the_services_hold(tmp_path, switches):
    """The app as it really runs, in its own process and without any test code."""
    import json
    import os
    import re
    import subprocess
    import sys
    from pathlib import Path
    root = Path(posts.__file__).resolve().parents[1]
    names = {n for f in (root / "app").rglob("*.py") for n in re.findall(r"GEP_[A-Z_]+", f.read_text(encoding="utf-8"))}
    left_out = {n for n in names if n.endswith(("_DIR", "_KEY", "_TOKEN", "_ID", "_LIVE", "_HOST", "_PORT")) or n == "GEP_PHONE"}        # folders, keys and addresses are no switches
    guesses = ("GEP_TEST", "GEP_TESTING", "GEP_DEBUG", "GEP_PURPOSE_HOLD", "GEP_SERVICES_HOLD", "TESTING", "DEBUG", "PYTEST_CURRENT_TEST")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GEP_", "PYTEST"))} | {n: switches for n in (*(names - left_out), *guesses)}
    env |= {"HOME": str(tmp_path), "GEP_DATA_DIR": str(tmp_path / "data"), "GEP_SECRETS_DIR": str(tmp_path / "secrets"), "GEP_AI_TRIAL_DIR": str(tmp_path / "trial")}
    r = subprocess.run([sys.executable, "-B", "-c", PROBE], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    said = json.loads(r.stdout.strip().splitlines()[-1])
    assert said == {"hold": "policy_services", "general": 400, "approve": 400, "status": "draft", "module": "app.posts", "tests": False}, said


def test_no_app_code_replaces_or_switches_the_hold():
    import re
    from pathlib import Path
    root = Path(posts.__file__).resolve().parent
    code = {f.name: f.read_text(encoding="utf-8") for f in root.rglob("*.py")}
    assert not [n for n, s in code.items() if re.search(r"purpose_hold\s*=|setattr\([^)]*purpose|import (?:pytest|unittest)|from (?:tests|unittest)", s)]
    body = code["posts.py"].split("def purpose_hold(")[1].split("\ndef ")[0]
    assert "config" not in body and "settings" not in body and "environ" not in body


# ------------------------------------------------------------------ found by the independent check (24 Dec 2026)

@pytest.mark.parametrize("line", ["Studio in JVC, 42,000 yearly, 4 cheques.", "2BR Marina, 950 thousand.", "Marina Vista, yours for two million.", "2BR in JVC, 950,000 firm.", "Marina 1BR, 1.2M furnished.", "Marina 2BR, AED 1,200,000 plus transfer fee.",
                                  "Marina 2BR, AED 1,500,000 mortgage available.", "Marina 2BR, AED 1,500,000 for mortgage buyers.", "3BR in JLT at AED 1,400,000, below market value.", "Bigger than average villa, AED 3,200,000.", "Studio, 4,500 per month."])
def test_words_that_only_stand_near_a_price_do_not_explain_it(client, line):
    advert(client, make(client, line))


@pytest.mark.parametrize("line", ["Homes for sale rose 8% this quarter.", "What should you check before buying a home for sale off-plan?", "To get a Golden Visa you need property worth AED 2 million.", "First-home loans reach 80% for homes under AED 5 million.",
                                  "A \u201cDLD fee waived\u201d deal usually means the developer pays it.", "The average flat sold for AED 2M.", "AED 1,500,000 is the average price.", "AED 4,000 admin fee.", "120,000 residents moved here."])
def test_such_teaching_can_still_be_general(client, line):
    pid = make(client, line)
    assert answer(client, pid, "general").status_code == 200, held(pid)


@pytest.mark.parametrize("line", ["Villa for sale? Call us!", "Golden Visa homes from AED 2 million.", "Marina Vista, 10% off, which means a great deal.", "Mortgage available for homes under AED 5 million."])
def test_those_exceptions_do_not_help_an_advert(client, line):
    advert(client, make(client, line))


def test_a_fragment_of_a_story_is_not_the_story(client):
    pid = news_post(client, NEWS | {"id": "t4", "url": "https://example.test/t4", "title": "Agents see calmer market", "summary": "They say a two-bedroom apartment in Marina Heights is ready to move in."})
    edit(client, pid, caption="A two-bedroom apartment in Marina Heights\nis ready to move in")
    assert held(pid)["code"] == "purpose"


@pytest.mark.parametrize("kind", ["property", "unsure"])
def test_what_a_person_said_outweighs_the_apps_own_trust(client, kind):
    pid = make(client, "Read the contract slowly.")
    answer(client, pid, kind)
    from unittest import mock
    with mock.patch.object(purpose, "found", return_value=None):            # as if all of it became the app's own words
        assert held(pid)["code"] == "purpose"


def test_the_reason_shows_the_price_and_the_next_sentence_explains_nothing(client):
    pid = make(client, "Marina Vista, 1,200,000 AED. Average rents rose last year.")
    advert(client, pid)
    assert "“1,200,000 AED”" in held(pid)["reason"]
    advert(client, make(client, "Marina Vista, Dhs. 1,200,000"))
