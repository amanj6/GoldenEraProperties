"""Swipe posts (Instagram carousels): a cover, a few one-idea slides and a last slide.

Same writing rules as ``library.py``: plain English, one idea per slide, no prices,
yields or guaranteed returns, no tax, visa or legal advice, and offers are worded as
"ask us". Templates that need the user's own figures contain [placeholders], which
block "Check before posting" until they are replaced.
"""
from __future__ import annotations

from .library import AUD_INV, AUD_LAND, AUD_OFF, AUD_RES, COMPANY, EDUCATION, LOCATION, MARKET

C: list[dict] = []


def carousel(id, category, audience, cover, steps, *, end=None, caption="", hashtags=(), photo="", template=False):
    """cover: dict(kicker, headline, accent, body); steps: list of (headline, body) or dicts."""
    slides = [{"layout": "cover", "text": dict(cover)}]
    for s in steps:
        if isinstance(s, dict):
            slides.append({"layout": s.pop("layout", "step"), "text": s})
        else:
            head, body = s
            text = {"headline": head}
            if isinstance(body, list):
                text["points"] = body
            elif body:
                text["body"] = body
            slides.append({"layout": "step", "text": text})
    end = dict(end or {})
    end.setdefault("headline", "Questions?")
    end.setdefault("accent", "Message us")
    end.setdefault("cta", "Save this post")
    slides.append({"layout": "end", "text": end})
    C.append(dict(id=id, category=category, audience=audience, title=cover["headline"] + (
        " " + cover["accent"] if cover.get("accent") else ""), slides=slides, caption=caption,
        hashtags=list(hashtags), photo=photo, template=template))


carousel("car-buy-steps", EDUCATION, AUD_RES,
         {"kicker": "Buyer guide", "headline": "Buying in Dubai:", "accent": "6 clear steps",
          "body": "Save this for when you start your search."},
         [("Set your budget first", "Include the purchase costs on top of the price. If you need a mortgage, "
                                    "ask a bank about pre-approval before you view."),
          ("Choose the area, then the home", ["Commute and schools", "Service charges", "Rental demand if investing"]),
          ("View and compare", "Shortlist a few homes, visit at different times of day and compare like with like."),
          ("Agree the price and sign", "Buyer and seller sign a sale agreement setting out the price, deposit and dates."),
          ("Transfer at the trustee office", "The title deed is transferred to you once the payments and checks are complete."),
          ("Get your keys", "Check the home, set up utilities and move in.")],
         end={"body": "Tell us your budget and the areas you like. We will explain the next steps."},
         caption="Buying a home in Dubai, step by step:\n\n1. Set your budget (including purchase costs)\n2. Choose the area, then the home\n3. View and compare\n4. Agree the price and sign the sale agreement\n5. Transfer at the trustee office\n6. Get your keys\n\nSave this post for later, and message us when you are ready to start.",
         hashtags=["#DubaiProperty", "#BuyingInDubai", "#HomeBuyingTips", "#GoldenEraProperties"],
         photo="downtown skyline")

carousel("car-offplan-checks", EDUCATION, AUD_OFF,
         {"kicker": "Off-plan", "headline": "Buying off-plan?", "accent": "Check these first",
          "body": "Five things to ask before you sign."},
         [("The developer's track record", "Which projects have they completed, and were they handed over on time?"),
          ("The project registration", "Ask for the project's registration and escrow account details, and pay only into the official account."),
          ("The payment plan", "When is each payment due, and what happens if dates change?"),
          ("What is included", "Finishes, appliances, parking and facilities: ask for the specification in writing."),
          ("Completion and handover", "Check the expected completion date and what the agreement says about delays.")],
         end={"body": "We can help you compare projects and read the details."},
         caption="Thinking about off-plan? Before you sign, check:\n\n• The developer's track record\n• The project registration and escrow account\n• The payment plan and dates\n• What is included\n• The completion date and delay terms\n\nSave this post and message us if you would like help comparing projects.",
         hashtags=["#OffPlanDubai", "#DubaiProperty", "#PropertyAdvice", "#GoldenEraProperties"],
         photo="business bay")

carousel("car-costs", EDUCATION, AUD_RES,
         {"kicker": "Buyer guide", "headline": "The price is not", "accent": "the only cost",
          "body": "What to budget for when you buy."},
         [("Registration and transfer fees", "Paid when the property is registered in your name."),
          ("Agency fees", "Agree the fee and what it covers before you start."),
          ("Mortgage costs", "Valuation, arrangement and registration costs, if you borrow."),
          ("Service charges", "Yearly charges for the building and community. Ask for the latest figure."),
          ("Moving in", "Utility connection, deposits, furniture and insurance.")],
         end={"body": "Ask us for an up-to-date cost breakdown for the home you like."},
         caption="The purchase price is not the only cost. Depending on the property, budget for:\n\n• Registration and transfer fees\n• Agency fees\n• Mortgage-related costs\n• Service charges\n• Moving-in costs\n\nAsk us for an up-to-date breakdown for the home you are considering.",
         hashtags=["#DubaiProperty", "#BuyingCosts", "#HomeBuyingTips", "#GoldenEraProperties"],
         photo="dubai marina")

carousel("car-overseas", EDUCATION, AUD_INV,
         {"kicker": "Investor guide", "headline": "Buying from abroad:", "accent": "5 steps",
          "body": "How overseas buyers can follow the process."},
         [("Start with a call", "Share your goals, budget and timing. We can talk by phone or video."),
          ("View remotely", "Video viewings help you shortlist before you travel."),
          ("Prepare your documents", "Passport copies, proof of funds, and your bank's process for international transfers."),
          ("Pay only official accounts", "Check every account number with the developer or trustee before you send money."),
          ("Can't travel to sign?", "Ask a lawyer whether a power of attorney is right for you.")],
         end={"body": "Tell us where you are and what you are looking for."},
         caption="Buying in Dubai from overseas? The process can be followed from abroad:\n\n1. Start with a call\n2. View remotely\n3. Prepare your documents\n4. Pay only into official, checked accounts\n5. If you cannot travel, ask a lawyer about a power of attorney\n\nMessage us to talk through your plans.",
         hashtags=["#DubaiInvestment", "#OverseasBuyers", "#DubaiProperty", "#GoldenEraProperties"],
         photo="palm jumeirah")

carousel("car-yield", MARKET, AUD_INV,
         {"kicker": "Investor guide", "headline": "Rental yield,", "accent": "explained simply",
          "body": "How to compare rental income fairly."},
         [("Gross yield", "Yearly rent divided by the purchase price. A quick first look only."),
          ("Net yield", ["Minus service charges", "Minus maintenance", "Minus empty months and fees"]),
          ("Compare like with like", "Same area, similar size, similar building age."),
          ("Use real rents", "Look at recent rental contracts for the same building, not asking prices.")],
         end={"body": "Ask us to run the numbers for a property you like."},
         caption="Rental yield explained:\n\n• Gross yield = yearly rent ÷ price (a quick first look)\n• Net yield takes off service charges, maintenance and empty months\n• Compare like with like\n• Use real, recent rents\n\nPast rents do not guarantee future income. Ask us to look at the numbers for a specific property.",
         hashtags=["#RentalYield", "#DubaiInvestment", "#PropertyInvesting", "#GoldenEraProperties"],
         photo="jbr")

carousel("car-service-charges", EDUCATION, AUD_LAND,
         {"kicker": "Owner guide", "headline": "Service charges,", "accent": "explained",
          "body": "What they are and what to ask."},
         [("What they are", "Yearly charges that pay for running the building and community."),
          ("What they usually cover", ["Cleaning and security", "Lifts, pools and gyms", "Shared repairs and insurance"]),
          ("Where to check", "Ask for the latest approved charge for the building before you buy."),
          ("Why they matter", "They change your real yearly cost, and your net rental income.")],
         end={"body": "We can check the charges for a building you are considering."},
         caption="Service charges, explained: yearly charges for running the building and community, such as cleaning, security, lifts, pools and shared repairs.\n\nAlways check the latest approved charge before you buy. Message us and we can check it for a building you like.",
         hashtags=["#ServiceCharges", "#DubaiProperty", "#PropertyOwners", "#GoldenEraProperties"],
         photo="downtown")

carousel("car-area-marina", LOCATION, AUD_RES,
         {"kicker": "Area guide", "headline": "Dubai Marina", "accent": "in 4 slides",
          "body": "Waterfront living, explained."},
         [("The setting", "Towers around a long waterway, with the Marina Walk promenade."),
          ("Getting around", ["Dubai Tram", "Metro stations nearby", "Sheikh Zayed Road access"]),
          ("On your doorstep", ["JBR beach", "Restaurants and cafés", "Yachts and the waterfront"]),
          ("Who it suits", "People who want an apartment, the beach and city life close together.")],
         end={"body": "Thinking about the Marina? Ask us what fits your budget."},
         caption="Area guide: Dubai Marina. Towers around the waterway, the Marina Walk promenade, the tram and metro nearby, and JBR beach close by.\n\nThinking about living or investing in the Marina? Message us and we will help you compare buildings.",
         hashtags=["#DubaiMarina", "#AreaGuide", "#DubaiProperty", "#GoldenEraProperties"],
         photo="dubai marina")

carousel("car-area-downtown", LOCATION, AUD_RES,
         {"kicker": "Area guide", "headline": "Downtown Dubai", "accent": "in 4 slides",
          "body": "Life around Burj Khalifa."},
         [("The landmarks", ["Burj Khalifa", "The Dubai Mall", "The Dubai Fountain"]),
          ("Getting around", "A metro station serves the area, with quick road links to the business districts."),
          ("Everyday life", "Restaurants, the boulevard, the opera house and events all year."),
          ("Who it suits", "People who want to be at the centre of the city.")],
         end={"body": "Thinking about Downtown? Ask us to compare buildings."},
         caption="Area guide: Downtown Dubai. Home to Burj Khalifa, The Dubai Mall and the Dubai Fountain, with a metro station and quick road links.\n\nThinking about Downtown? Message us and we will help you compare buildings.",
         hashtags=["#DowntownDubai", "#AreaGuide", "#BurjKhalifa", "#GoldenEraProperties"],
         photo="burj khalifa downtown")

carousel("car-area-business-bay", LOCATION, AUD_INV,
         {"kicker": "Area guide", "headline": "Business Bay", "accent": "in 4 slides",
          "body": "Offices, homes and the canal."},
         [("The setting", "Towers along the Dubai Water Canal, next to Downtown."),
          ("A mix of uses", "Offices, hotels and homes side by side."),
          ("Getting around", ["Metro station", "Sheikh Zayed Road", "Al Khail Road"]),
          ("Who it suits", "People who want to live close to work and to Downtown.")],
         end={"body": "Considering Business Bay? Ask us what is available."},
         caption="Area guide: Business Bay. Towers along the Dubai Water Canal next to Downtown, with offices, hotels and homes side by side.\n\nConsidering Business Bay? Message us and we will help you compare.",
         hashtags=["#BusinessBay", "#AreaGuide", "#DubaiProperty", "#GoldenEraProperties"],
         photo="business bay canal")

carousel("car-handover", EDUCATION, AUD_OFF,
         {"kicker": "Handover", "headline": "Getting your keys?", "accent": "Your checklist",
          "body": "What to do before you move in."},
         [("Inspect the home", "Walk through every room and list any defects for the developer to fix."),
          ("Check the final statement", "Confirm every payment and fee before handover."),
          ("Connect utilities", "Set up electricity and water, and any cooling account."),
          ("Building formalities", "Move-in permit, access cards and parking."),
          ("Protect it", "Consider home contents insurance from day one.")],
         end={"body": "We can help you prepare for handover."},
         caption="Getting your keys? Before you move in:\n\n• Inspect the home and list defects\n• Check the final statement\n• Connect utilities\n• Sort the move-in permit, access cards and parking\n• Consider contents insurance\n\nSave this post for your handover day.",
         hashtags=["#Handover", "#NewHome", "#DubaiProperty", "#GoldenEraProperties"],
         photo="dubai creek harbour")

carousel("car-rent-vs-buy", EDUCATION, AUD_RES,
         {"kicker": "Buyer guide", "headline": "Rent or buy?", "accent": "4 questions",
          "body": "There is no single right answer."},
         [("How long will you stay?", "Buying usually makes more sense the longer you plan to stay."),
          ("Are your savings ready?", "Think about the deposit and the purchase costs, not just the price."),
          ("How much flexibility do you need?", "Renting is easier to change if your plans move."),
          ("What would each cost per month?", "Compare rent with mortgage payments plus service charges.")],
         end={"body": "Tell us your plans and we will help you compare."},
         caption="Rent or buy? Four questions to ask yourself:\n\n1. How long will you stay?\n2. Are your savings ready for the deposit and costs?\n3. How much flexibility do you need?\n4. What would each cost per month?\n\nMessage us and we will help you compare for your situation.",
         hashtags=["#RentOrBuy", "#DubaiProperty", "#HomeBuyingTips", "#GoldenEraProperties"],
         photo="emirates hills")

carousel("car-market-template", MARKET, AUD_INV,
         {"kicker": "Market update", "headline": "Dubai property", "accent": "[month] in numbers",
          "body": "Figures from [source], for [period]."},
         [{"layout": "stat", "kicker": "Transactions", "figure": "[number]", "figure_label": "[what it counts, period]",
           "headline": "[one short sentence]", "source_line": "Source: [publisher], [date]. Period: [period]."},
          {"layout": "stat", "kicker": "Value", "figure": "[AED value]", "figure_label": "[what it counts, period]",
           "headline": "[one short sentence]", "source_line": "Source: [publisher], [date]. Period: [period]."},
          ("What it means for you", "[one or two plain sentences, no forecasts]")],
         end={"body": "Ask us how these figures relate to your area."},
         caption="Dubai property in numbers for [period], from [source, date].\n\n[two or three plain sentences]\n\nThese figures describe the past period only. Message us to talk about your area.",
         hashtags=["#DubaiRealEstate", "#MarketUpdate", "#DubaiProperty", "#GoldenEraProperties"],
         photo="sheikh zayed road", template=True)

CAROUSELS = {c["id"]: c for c in C}


# ------------------------------------------------- swipe posts made from the topic library
# Every library idea with three or more points also becomes a swipe post: a cover, the idea
# in a sentence or two, the points, and the last slide. Same reviewed wording as the posters.

POINTS_TITLE = {COMPANY: "How we help", EDUCATION: "What to check", LOCATION: "What to look at",
                MARKET: "Keep in mind"}


def from_topic(t: dict) -> dict | None:
    points = [p for p in t.get("points") or [] if p]
    if len(points) < 3 or t.get("source") or t.get("figure"):
        return None
    head = t["headline"].rstrip()
    points = points[:5]
    body = t.get("body") or ""
    cover = {"kicker": t.get("kicker") or t.get("area") or POINTS_TITLE.get(t["category"], ""), "headline": head,
             "accent": t.get("accent") or f"{len(points)} things to know",
             "body": body if body and len(body) <= 140 else "Swipe through, and save it for later."}
    slides = [{"layout": "cover", "text": cover}]
    for k, p in enumerate(points, 1):     # one idea per slide, in big type
        slides.append({"layout": "step", "text": {"number": f"{k:02d}", "kicker": POINTS_TITLE.get(t["category"], ""),
                                                  "headline": p}})
    slides.append({"layout": "end", "text": {"headline": "Questions?", "accent": "Message us",
                                             "body": f"{t['cta']}: we are happy to help." if t.get("cta") else
                                             "We are happy to help.", "cta": "Save this post"}})
    title = head + (" " + t["accent"] if t.get("accent") else "")
    caption = (t.get("caption") or title) + "\n\nSwipe through, and save this post for later."
    return dict(id=f"car-topic-{t['id']}", category=t["category"], audience=t["audience"], title=title,
                slides=slides, caption=caption, hashtags=list(t.get("hashtags") or []),
                photo=" ".join(str(t.get(k) or "") for k in ("area", "headline", "art")), template=False,
                generated=True)


def _topic_carousels() -> dict:
    from .library import TOPICS
    out = {}
    for t in TOPICS.values():
        c = from_topic(t)
        if c:
            out[c["id"]] = c
    return out


TOPIC_CAROUSELS = _topic_carousels()


def find(cid: str) -> dict | None:
    return CAROUSELS.get(cid) or TOPIC_CAROUSELS.get(cid)
