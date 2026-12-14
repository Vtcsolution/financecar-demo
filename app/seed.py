"""Sample data, so the demo looks alive: 40 leads, 30 businesses with one email campaign, 5 calls, WhatsApp chats, estimates.

Leads, calls and chats are made again each day (so "today" always has new leads). Businesses, other dealers' prices and past sales are made once.
Every name, number and price here is made up. Sample emails go to example.com addresses, which never leave the server.
"""

import json
import random
import secrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import crm, pricing
from . import stock as K
from .crm import utcnow
from .models import Business, Call, Campaign, Email, Estimate, Event, Lead, Listing, Message, Report, Sale, TestDrive

NAMES = ("Ahmed Al Mansoori", "Fatima Hassan", "Rajesh Kumar", "Maria Santos", "Omar Khalid", "John Miller", "Aisha Rahman", "Mohammed Saeed", "Priya Nair", "Ali Raza",
         "Sara Ibrahim", "David Chen", "Khalid Al Suwaidi", "Noura Al Zaabi", "Imran Sheikh", "Elena Petrova", "Yusuf Demir", "Hassan Jaber", "Layla Haddad", "Vikram Singh",
         "Tariq Mahmood", "Mona Farouk", "James Wilson", "Abdullah Al Hashmi", "Zainab Qureshi", "Carlos Mendes", "Huda Salem", "Faisal Al Marri", "Nadia Karim", "Bilal Ahmed",
         "Sophie Laurent", "Rashid Al Nuaimi", "Anjali Mehta", "Hamza Yousef", "Reem Al Falasi", "Peter Novak", "Salma Aziz", "Waleed Darwish", "Grace Okafor", "Majid Al Blooshi")
STAGES = ["new"] * 9 + ["contacted"] * 9 + ["hot"] * 6 + ["test_drive"] * 6 + ["offer"] * 4 + ["won"] * 4 + ["lost"] * 2
SELL = ("2019 Nissan Patrol, 110,000 km, good, GCC", "2020 Tesla Model 3, 72,000 km, good, GCC", "2018 BMW 5 Series, 98,000 km, fair, GCC",
        "2021 Audi A6, 61,000 km, excellent, GCC", "2020 BMW X5, 84,000 km, good, import", "2022 Tesla Model Y, 35,000 km, excellent, GCC",
        "2019 Audi e-tron, 90,000 km, good, GCC", "2021 Nissan Leaf, 40,000 km, good, GCC")
WHY = {"hot": ("Wants a test drive this week, budget fits", "Ready to buy this month, asked for the final price", "Wants to sell this week, car details complete"),
       "warm": ("Interested, still comparing two cars", "Asked for photos, no date yet", "Will decide after salary day"),
       "cold": ("Only asking prices", "Budget far below our stock", "Stopped replying after the first answer")}
SOURCE_MIX = ["WhatsApp"] * 15 + ["Phone call"] * 8 + ["Instagram"] * 6 + ["Website"] * 5 + ["Facebook ad"] * 3 + ["Walk-in"] * 2 + ["Referral"]

# name, kind, city, area, lat, lng
BUSINESSES = (
    ("Desert Line Rent A Car", "rental", "Dubai", "Al Quoz", 25.137, 55.228), ("Marina Wheels Car Rental", "rental", "Dubai", "Jumeirah Lake Towers", 25.069, 55.142),
    ("Creek Drive Rent A Car", "rental", "Dubai", "Deira", 25.271, 55.312), ("Gulf Fleet Leasing", "leasing", "Dubai", "Business Bay", 25.186, 55.272),
    ("Emirates Road Leasing", "leasing", "Dubai", "Al Garhoud", 25.240, 55.345), ("Bay Tower Trading LLC", "office", "Dubai", "Business Bay", 25.184, 55.266),
    ("Zabeel Logistics", "office", "Dubai", "Sheikh Zayed Road", 25.211, 55.275), ("Al Quoz Auto Care", "garage", "Dubai", "Al Quoz", 25.131, 55.236),
    ("Barsha Motor Works", "garage", "Dubai", "Al Barsha", 25.113, 55.200), ("Ras Al Khor Motors", "dealer", "Dubai", "Ras Al Khor", 25.180, 55.352),
    ("Prime Auto Gallery", "dealer", "Dubai", "Ras Al Khor", 25.176, 55.358), ("City Star Used Cars", "dealer", "Dubai", "Deira", 25.268, 55.320),
    ("Capital Rent A Car", "rental", "Abu Dhabi", "Al Nahyan", 24.468, 54.385), ("Corniche Car Rental", "rental", "Abu Dhabi", "Khalidiyah", 24.470, 54.350),
    ("Reem Island Rentals", "rental", "Abu Dhabi", "Al Reem Island", 24.495, 54.403), ("Falcon Fleet Leasing", "leasing", "Abu Dhabi", "Airport Road", 24.440, 54.420),
    ("Mussafah Trading Group", "office", "Abu Dhabi", "Mussafah", 24.357, 54.500), ("Al Reem Consulting", "office", "Abu Dhabi", "Al Reem Island", 24.498, 54.408),
    ("Mussafah Auto Garage", "garage", "Abu Dhabi", "Mussafah", 24.350, 54.508), ("Capital Motors Used Cars", "dealer", "Abu Dhabi", "Mussafah", 24.362, 54.494),
    ("Khalidiyah Car Showroom", "dealer", "Abu Dhabi", "Khalidiyah", 24.474, 54.356), ("Majaz Rent A Car", "rental", "Sharjah", "Al Majaz", 25.325, 55.385),
    ("Nahda Wheels Rental", "rental", "Sharjah", "Al Nahda", 25.300, 55.375), ("Sharjah Express Rent A Car", "rental", "Sharjah", "Abu Shagara", 25.337, 55.400),
    ("Northern Fleet Leasing", "leasing", "Sharjah", "Al Majaz", 25.328, 55.380), ("Al Khan Shipping Office", "office", "Sharjah", "Al Khan", 25.330, 55.370),
    ("Sahara Facilities Management", "office", "Sharjah", "Industrial Area", 25.320, 55.415), ("Industrial Area Garage", "garage", "Sharjah", "Industrial Area", 25.316, 55.420),
    ("Abu Shagara Auto Service", "garage", "Sharjah", "Abu Shagara", 25.339, 55.404), ("Souq Al Haraj Motors", "dealer", "Sharjah", "Souq Al Haraj", 25.300, 55.470),
)
# base sold price in AED for a 2021 car with 50,000 km, GCC specs
MARKET = (("Tesla", "Model 3", 100000), ("Tesla", "Model Y", 132000), ("Tesla", "Model S", 208000), ("BMW", "5 Series", 142000), ("BMW", "X5", 198000),
          ("Audi", "A6", 121000), ("Audi", "e-tron", 136000), ("Nissan", "Patrol", 192000), ("Nissan", "Leaf", 56000), ("Nissan", "Altima", 61000))
PITCH = {"rental": "we supply electric and used cars for rental fleets, and we buy the cars you retire", "leasing": "we supply cars for lease fleets and buy the ones coming off contract",
         "office": "we help companies with cars for the business and staff, and buy company cars you no longer need", "garage": "your customers often want to sell a car or need another one",
         "dealer": "we trade stock with other dealers, mostly electric cars"}
REPLIES = ("Thanks for reaching out. We are replacing eight cars in January, please send what you have.", "Interested. Can someone call me on Sunday morning?",
           "We have five sedans coming off lease next month. What would you pay?", "Please send your stock list for electric cars.")
TALK = (
    ("inbound", 0, 148, "hot", "Wants a test drive tomorrow and has the budget", True,
     "The caller asked about the white Tesla Model 3 Long Range. The AI gave the price and km and booked a test drive for tomorrow afternoon. The team should have the car charged and ready.",
     "Agent: Thank you for calling Finance Car. I am Noor, the AI assistant. Are you looking to buy a car, or to sell yours?\nUser: Buy. Do you still have the white Tesla Model 3?\nAgent: Yes, the 2022 Model 3 Long Range is available. It has 38,000 kilometres and the price is one hundred and nineteen thousand dirhams.\nUser: Good. Can I drive it tomorrow?\nAgent: Yes. Tomorrow I have four p.m. or five p.m. Which one suits you?\nUser: Four.\nAgent: May I have your name and mobile number?\nUser: {name}, {phone}.\nAgent: Thank you. Your test drive is booked for tomorrow at four p.m. at our showroom. Please bring your driving licence and Emirates ID."),
    ("inbound", 1, 121, "warm", "Wants to sell, will bring the car next week", False,
     "The caller wants to sell a 2019 Nissan Patrol. The AI took the details and gave an early estimate. The caller will bring the car for inspection next week; the team should call to fix a day.",
     "Agent: Thank you for calling Finance Car. I am Noor, the AI assistant. Are you looking to buy a car, or to sell yours?\nUser: I want to sell my Patrol.\nAgent: Sure. Which year is it, and how many kilometres?\nUser: 2019, about 110,000.\nAgent: How is the condition, and is it GCC specs or imported?\nUser: Good condition, GCC.\nAgent: Thank you. An early estimate is in the range our system gives for similar cars; the final offer comes after our team inspects it. When could you bring it?\nUser: Maybe next week.\nAgent: Fine. May I have your name and number so the team can fix a day?\nUser: {name}, {phone}."),
    ("outbound", 2, 96, "hot", "Asked for the final price and wants to come on Saturday", True,
     "The AI called the lead about the BMW i4. The lead asked about range and service history and agreed to a Saturday test drive. The team should prepare the service records.",
     "Agent: Hi, this is Noor, the AI assistant from Finance Car in Dubai. I am calling about the BMW i4. Is now a good time for a quick word?\nUser: Yes, go ahead.\nAgent: The 2022 i4 eDrive40 is still available, with 29,000 kilometres. Would you like to see it?\nUser: What is the range?\nAgent: About 590 kilometres. The service history is shown at the showroom.\nUser: OK, I can come Saturday.\nAgent: Saturday at eleven a.m. is open. Shall I book it?\nUser: Yes please."),
    ("outbound", 3, 64, "cold", "Already bought another car", False,
     "The AI called the lead about the Audi A6. The lead has already bought a car elsewhere. No follow-up is needed.",
     "Agent: Hi, this is Noor, the AI assistant from Finance Car in Dubai. I am calling about the Audi A6. Is now a good time for a quick word?\nUser: Oh, I already bought a car last week.\nAgent: Congratulations. If you ever want to sell or change it, we are here. Have a good day.\nUser: Thanks, bye."),
    ("inbound", 4, 133, "warm", "Comparing two electric cars, no date yet", False,
     "The caller compared the Tesla Model Y and the Audi e-tron. The AI gave both prices and offered a test drive. The caller wants to talk to their family first; the team should follow up in two days.",
     "Agent: Thank you for calling Finance Car. I am Noor, the AI assistant. Are you looking to buy a car, or to sell yours?\nUser: I want an electric SUV. What do you have?\nAgent: We have a 2023 Tesla Model Y Long Range at one hundred and fifty nine thousand dirhams, and a 2021 Audi e-tron 55 quattro at one hundred and thirty nine thousand dirhams.\nUser: Which has more range?\nAgent: I do not have the exact range of the e-tron here, so I will ask the sales team. Would you like to test drive both?\nUser: Let me talk to my wife first.\nAgent: Of course. May I save your name and number so we can send you the details?\nUser: {name}, {phone}."),
)


def _phone(i: int) -> str:
    return f"+97150555{100 + i:04d}"


def _static(db: Session, rnd: random.Random) -> None:
    """Made once: the 30 businesses, other dealers' asking prices, and our own past sales."""
    if db.scalar(select(Business.id).where(Business.sample.is_(True))) is not None:
        return
    for i, (name, kind, city, area, lat, lng) in enumerate(BUSINESSES):
        slug = "".join(ch for ch in name.lower() if ch.isalnum())
        db.add(Business(sample=True, key=f"sample:{slug}", name=name, kind=kind, city=city, area=area, address=f"{area}, {city}", phone=f"+9714555{2000 + i}",
                        website="", email=f"info@{slug}.example.com", lat=lat, lng=lng, source="sample", scanned=True, site_note="", status="new", reply=""))
    dealers = [b[0] for b in BUSINESSES if b[1] == "dealer"]
    for make, model, base in MARKET:
        for n in range(9):
            year = rnd.choice((2019, 2020, 2020, 2021, 2021, 2022, 2022, 2023))
            km = max(8000, 50000 + (2021 - year) * 18000 + rnd.randint(-12000, 12000))
            fair = base * (1 + pricing.PER_YEAR * (year - 2021)) * (1 - pricing.PER_10K * (km - 50000) / 10000) * rnd.uniform(0.95, 1.05)
            if n < 6:
                price = fair / pricing.ASKING * (1.45 if n == 5 and model in {"Model 3", "Patrol", "A6"} else 1)   # one dealer asks far too much
                db.add(Listing(sample=True, dealer=rnd.choice(dealers), make=make, model=model, year=year, km=round(km, -3), price=round(price, -3), url=""))
            else:
                db.add(Sale(sample=True, make=make, model=model, year=year, km=round(km, -3), price=int(round(fair / 500) * 500), spec="gcc",
                            sold_on=(K.now().date() - timedelta(days=rnd.randint(10, 150))).isoformat()))
    db.flush()


def _clear(db: Session) -> None:
    ids = list(db.scalars(select(Lead.id).where(Lead.sample.is_(True))))
    if ids:
        db.execute(delete(Event).where(Event.lead_id.in_(ids)))
    db.execute(delete(Message).where(Message.thread.like("sample:%")))
    for model in (Lead, TestDrive, Call, Estimate):
        db.execute(delete(model).where(model.sample.is_(True)))
    for c in list(db.scalars(select(Campaign).where(Campaign.sample.is_(True)))):
        db.execute(delete(Email).where(Email.campaign_id == c.id))
        db.delete(c)
    db.flush()


def _leads(db: Session, rnd: random.Random) -> list[Lead]:
    now, out = utcnow(), []
    sources = SOURCE_MIX[:]
    rnd.shuffle(sources)
    for i, name in enumerate(NAMES):
        stage = STAGES[i]
        seller = i % 10 in (3, 7, 9)
        car = SELL[i % len(SELL)] if seller else rnd.choice(K.CARS)["title"]
        heat = {"new": rnd.choice(("", "warm", "cold")), "contacted": rnd.choice(("warm", "warm", "cold")), "hot": "hot", "test_drive": rnd.choice(("hot", "hot", "warm")),
                "offer": "hot", "won": "hot", "lost": "cold"}[stage]
        age = timedelta(hours=rnd.uniform(0.3, 9)) if i < 7 else timedelta(days=rnd.uniform(1, 13) if stage not in {"new", "contacted"} else rnd.uniform(0.6, 4))
        lead = Lead(sample=True, kind="seller" if seller else "buyer", name=name, phone=_phone(i), car=car, source=sources[i], stage=stage, heat=heat,
                    reason=rnd.choice(WHY[heat]) if heat else "", lang="ar" if i % 6 == 0 else "en", thread="", followups=0, created_at=now - age)
        db.add(lead)
        db.flush()
        steps = [("note", f"New lead from {lead.source}.")]
        if stage != "new":
            steps.append(("whatsapp" if lead.source == "WhatsApp" else "call" if lead.source == "Phone call" else "note", "The AI answered within one minute and asked what they need."))
        if heat:
            steps.append(("note", f"Scored {heat}: {lead.reason}"))
        if heat == "hot":
            steps.append(("alert", "Hot lead sent to the team (shown in the app)."))
        if seller and stage != "new":
            steps.append(("estimate", f"Wants to sell: {car}. Early estimate given, final offer after inspection."))
        if stage in {"test_drive", "offer", "won"} and not seller:
            steps.append(("drive", f"Test drive booked: {car}."))
        if stage == "contacted" and heat != "hot":
            steps.append(("followup", "Follow-up 1 sent (WhatsApp)."))
        if stage in {"offer", "won"}:
            steps.append(("stage", "Moved to Offer: price discussed at the showroom."))
        if stage == "won":
            steps.append(("stage", "Moved to Won: deal closed."))
        if stage == "lost":
            steps.append(("stage", "Moved to Lost: bought elsewhere."))
        for n, (kind, text) in enumerate(steps):
            db.add(Event(lead_id=lead.id, kind=kind, text=text, created_at=lead.created_at + age * (n / (len(steps) + 0.5))))
        out.append(lead)
    return out


def _drives(db: Session, leads: list[Lead], rnd: random.Random) -> None:
    today = K.now().date()
    buyers = [x for x in leads if x.stage in {"test_drive", "offer"} and x.kind == "buyer"][:7]
    for n, lead in enumerate(buyers):
        car = next((c for c in K.CARS if c["title"] == lead.car), K.CARS[0])
        db.add(TestDrive(sample=True, code=f"TD-{1040 + n}", lead_id=lead.id, ref=car["ref"], name=lead.name, phone=lead.phone, day=(today + timedelta(days=n % 4)).isoformat(),
                         time=f"{11 + (n * 2) % 8}:00", source=lead.source, reminded=n % 4 == 0, created_at=utcnow() - timedelta(hours=rnd.uniform(1, 30))))


def _chats(db: Session, leads: list[Lead]) -> None:
    def chat(lead: Lead, n: int, lines: list) -> None:  # noqa: ANN001
        lead.stage = "contacted" if lead.stage == "new" else lead.stage
        lead.thread, lead.source, at = f"sample:{n}", "WhatsApp", utcnow() - timedelta(minutes=50 * n + len(lines) * 2)
        for i, (role, kind, text, data) in enumerate(lines):
            db.add(Message(thread=lead.thread, role=role, kind=kind, text=text, data=json.dumps(data, ensure_ascii=False) if data else "", created_at=at + timedelta(minutes=i * 2)))
    m3, rwd = K.public(K.car("FC-101")), K.public(K.car("FC-103"))
    est = pricing.estimate(db, "Nissan", "Patrol", 2019, 110000, "good", "gcc", save=False, lookup=False)
    words = f"{K.money(est['low'])} to {K.money(est['high'])}" if est["ok"] else ""
    leads[0].car, leads[2].car, leads[6].kind, leads[6].car, leads[6].lang = "Tesla Model 3", K.car("FC-106")["title"], "seller", SELL[0], "ar"
    chat(leads[0], 1, [("customer", "text", "Hi, do you have any Tesla Model 3?", None),
                       ("ai", "text", "Hi! Yes, we have two Tesla Model 3 in stock right now. I am sending you the photos and prices.", None),
                       ("system", "cars", "", {"cars": [rwd, m3]}),
                       ("customer", "text", "The white one looks good. Can I test drive it tomorrow?", None),
                       ("ai", "text", "Sure. Tomorrow 16:00 or 17:00 is open. Which time suits you, and may I have your name and mobile number?", None)])
    chat(leads[6], 2, [("customer", "text", "السلام عليكم، أريد بيع سيارتي", None),
                       ("ai", "text", "وعليكم السلام، أهلا بك. ما نوع السيارة وموديلها وسنة الصنع؟", None),
                       ("customer", "text", "Nissan Patrol 2019، ماشية 110 ألف كم", None),
                       ("ai", "text", "شكرا. كيف حالة السيارة (ممتازة، جيدة، مقبولة)؟ وهل هي مواصفات خليجية أم وارد؟", None),
                       ("customer", "text", "جيدة وخليجية", None),
                       ("ai", "text", f"التقدير الأولي: {words}. العرض النهائي بعد فحص فريقنا للسيارة. هل أحجز لك موعدا للفحص؟", None),
                       ("system", "estimate", "", {"car": "2019 Nissan Patrol, 110,000 km, good, GCC", "range": words, "confidence": est.get("confidence", "medium")})])
    chat(leads[2], 3, [("customer", "text", "Is the BMW i4 still available? What is the price?", None),
                       ("ai", "text", "Yes, the 2022 BMW i4 eDrive40 is available at AED 172,000, with 29,000 km. Would you like to see it this week?", None),
                       ("customer", "text", "Any discount?", None),
                       ("ai", "text", "I cannot give a discount here. The sales team talks about the final price at the showroom. Shall I book a test drive so you can meet them?", None)])


def _calls(db: Session, leads: list[Lead]) -> None:
    for n, (direction, who, secs, heat, reason, booked, summary, words) in enumerate(TALK):
        lead = leads[[8, 3, 2, 11, 13][n]]
        lead.kind, lead.car = ("seller", SELL[0]) if n == 1 else ("buyer", K.car(("FC-101", "", "FC-106", "FC-111", "FC-102")[n])["title"])
        db.add(Call(sample=True, call_id=f"sample-{n}", lead_id=lead.id, direction=direction, mode="phone", status="done", name=lead.name, phone=lead.phone, duration_sec=secs,
                    transcript=words.format(name=lead.name, phone=lead.phone), recording_url="", summary=summary, heat=heat, reason=reason, booked=booked,
                    created_at=utcnow() - timedelta(hours=2 + n * 7)))
    _ = who


def _campaign(db: Session, rnd: random.Random) -> None:
    now = utcnow()
    c = Campaign(sample=True, name="Fleet and trade partners, UAE", status="sending", note="30 written", created_at=now - timedelta(days=9, hours=3))
    db.add(c)
    db.flush()
    rows = list(db.scalars(select(Business).where(Business.sample.is_(True)).order_by(Business.id)))
    order = rows[:]
    rnd.shuffle(order)
    state = {b.id: "emailed" for b in rows}
    for b in order[:4]:
        state[b.id] = "replied"
    for b in order[4:9]:
        state[b.id] = "clicked"
    for b in order[9:18]:
        state[b.id] = "opened"
    state[order[18].id] = "unsubscribed"
    for n, b in enumerate(rows):
        s = state[b.id]
        b.status, b.reply = s, REPLIES[order.index(b)] if s == "replied" else ""
        early = s == "replied" and order.index(b) < 2          # replied to the first email: no follow-ups went out
        texts = ((f"Cars for {b.name}", f"Hello,\n\nI am writing from {K.NAME} in Dubai. We have sold used and electric cars here since 2016, and I noticed {b.name} in {b.area}.\n\n"
                                        f"I am getting in touch because {PITCH[b.kind]}.\n\nIf this is useful for you, reply to this email and I will call you. You can also press the button below to see who we are."),
                 (f"A quick follow-up for {b.name}", f"Hello,\n\nI wrote a few days ago. One more reason to talk: we can move quickly, because we buy and sell every week.\n\nIf the timing is right, just reply to this email."),
                 ("Shall I close the file?", f"Hello,\n\nThis is my last note. If cars are not a topic for {b.name} right now, no problem at all. If they are, a one line reply is enough and I will call you."))
        for step, (subject, body) in enumerate(texts):
            went = step == 0 or (step == 1 and not early) or (step == 2 and s not in {"replied", "unsubscribed"})
            sent_at = now - timedelta(days=9 - (0, 3, 7)[step], minutes=n * 3) if went else None
            seen = went and ((step == 0 and s in {"opened", "clicked", "replied"}) or (step == 1 and s in {"clicked", "replied"} and n % 2 == 0))
            db.add(Email(campaign_id=c.id, business_id=b.id, step=step, subject=subject, body=body, token=secrets.token_urlsafe(18), real=False,
                         due_at=now - timedelta(days=9 - (0, 3, 7)[step]), sent_at=sent_at, opened_at=sent_at + timedelta(hours=rnd.uniform(1, 20)) if seen else None,
                         clicked_at=sent_at + timedelta(hours=rnd.uniform(21, 30)) if seen and step == 0 and s in {"clicked", "replied"} else None))


def _estimates(db: Session, leads: list[Lead]) -> None:
    for n, (make, model, year, km, cond, spec) in enumerate((("Nissan", "Patrol", 2019, 110000, "good", "gcc"), ("Tesla", "Model 3", 2020, 72000, "good", "gcc"),
                                                              ("Audi", "A6", 2021, 61000, "excellent", "gcc"), ("BMW", "X5", 2020, 84000, "good", "import"),
                                                              ("Tesla", "Model Y", 2022, 35000, "excellent", "gcc"))):
        pricing.estimate(db, make, model, year, km, cond, spec, lookup=False)
        row = db.scalar(select(Estimate).order_by(Estimate.id.desc()))
        if row is not None and not row.sample:
            row.sample, row.created_at = True, utcnow() - timedelta(hours=3 + n * 11)
    _ = leads


def seed(db: Session, force: bool = False) -> bool:
    """Make the sample data, once a day (Dubai time) or when asked. Returns True when it was made."""
    today = K.now().date().isoformat()
    if not force and crm.stored(db, "seed_day") == today:
        return False
    rnd = random.Random(20260714)
    _static(db, rnd)
    _clear(db)
    leads = _leads(db, rnd)
    _drives(db, leads, rnd)
    _chats(db, leads)
    _calls(db, leads)
    _campaign(db, rnd)
    _estimates(db, leads)
    db.flush()
    yesterday = (K.now().date() - timedelta(days=1)).isoformat()
    if db.scalar(select(Report.id).where(Report.day == yesterday)) is None:
        from . import jobs
        db.add(Report(day=yesterday, text=jobs.report_text(db).split("\n\n(day")[0].replace(f"{K.now():%A %d %B}", f"{K.now() - timedelta(days=1):%A %d %B}"), sent_to="sample"))
    crm.store(db, "seed_day", today)
    return True
