"""Reviewed starting library of evergreen post ideas.

Rules followed when writing these records:
* informational, plain English, one idea and one call to action each;
* no guaranteed returns, no "best/No.1" superlatives, no tax, visa or legal advice;
* no current prices or yields; the only figures are source-bound and dated
  (see ``source``) and are presented as history, not as a forecast;
* offers such as checklists or walkthroughs are worded as "ask us", so the business
  only promises what it can actually provide.
"""
from __future__ import annotations

# category ids
COMPANY, EDUCATION, LOCATION, MARKET = "company", "education", "location", "market"
CATEGORY_NAMES = {
    COMPANY: "Company & services",
    EDUCATION: "Buyer & investor guide",
    LOCATION: "Location & lifestyle",
    MARKET: "Market explainer",
    "news": "In the news",
    "developer": "Developer project",
    "listing": "Property we have",
    "trust": "Clients & team",
}

AUD_RES = "Resident buyers & families"
AUD_INV = "Local & overseas investors"
AUD_LAND = "Landlords & rental clients"
AUD_OFF = "Off-plan buyers"

T = []


def topic(id, category, audience, headline, *, accent="", kicker="", body="", points=None, cta="", caption="",
          hashtags=(), layouts=(), bgs=(), area="", source=None, figure="", figure_label="", art=""):
    T.append(dict(id=id, category=category, audience=audience, kicker=kicker, headline=headline, accent=accent,
                  body=body, points=list(points or []), cta=cta, caption=caption, hashtags=list(hashtags),
                  layouts=list(layouts), backgrounds=list(bgs), area=area, source=source, figure=figure,
                  figure_label=figure_label, art=art))


# ----------------------------------------------------------------- company (12)
topic("co-why-us", COMPANY, AUD_RES, "Why work with", accent="Golden Era Properties?",
      points=["Local market knowledge", "Clear, honest advice", "Help from search to handover", "Buy, sell, rent or invest"],
      cta="Talk to our team",
      caption="Buying, selling or renting in Dubai is a big decision. Our team keeps the process clear, answers your questions honestly and stays with you from the first viewing to the keys.\n\nMessage us to talk through what you are looking for.",
      hashtags=["#GoldenEraProperties", "#DubaiRealEstate", "#DubaiProperty", "#PropertyAdvice"],
      layouts=["services", "editorial"], bgs=["marble", "arches"])
topic("co-buy-sell-rent", COMPANY, AUD_RES, "Buy. Sell. Rent.", accent="Invest.", kicker="How we can help",
      body="One team for every step of your Dubai property journey.", cta="Tell us what you need",
      caption="Whether you are buying your first home, selling, renting out a property or looking at an investment, we can help you understand your options.\n\nTell us what you need and we will take it from there.",
      hashtags=["#DubaiProperty", "#BuySellRent", "#GoldenEraProperties", "#DubaiHomes"],
      layouts=["skyline", "lifestyle"], bgs=["skyline_dusk", "skyline_night"],
      art="wide illustrative Dubai skyline at golden hour")
topic("co-first-call", COMPANY, AUD_RES, "Not sure where to start?", kicker="Your first conversation",
      body="Tell us your budget range, preferred areas and timing. We will explain the options and the next steps, with no pressure.",
      cta="Start the conversation",
      caption="The first step is simply a conversation. Share your budget range, the areas you like and when you would like to move, and we will explain the options and what happens next.\n\nSend us a message whenever you are ready.",
      hashtags=["#DubaiRealEstate", "#PropertySearch", "#GoldenEraProperties"],
      layouts=["question", "editorial"], bgs=["skyline_day", "waterfront"])
topic("co-sellers", COMPANY, AUD_RES, "Thinking of selling?", accent="Start with a plan.", kicker="For property owners",
      points=["Understand recent comparable sales", "Prepare documents early", "Present the home well", "Agree a clear marketing plan"],
      cta="Ask us about selling",
      caption="Selling goes more smoothly with a plan. We can talk you through comparable sales, the paperwork you will need and how we would market your home.\n\nAsk us about selling your property.",
      hashtags=["#SellYourHome", "#DubaiProperty", "#GoldenEraProperties", "#PropertyOwners"],
      layouts=["checklist", "editorial"], bgs=["geometric", "marble"])
topic("co-landlords", COMPANY, AUD_LAND, "Renting out your property?", kicker="For landlords",
      points=["Finding suitable tenants", "Tenancy paperwork and Ejari", "Renewals and notices", "Day-to-day questions"],
      cta="Ask about landlord support",
      caption="Letting a property involves more than finding a tenant. We can help with tenant search, tenancy paperwork and renewals.\n\nAsk us how we can support you as a landlord.",
      hashtags=["#DubaiLandlords", "#DubaiRentals", "#PropertyManagement", "#GoldenEraProperties"],
      layouts=["services", "checklist"], bgs=["arches", "gold_waves"])
topic("co-tenants", COMPANY, AUD_RES, "Looking for a home to rent?", kicker="For tenants",
      body="Tell us the area, size and move-in date you have in mind, and we will share suitable options.",
      cta="Send us your wish list",
      caption="Renting in Dubai? Share your preferred areas, number of bedrooms and move-in date, and we will look for options that match.\n\nSend us your wish list to get started.",
      hashtags=["#DubaiRent", "#DubaiApartments", "#GoldenEraProperties", "#HomeSearch"],
      layouts=["lifestyle", "skyline"], bgs=["waterfront", "skyline_dusk"],
      art="calm illustrative residential street with palm trees at sunset")
topic("co-overseas", COMPANY, AUD_INV, "Buying from overseas?", kicker="International buyers",
      body="We can explain the process step by step and keep you updated wherever you are.",
      cta="Ask how it works",
      caption="Many buyers start their Dubai property search from abroad. We can explain the buying steps, the documents usually involved and how we keep you updated remotely.\n\nAsk us how it works for you.",
      hashtags=["#InvestInDubai", "#DubaiProperty", "#OverseasBuyers", "#GoldenEraProperties"],
      layouts=["question", "skyline"], bgs=["skyline_night", "skyline_dusk"])
topic("co-offplan-help", COMPANY, AUD_OFF, "Exploring off-plan projects?", kicker="Off-plan support",
      points=["Compare developers and projects", "Understand the payment plan", "Know the handover timeline", "Check registration details"],
      cta="Ask us about off-plan",
      caption="Off-plan projects can look similar on paper. We can help you compare developers, payment plans and timelines, and show you what to check before committing.\n\nAsk us about off-plan options.",
      hashtags=["#OffPlanDubai", "#DubaiProperty", "#GoldenEraProperties", "#NewLaunch"],
      layouts=["checklist", "services"], bgs=["geometric", "arches"])
topic("co-transparent", COMPANY, AUD_RES, "Clear answers,", accent="no surprises.", kicker="How we work",
      body="We explain fees, timelines and paperwork up front, so you can decide with confidence.",
      cta="Ask us anything",
      caption="We believe good property advice starts with clear explanations: what fees to expect, how long each step takes and what paperwork is involved.\n\nAsk us anything about your next move.",
      hashtags=["#DubaiRealEstate", "#PropertyAdvice", "#GoldenEraProperties"],
      layouts=["editorial", "lifestyle"], bgs=["marble", "skyline_day"])
topic("co-viewings", COMPANY, AUD_RES, "Book a viewing", accent="at a time that suits you.",
      body="We arrange viewings around your schedule and help you compare what you see.",
      cta="Request a viewing",
      caption="Seeing a property in person makes all the difference. Tell us the homes or areas you are interested in and we will arrange viewings around your schedule.\n\nRequest a viewing today.",
      hashtags=["#DubaiHomes", "#PropertyViewing", "#GoldenEraProperties", "#DubaiLiving"],
      layouts=["skyline", "lifestyle"], bgs=["skyline_dusk", "waterfront"])
topic("co-questions", COMPANY, AUD_RES, "Have a property question?", kicker="Ask us",
      body="Send us your question. We may answer the most common ones in a future post, without names.",
      cta="Send your question",
      caption="Got a question about buying, renting or selling in Dubai? Send it to us. We answer every message, and we may cover common questions in future posts (always without names).",
      hashtags=["#PropertyQuestions", "#DubaiRealEstate", "#GoldenEraProperties"],
      layouts=["question", "editorial"], bgs=["dunes", "skyline_day"])
topic("co-team", COMPANY, AUD_RES, "Your Dubai property team", kicker="About us",
      body="Golden Era Properties LLC helps residents and investors buy, sell, rent and invest in Dubai.",
      cta="Say hello",
      caption="Golden Era Properties LLC is a Dubai real estate company helping residents and investors buy, sell, rent and invest.\n\nSay hello and tell us how we can help.",
      hashtags=["#GoldenEraProperties", "#DubaiRealEstate", "#DubaiProperty"],
      layouts=["lifestyle", "editorial"], bgs=["skyline_night", "arches"])

# -------------------------------------------------------------- education (12)
topic("ed-offplan-vs-ready", EDUCATION, AUD_OFF, "Off-plan or ready?", accent="Know the difference.", kicker="Buyer guide",
      points=["Off-plan: pay in stages, wait for handover", "Ready: move in or rent out sooner", "Compare total cost, not just price", "Check timelines and service charges"],
      cta="Ask us to compare both",
      caption="Off-plan and ready properties suit different plans. Off-plan usually means paying in stages and waiting for handover; ready means you can move in or rent out sooner.\n\nAsk us to compare both options for your situation.",
      hashtags=["#OffPlanVsReady", "#DubaiProperty", "#BuyerGuide", "#GoldenEraProperties"],
      layouts=["checklist", "insight"], bgs=["geometric", "skyline_dusk"])
topic("ed-buying-steps", EDUCATION, AUD_RES, "Buying in Dubai:", accent="the main steps", kicker="Buyer guide",
      points=["Set your budget and finance", "Shortlist and view", "Agree terms and sign the agreement", "Transfer at the Dubai Land Department trustee"],
      cta="Ask us for a buyer checklist",
      caption="Buying a property in Dubai follows a clear sequence: budget and finance, shortlisting and viewings, agreeing terms, then transfer of ownership.\n\nAsk us for a simple buyer checklist.",
      hashtags=["#BuyingInDubai", "#DubaiProperty", "#FirstHome", "#GoldenEraProperties"],
      layouts=["checklist", "editorial"], bgs=["marble", "arches"])
topic("ed-costs", EDUCATION, AUD_RES, "Budget for more", accent="than the price.", kicker="Buyer guide",
      body="Registration fees, agency fees, mortgage costs and service charges can all apply. Ask for a written breakdown before you commit.",
      cta="Ask us about buying costs",
      caption="The purchase price is not the only cost. Registration and transfer fees, agency fees, mortgage-related costs and service charges may apply depending on the property.\n\nAsk us for an up-to-date breakdown for the property you are considering.",
      hashtags=["#BuyingCosts", "#DubaiProperty", "#BuyerGuide", "#GoldenEraProperties"],
      layouts=["insight", "editorial"], bgs=["geometric", "gold_waves"])
topic("ed-developer-checks", EDUCATION, AUD_OFF, "Before you buy off-plan,", accent="check the basics.", kicker="Due diligence",
      points=["Developer track record", "Project registration details", "Escrow account information", "Handover date and conditions", "Payment plan terms in writing"],
      cta="Ask us what to check",
      caption="A little homework before buying off-plan goes a long way: the developer's track record, project registration, escrow details, the handover date and the payment plan terms.\n\nAsk us what to check for a specific project.",
      hashtags=["#OffPlanDubai", "#DueDiligence", "#DubaiProperty", "#GoldenEraProperties"],
      layouts=["checklist", "services"], bgs=["geometric", "arches"])
topic("ed-service-charges", EDUCATION, AUD_INV, "What are service charges?", kicker="Owner guide",
      body="Owners pay yearly charges for building upkeep and shared facilities. They vary by building, so check them before you buy.",
      cta="Ask us to check a building",
      caption="Service charges cover the upkeep of shared areas and facilities, and they vary from building to building. Checking them early helps you understand the true cost of owning.\n\nAsk us to look into a building you are interested in.",
      hashtags=["#ServiceCharges", "#DubaiProperty", "#OwnerGuide", "#GoldenEraProperties"],
      layouts=["question", "editorial"], bgs=["skyline_day", "marble"])
topic("ed-mortgage", EDUCATION, AUD_RES, "Planning to use a mortgage?", kicker="Finance basics",
      points=["Get a pre-approval early", "Know your down payment", "Compare total cost, not just the rate", "Allow time for valuation"],
      cta="Ask us about next steps",
      caption="If you plan to use a mortgage, a pre-approval early in your search helps you shop with confidence. Ask your bank about the down payment, total costs and valuation timing.\n\nWe can explain how the mortgage steps fit into the buying process.",
      hashtags=["#DubaiMortgage", "#HomeBuying", "#DubaiProperty", "#GoldenEraProperties"],
      layouts=["checklist", "neighbourhood"], bgs=["marble", "waterfront"])
topic("ed-handover", EDUCATION, AUD_OFF, "Getting ready for handover", kicker="Off-plan owners",
      points=["Book your snagging inspection", "Check final payments", "Arrange utilities", "Keep every document"],
      cta="Ask us about handover",
      caption="Handover is exciting, and a little preparation helps: inspect the unit for snags, confirm final payments, arrange utilities and keep copies of every document.\n\nAsk us what to expect at handover.",
      hashtags=["#Handover", "#OffPlanDubai", "#NewHome", "#GoldenEraProperties"],
      layouts=["checklist", "services"], bgs=["arches", "gold_waves"])
topic("ed-rent-vs-buy", EDUCATION, AUD_RES, "Rent or buy?", accent="It depends on your plans.", kicker="Buyer guide",
      body="How long you plan to stay, your deposit and your monthly budget all matter. There is no one right answer.",
      cta="Talk it through with us",
      caption="Renting and buying both have advantages. Your time horizon, savings and monthly budget all play a part, and there is no one right answer for everyone.\n\nTalk it through with us and we will explain the trade-offs.",
      hashtags=["#RentOrBuy", "#DubaiProperty", "#DubaiLiving", "#GoldenEraProperties"],
      layouts=["question", "lifestyle"], bgs=["skyline_dusk", "skyline_day"])
topic("ed-documents", EDUCATION, AUD_INV, "Documents to keep ready", kicker="Buyer guide",
      points=["Passport copy", "Proof of funds or finance approval", "Signed agreements", "Payment receipts"],
      cta="Ask us for the full list",
      caption="Having your paperwork ready makes each step faster. Requirements vary by transaction, so ask us for the list that applies to you.",
      hashtags=["#BuyerGuide", "#DubaiProperty", "#PropertyDocuments", "#GoldenEraProperties"],
      layouts=["checklist", "editorial"], bgs=["marble", "geometric"])
topic("ed-tenancy", EDUCATION, AUD_LAND, "Renewing a tenancy?", kicker="Landlords & tenants",
      body="Check the notice periods in your contract and the official rental index before agreeing a new rent.",
      cta="Ask us about renewals",
      caption="Tenancy renewals go more smoothly when both sides know the notice periods in the contract and refer to the official rental index.\n\nAsk us if you would like help with a renewal.",
      hashtags=["#DubaiRentals", "#TenancyRenewal", "#DubaiLandlords", "#GoldenEraProperties"],
      layouts=["editorial", "question"], bgs=["skyline_day", "arches"])
topic("ed-investor-questions", EDUCATION, AUD_INV, "Investing?", accent="Ask these questions first.", kicker="Investor guide",
      points=["What is my total cost to own?", "Who will rent it, and for how long?", "What are the service charges?", "How easy is it to resell?"],
      cta="Ask us to help you compare",
      caption="Before investing, compare total ownership cost, likely tenant demand, service charges and resale prospects. Past performance does not tell you what will happen next.\n\nAsk us to help you compare options.",
      hashtags=["#InvestInDubai", "#PropertyInvestment", "#DubaiProperty", "#GoldenEraProperties"],
      layouts=["checklist", "question"], bgs=["geometric", "dunes"])
topic("ed-verify-ads", EDUCATION, AUD_RES, "Check before you trust an advert", kicker="Buyer tip",
      body="Property adverts in Dubai can carry an official QR code. Scan it to see the advert's registered details.",
      cta="Ask us how to check",
      caption="Many property adverts in Dubai carry an official QR code you can scan to check the advert's registered details. It is a quick way to verify what you are looking at.\n\nAsk us how to check a listing.",
      hashtags=["#BuyerTip", "#DubaiRealEstate", "#VerifiedListings", "#GoldenEraProperties"],
      layouts=["insight", "editorial"], bgs=["gold_waves", "marble"])

# ---------------------------------------------------------- location (8)
topic("lo-metro", LOCATION, AUD_RES, "Living near the Metro", kicker="Neighbourhood guide",
      points=["Walking distance to a station", "Parking and access", "Noise at different times"],
      cta="Ask us about areas on the line", area="Commuter living",
      caption="Being close to the Metro can make daily life easier. When comparing homes, check the walking distance to the station, parking and noise at different times of day.\n\nAsk us about areas along the line.",
      hashtags=["#DubaiMetro", "#DubaiLiving", "#CommuterLife", "#GoldenEraProperties"],
      layouts=["neighbourhood"], bgs=["skyline_day", "skyline_night"],
      art="illustrative modern elevated metro line passing through a city at dusk")
topic("lo-family", LOCATION, AUD_RES, "Choosing a family community", kicker="Neighbourhood guide",
      points=["Commute to school and work", "Parks and play areas", "Shops and clinics nearby"],
      cta="Tell us what matters to you", area="Family living",
      caption="For families, the right community often matters as much as the home: the school and work commute, parks and everyday shops.\n\nTell us what matters most and we will suggest areas to look at.",
      hashtags=["#FamilyHome", "#DubaiCommunities", "#DubaiLiving", "#GoldenEraProperties"],
      layouts=["neighbourhood", "lifestyle"], bgs=["waterfront", "skyline_day"],
      art="illustrative green family community park with palm trees and low-rise homes")
topic("lo-waterfront", LOCATION, AUD_RES, "Waterfront living", accent="Questions to ask", kicker="Lifestyle",
      body="Views, access to the promenade, parking and service charges vary from building to building.",
      cta="Ask us about waterfront homes",
      caption="Waterfront homes are popular for their views and promenades. It is worth comparing access, parking and service charges building by building.\n\nAsk us about waterfront homes that fit your plans.",
      hashtags=["#WaterfrontLiving", "#DubaiLiving", "#DubaiHomes", "#GoldenEraProperties"],
      layouts=["lifestyle", "skyline"], bgs=["waterfront", "skyline_dusk"],
      art="illustrative calm waterfront promenade with palm trees at golden hour")
topic("lo-marina", LOCATION, AUD_INV, "Dubai Marina", accent="what to consider", kicker="Area spotlight", area="Dubai Marina",
      points=["Building age and upkeep", "View and floor level", "Service charges"],
      cta="Ask us about the Marina",
      caption="Dubai Marina offers waterfront high-rise living. Buildings differ in age, upkeep, views and service charges, so compare carefully.\n\nAsk us about current options in the Marina.",
      hashtags=["#DubaiMarina", "#DubaiProperty", "#AreaGuide", "#GoldenEraProperties"],
      layouts=["neighbourhood"], bgs=["skyline_night", "waterfront"],
      art="illustrative marina with high-rise towers and boats at night")
topic("lo-downtown", LOCATION, AUD_INV, "Downtown Dubai", accent="what to consider", kicker="Area spotlight", area="Downtown Dubai",
      points=["Busy central location", "Event days and traffic", "Building facilities"],
      cta="Ask us about Downtown",
      caption="Downtown Dubai puts you at the centre of the city. Think about event-day traffic, building facilities and the view you want.\n\nAsk us about current options Downtown.",
      hashtags=["#DowntownDubai", "#DubaiProperty", "#AreaGuide", "#GoldenEraProperties"],
      layouts=["neighbourhood", "skyline"], bgs=["skyline_dusk", "skyline_night"])
topic("lo-commute", LOCATION, AUD_RES, "Test the commute", accent="before you commit.", kicker="Viewing tip",
      body="Try the journey to work or school at rush hour. It can change how an area feels day to day.",
      cta="Ask us to plan viewings",
      caption="A home can look perfect on a weekend visit. Try your work or school commute at rush hour before you decide.\n\nAsk us to plan viewings around the times that matter to you.",
      hashtags=["#ViewingTips", "#DubaiLiving", "#HomeSearch", "#GoldenEraProperties"],
      layouts=["editorial", "question"], bgs=["skyline_day", "dunes"])
topic("lo-amenities", LOCATION, AUD_RES, "What is nearby matters", kicker="Lifestyle",
      points=["Groceries and pharmacies", "Gyms and pools", "Parks and walking routes", "Healthcare access"],
      cta="Tell us your must-haves",
      caption="Everyday convenience makes a big difference. List your must-haves, from groceries to gyms and parks, and use them to compare areas.\n\nTell us your must-haves and we will suggest areas to explore.",
      hashtags=["#DubaiLiving", "#Community", "#HomeSearch", "#GoldenEraProperties"],
      layouts=["services", "lifestyle"], bgs=["arches", "waterfront"])
topic("lo-new-areas", LOCATION, AUD_OFF, "Considering a newer area?", kicker="Area guide",
      points=["What is built today vs planned", "Road and transport access now", "Expected timelines for facilities"],
      cta="Ask us about newer areas", area="Growing communities",
      caption="Newer communities can offer more choice. Separate what is already built from what is planned, and check current access and facility timelines.\n\nAsk us about newer areas you are curious about.",
      hashtags=["#NewCommunities", "#DubaiProperty", "#OffPlanDubai", "#GoldenEraProperties"],
      layouts=["neighbourhood", "checklist"], bgs=["dunes", "skyline_day"])

# ------------------------------------------------------------ market (8)
DLD_2025 = {"publisher": "Dubai Land Department", "title": "Dubai Real Estate Market Annual Data Review 2025",
            "url": "https://dubailand.gov.ae/en/open-data/research/dubai-real-estate-market-annual-data-review-2025",
            "period": "Calendar year 2025", "published": "", "kind": "historical"}
DLD_Q1_2026 = {"publisher": "Dubai Land Department",
               "title": "Dubai's real estate transactions surge 31% to reach AED 252 billion in Q1 2026",
               "url": "https://dubailand.gov.ae/en/news-media/dubai-s-real-estate-transactions-surge-31-to-reach-aed-252-billion-in-q1-2026",
               "period": "Q1 2026", "published": "2026-04-09", "kind": "historical"}

topic("mk-2025-review", MARKET, AUD_INV, "Dubai property in 2025:", accent="a look back", kicker="Market history",
      figure="270,328", figure_label="Transactions recorded in 2025 (DLD annual review)",
      body="This describes 2025. It is history, not a forecast.",
      cta="Ask us what it means for you", source=DLD_2025,
      caption="According to the Dubai Land Department's 2025 annual review, 270,328 real estate transactions were recorded in 2025, worth about AED 917 billion in total. These figures describe last year, not what will happen next.\n\nAsk us what the trends could mean for your plans.",
      hashtags=["#DubaiRealEstate", "#MarketUpdate", "#DLD", "#GoldenEraProperties"],
      layouts=["insight"], bgs=["geometric", "gold_waves"])
topic("mk-q1-2026", MARKET, AUD_INV, "Q1 2026 in numbers", kicker="Market history",
      figure="AED 252bn", figure_label="Transaction value, Q1 2026 (DLD)",
      body="Reported by the Dubai Land Department in April 2026 for January to March 2026.",
      cta="Ask us for the latest picture", source=DLD_Q1_2026,
      caption="The Dubai Land Department reported AED 252 billion of real estate transactions in the first quarter of 2026. This refers to January to March 2026; newer figures may now be available.\n\nAsk us for the latest picture.",
      hashtags=["#DubaiRealEstate", "#MarketUpdate", "#Q12026", "#GoldenEraProperties"],
      layouts=["insight"], bgs=["gold_waves", "geometric"])
topic("mk-period-vs-date", MARKET, AUD_INV, "Reading market headlines", accent="check the period", kicker="Market explainer",
      body="A report published this month may describe last quarter or last year. Always check which period the numbers cover.",
      cta="Ask us to explain a report",
      caption="Market headlines often mix up when a report was published and which period it describes. A report released today may cover last quarter or last year.\n\nAsk us to explain any report you have seen.",
      hashtags=["#MarketExplained", "#DubaiRealEstate", "#PropertyData", "#GoldenEraProperties"],
      layouts=["insight", "editorial"], bgs=["geometric", "marble"])
topic("mk-averages", MARKET, AUD_INV, "Why averages can mislead", kicker="Market explainer",
      points=["Different areas move differently", "New launches can skew totals", "One building can differ from the next"],
      cta="Ask us about a specific area",
      caption="City-wide averages are a starting point, not an answer. Areas, property types and even neighbouring buildings can behave very differently.\n\nAsk us about the specific area you are considering.",
      hashtags=["#MarketExplained", "#DubaiProperty", "#PropertyData", "#GoldenEraProperties"],
      layouts=["checklist", "insight"], bgs=["gold_waves", "geometric"])
topic("mk-total-value", MARKET, AUD_INV, "Transactions vs value", accent="two different things", kicker="Market explainer",
      body="The number of deals and their total value can move differently. Large sales can lift value without more deals.",
      cta="Ask us to explain the data",
      caption="Reports often quote both the number of transactions and their total value. They can move differently: a few large sales can lift the total value without more deals happening.\n\nAsk us to explain the latest data.",
      hashtags=["#MarketExplained", "#DubaiRealEstate", "#PropertyData", "#GoldenEraProperties"],
      layouts=["insight", "question"], bgs=["geometric", "skyline_night"])
topic("mk-offplan-share", MARKET, AUD_OFF, "Off-plan in the headlines", kicker="Market explainer",
      body="Off-plan sales are recorded when contracts are registered, long before handover. Keep that timing in mind when reading reports.",
      cta="Ask us about off-plan timing",
      caption="Off-plan sales appear in reports when contracts are registered, often years before the homes are completed. Keep that timing in mind when reading market news.\n\nAsk us how off-plan timing works.",
      hashtags=["#OffPlanDubai", "#MarketExplained", "#DubaiProperty", "#GoldenEraProperties"],
      layouts=["insight", "editorial"], bgs=["gold_waves", "arches"])
topic("mk-rental-index", MARKET, AUD_LAND, "Know the rental index", kicker="Market explainer",
      body="Dubai's official rental index helps landlords and tenants discuss rent changes at renewal. Check the current version before you agree.",
      cta="Ask us to check a rent",
      caption="Dubai's official rental index is a useful reference when landlords and tenants discuss rent at renewal. Always check the current version before agreeing.\n\nAsk us to help you check a rent.",
      hashtags=["#DubaiRent", "#RentalIndex", "#DubaiLandlords", "#GoldenEraProperties"],
      layouts=["insight", "question"], bgs=["geometric", "dunes"])
topic("mk-infrastructure", MARKET, AUD_RES, "Planned vs completed", accent="read infrastructure news carefully", kicker="Market explainer",
      body="Announcements, construction and opening are different stages. Check which stage a project is at and its expected dates.",
      cta="Ask us about an area's plans",
      caption="Infrastructure news is exciting, but an announced project is not the same as a finished one. Check which stage it has reached and its expected dates.\n\nAsk us about the plans for an area you like.",
      hashtags=["#DubaiInfrastructure", "#MarketExplained", "#DubaiProperty", "#GoldenEraProperties"],
      layouts=["editorial", "insight"], bgs=["skyline_day", "geometric"])

TOPICS = {t["id"]: t for t in T}


def counts() -> dict:
    out: dict[str, int] = {}
    for t in T:
        out[t["category"]] = out.get(t["category"], 0) + 1
    return out
