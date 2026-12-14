"""The CRM end to end, with a made-up model, voice platform, map sources and mail sender, so no key and no network are needed."""

import hashlib
import hmac
import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

PASSWORD = "test-pass-123"
SECRETS = {"ANTHROPIC_API_KEY": "", "RETELL_API_KEY": "retell-secret-key", "RETELL_PUBLIC_KEY": "retell-public", "WA_TOKEN": "wa-secret-token", "WA_APP_SECRET": "wa-app-secret",
           "WA_VERIFY_TOKEN": "wa-verify", "WA_PHONE_NUMBER_ID": "1055", "TOMTOM_API_KEY": "tomtom-secret", "GEOAPIFY_API_KEY": "geoapify-secret",
           "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "MS_CLIENT_ID": "", "MS_CLIENT_SECRET": ""}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://demo.test")
    monkeypatch.setenv("SECRET_KEY", "a-test-secret")
    monkeypatch.setenv("DEMO_EMAIL", "demo@financecar.ae")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    for k, v in {**SECRETS, "VOICE_PHONE_NUMBER": "", "TEAM_WHATSAPP": "", "OWNER_EMAIL": "", "WA_FOLLOWUP_TEMPLATE": ""}.items():
        monkeypatch.setenv(k, v)
    from app import main, pricing, whatsapp

    monkeypatch.setattr(pricing, "details", lambda db, make, model, year: {"sources": []})
    monkeypatch.setattr(whatsapp, "_post", lambda body: (SENT.append(body) or True, ""))
    SENT.clear()
    for limiter in main.LIMITERS:
        limiter.hits.clear()
    with TestClient(main.app, base_url="https://demo.test") as c:
        yield c


SENT: list[dict] = []


@pytest.fixture()
def user(client):
    assert client.post("/api/login", json={"email": "demo@financecar.ae", "password": PASSWORD}).status_code == 200
    return client


class FakeModel:
    """Plays back scripted answers: a list of tool calls and/or text per model turn."""

    def __init__(self, turns):
        self.turns, self.seen = list(turns), []
        self.messages = self

    def create(self, **kw):
        self.seen.append({**kw, "messages": list(kw.get("messages") or [])})
        turn = self.turns.pop(0)
        blocks = []
        for n, part in enumerate(turn):
            if isinstance(part, str):
                blocks.append(SimpleNamespace(type="text", text=part))
            else:
                blocks.append(SimpleNamespace(type="tool_use", id=f"t{len(self.seen)}{n}", name=part[0], input=part[1]))
        return SimpleNamespace(content=blocks, stop_reason="tool_use" if any(not isinstance(p, str) for p in turn) else "end_turn")


class FakePlatform:
    def __init__(self):
        self.sent = []

    def voices(self):
        return [{"voice_id": "v-man", "gender": "male"}, {"voice_id": "v-woman", "gender": "female", "accent": "British"}]

    def save_llm(self, llm_id, body):
        self.sent.append(("llm", llm_id, body))
        return {"llm_id": llm_id or f"llm-{len(self.sent)}"}

    def save_agent(self, agent_id, body):
        self.sent.append(("agent", agent_id, body))
        return {"agent_id": agent_id or f"agent-{len(self.sent)}"}

    def phone_call(self, body):
        self.sent.append(("call", "", body))
        return {"call_id": "phone-1"}

    def phone_number(self, number, body):
        self.sent.append(("number", number, body))
        return {}


def tomorrow():
    from app import stock as K
    return (K.now().date() + timedelta(days=1)).isoformat()


# ------------------------------------------------------------------ login and sample data

def test_login_is_needed(client):
    assert client.get("/").status_code == 200
    assert client.get("/health").json() == {"ok": True}
    for path in ("/api/dashboard", "/api/leads", "/api/settings", "/api/businesses", "/api/calls"):
        assert client.get(path).status_code == 401
    assert client.post("/api/login", json={"email": "demo@financecar.ae", "password": "wrong"}).status_code == 401
    assert client.get("/api/me").json()["in"] is False
    assert client.post("/api/login", json={"email": "Demo@FinanceCar.ae", "password": PASSWORD}).status_code == 200
    assert client.get("/api/me").json()["in"] is True
    client.post("/api/logout", json={})
    assert client.get("/api/dashboard").status_code == 401


def test_sample_data_looks_alive(user):
    d = user.get("/api/dashboard").json()
    assert d["numbers"]["leads"] == 40 and d["numbers"]["new_today"] >= 5 and d["numbers"]["hot"] >= 6
    assert sum(s["count"] for s in d["sources"]) == 40 and len(d["stages"]) == 7 and d["report"]
    assert len(user.get("/api/stock").json()["cars"]) == 12
    assert len(user.get("/api/businesses").json()["businesses"]) == 30
    calls = user.get("/api/calls").json()["calls"]
    assert len(calls) == 5 and all(c["transcript"] and c["summary"] and c["heat"] for c in calls)
    camp = user.get("/api/campaigns").json()["campaigns"]
    assert len(camp) == 1 and camp[0]["businesses"] == 30 and camp[0]["replied"] == 4 and camp[0]["opened"] >= 15 and camp[0]["unsubscribed"] == 1
    assert len(user.get("/api/chats").json()["chats"]) == 3
    assert len(user.get("/api/estimates").json()["estimates"]) == 5
    # making it again keeps the numbers and the businesses
    user.post("/api/settings/samples", json={})
    assert user.get("/api/dashboard").json()["numbers"]["leads"] == 40
    assert len(user.get("/api/businesses").json()["businesses"]) == 30


def test_pipeline_lead_history(user):
    x = user.post("/api/leads", json={"name": "Test Buyer", "phone": "0501234567", "car": "Tesla Model Y", "kind": "buyer", "source": "Walk-in"}).json()
    assert x["phone"] == "+971501234567" and x["stage"] == "new"
    page = user.post(f"/api/leads/{x['id']}", json={"stage": "offer", "note": "Offered a price", "heat": "hot"}).json()
    assert page["stage"] == "offer" and page["heat"] == "hot"
    texts = " | ".join(e["text"] for e in page["history"])
    assert "Moved to Offer" in texts and "Offered a price" in texts and "New lead from Walk-in" in texts
    assert user.get("/api/leads/999999").status_code == 404


# ------------------------------------------------------------------ the WhatsApp agent

def test_agent_shares_stock_with_photos(user):
    from app import chat
    from app.db import session

    model = FakeModel([[("find_cars", {"make": "Tesla", "max_price": 150000})], [("show_cars", {"refs": ["FC-103", "FC-101"]})], ["We have two Tesla Model 3 under AED 150,000."]])
    with session() as db:
        rows = chat.send(db, "test:abcdefgh1234", "Any Tesla under 150k?", model=model)
        kinds = [(m.role, m.kind) for m in rows]
    assert kinds == [("customer", "text"), ("ai", "text"), ("system", "cars")]
    found = json.loads(model.seen[1]["messages"][-1]["content"][0]["content"])
    assert len(found["cars"]) == 2 and "AED 92,000" in found["cars"][0] and "FC-102" not in json.dumps(found)
    page = user.get("/api/chats/test:abcdefgh1234").json()
    cars = page["messages"][2]["data"]["cars"]
    assert [c["ref"] for c in cars] == ["FC-103", "FC-101"] and cars[1]["price_text"] == "AED 119,000" and cars[0]["photo"].startswith("https://")
    assert page["lead"]["stage"] == "contacted" and page["lead"]["source"] == "WhatsApp"
    assert "AED 119,000" in model.seen[0]["system"] and "NEVER invent a price" in model.seen[0]["system"]
    # the reserved car is never offered, and without the AI key the customer's message is still saved
    assert all("FC-108" not in line for line in found["cars"])
    r = user.post("/api/chat/send", json={"thread": "test:zzzzzzzz9999", "text": "hello"}).json()
    assert r["messages"][1]["kind"] == "notice" and r["lead"]["stage"] == "new"
    assert user.post("/api/chat/send", json={"thread": "wa:971500000000", "text": "hello"}).status_code == 422


def test_agent_books_a_test_drive_and_tells_the_team(user):
    from app import chat
    from app.db import session
    from app.models import Event, TestDrive

    booking = {"ref": "FC-106", "day": "tomorrow", "time": "4pm", "name": "Omar Test", "phone": "050 111 2233", "heat": "hot", "reason": "Wants to drive it tomorrow"}
    model = FakeModel([[("test_drive_slots", {"ref": "FC-106", "day": "tomorrow"})], [("book_test_drive", booking)], ["Booked. See you tomorrow."],
                       [("book_test_drive", {**booking, "name": "Other Person", "phone": "0509998877"})], ["That time is taken."],
                       [("book_test_drive", {**booking, "ref": "FC-108"})], ["That car is reserved."]])
    with session() as db:
        rows = chat.send(db, "test:booking00001", "Can I test drive the BMW i4 tomorrow at 4?", model=model)
        card = json.loads(rows[2].data)
        lead = chat.lead_for(db, "test:booking00001")
        assert rows[2].kind == "drive" and card["time"] == "16:00" and card["day"] == "tomorrow" and card["code"].startswith("TD-")
        assert lead.stage == "test_drive" and lead.heat == "hot" and lead.name == "Omar Test" and lead.phone == "+971501112233"
        kinds = [e.kind for e in db.scalars(select(Event).where(Event.lead_id == lead.id))]
        assert "drive" in kinds and "alert" in kinds
        assert "16:00" in json.loads(model.seen[1]["messages"][-1]["content"][0]["content"])["open_times"]
        chat.send(db, "test:booking00002", "Same time please", model=model)      # the same hour cannot be booked twice
        again = json.loads(model.seen[4]["messages"][-1]["content"][0]["content"])
        assert "error" in again and "16:00" not in again["open_times"]
        chat.send(db, "test:booking00003", "The 4 Series then", model=model)     # a reserved car cannot be booked
        assert "reserved" in json.loads(model.seen[6]["messages"][-1]["content"][0]["content"])["error"]
        assert len(list(db.scalars(select(TestDrive).where(TestDrive.sample.is_(False))))) == 1
    assert user.get("/api/dashboard").json()["numbers"]["drives"] >= 8


def test_agent_values_a_sellers_car_in_arabic(user):
    from app import chat
    from app.db import session

    car = {"make": "Tesla", "model": "Model 3", "year": 2020, "km": 72000, "condition": "good", "spec": "gcc"}
    model = FakeModel([[("value_my_car", car)], ["التقدير الأولي جاهز."], [("value_my_car", {**car, "make": "Ferrari", "model": "Roma"})], ["Our team will inspect it."]])
    with session() as db:
        rows = chat.send(db, "test:seller000001", "أريد بيع سيارتي Tesla Model 3 2020", model=model)
        out = json.loads(model.seen[1]["messages"][-1]["content"][0]["content"])
        lead = chat.lead_for(db, "test:seller000001")
        assert out["estimate"].startswith("AED ") and " to AED " in out["estimate"] and out["confidence"] in {"high", "medium", "low"}
        assert rows[2].kind == "estimate" and json.loads(rows[2].data)["range"] == out["estimate"]
        assert lead.kind == "seller" and lead.lang == "ar" and "Tesla Model 3" in lead.car
        chat.send(db, "test:seller000002", "I want to sell my Ferrari Roma 2020", model=model)
        none = json.loads(model.seen[3]["messages"][-1]["content"][0]["content"])
        assert none["estimate"] is None and "Do NOT say any price" in none["note"]


# ------------------------------------------------------------------ price estimate

def test_price_estimate_range_reason_and_outliers(user):
    r = user.post("/api/estimate", json={"make": "tesla", "model": "model 3", "year": 2021, "km": 50000, "condition": "good", "spec": "gcc"}).json()
    assert r["ok"] and r["low"] < r["mid"] < r["high"] and 85000 <= r["mid"] <= 115000 and r["confidence"] in {"high", "medium"}
    assert any(not c["used"] for c in r["similar"]) and "left out" in r["reason"] and "6% was taken off asking prices" in r["reason"]
    assert {c["from"] for c in r["similar"]} == {"listing", "sale"}
    worse = user.post("/api/estimate", json={"make": "Tesla", "model": "Model 3", "year": 2021, "km": 120000, "condition": "poor", "spec": "import"}).json()
    assert worse["high"] < r["low"] and "import specs" in worse["reason"] and "poor condition" in worse["reason"]
    older = user.post("/api/estimate", json={"make": "Tesla", "model": "Model 3", "year": 2019, "km": 50000}).json()
    assert older["mid"] < r["mid"]
    none = user.post("/api/estimate", json={"make": "Ferrari", "model": "Roma", "year": 2021, "km": 9000}).json()
    assert none["ok"] is False and "low" not in none and "not enough" in none["reason"]
    assert len(user.get("/api/estimates").json()["estimates"]) == 8


def test_reading_a_dealer_website_for_prices(client):
    from app import pricing
    from app.db import session
    from app.models import Business, Listing

    page = ("<html><body><a href='/used-cars'>Stock</a><div>2021 Tesla Model 3 Long Range 45,000 km AED 115,000</div><div>BMW X5 2020 - 80,000 kms - Price: 185,000 AED</div>"
            "<div>Call us about Nissan service</div><div>Audi A6 2021 AED 99</div></body></html>")
    cars = pricing.cars_in(pricing.web.to_text(page))
    assert [(c["make"], c["year"], c["price"], c["km"]) for c in cars] == [("Tesla", 2021, 115000, 45000), ("BMW", 2020, 185000, 80000)]
    with session() as db:
        b = Business(key="w:dealer.test", name="Dealer Test", kind="dealer", city="Dubai", website="https://dealer.test", sample=False)
        db.add(b)
        db.flush()
        assert pricing.read_dealer(db, b, fetch=lambda url: page) == 4          # the home page and the stock page
        assert db.scalar(select(Listing).where(Listing.business_id == b.id, Listing.make == "BMW")).price == 185000


def test_answer_checker_catches_an_invented_price():
    from app import quiz

    q = "How much is the BMW i4?"
    assert quiz.check(q, ["172,000"], [], "The 2022 BMW i4 eDrive40 is AED 172,000 with 29,000 km.", []) == []
    assert quiz.check(q, ["172,000"], [], "سعرها AED 172,000 والمسافة 29,000 كم", []) == []
    bad = quiz.check(q, ["172,000"], [], "It is AED 165,000, or about 3,200 a month.", [])
    assert any("does not use the data" in p for p in bad) and any("165,000" in p and "3,200" in p for p in bad)
    cards = [{"cars": [{"ref": "FC-106", "price_text": "AED 172,000"}]}]
    assert quiz.check(q, ["172,000"], [], "I have sent you its photo and price.", cards) == []          # the price is on the card the customer sees
    assert quiz.check(q, ["172,000"], [], "I have sent you its photo and price.", [{"cars": ["- FC-106: price AED 172,000"]}]) != []
    assert quiz.invented("I can do 119k for you", q, []) == [] and quiz.invented("I can do 110k for you", q, []) == [110000]
    assert quiz.invented("Around AED 85,500 to AED 92,500", q, [{"estimate": "AED 85,500 to AED 92,500"}]) == []
    assert quiz.invented("السعر ١١٩٬٠٠٠ درهم", q, []) == [] and quiz.invented("السعر ١٠٥٬٠٠٠ درهم", q, []) == [105000]
    assert len(quiz.QUESTIONS) == 10


def test_ten_questions_run_through_the_agent(user):
    """The same runner as `python -m app.quiz`, with a scripted model: a right answer passes, an invented price fails."""
    from app import quiz

    answer, seen, t1 = quiz.ask("How much is the BMW i4?", FakeModel([[("find_cars", {"make": "BMW"})], ["The BMW i4 eDrive40 is AED 172,000."]]))
    assert quiz.check("How much is the BMW i4?", ["172,000"], [], answer, seen) == []
    answer, seen, t2 = quiz.ask("How much is the BMW i4?", FakeModel([["It is AED 150,000 today only."]]))
    assert any("invented" in p for p in quiz.check("How much is the BMW i4?", ["172,000"], [], answer, seen))
    quiz.clean([t1, t2])
    assert all(not c["thread"].startswith("test:quiz") for c in user.get("/api/chats").json()["chats"])
    assert user.get("/api/dashboard").json()["numbers"]["leads"] == 40


# ------------------------------------------------------------------ lead finder

def fake_sources():
    def osm(kind, here):
        return [{"source": "osm", "name": "Speedy Rent A Car", "phone": "+971 4 111 2222", "email": "", "website": "https://speedy.test", "address": "Al Quoz", "area": "Al Quoz", "lat": 25.1, "lng": 55.2},
                {"source": "osm", "name": "Lone Garage", "phone": "", "email": "", "website": "", "address": "", "area": "", "lat": 25.2, "lng": 55.3}]

    def tomtom(kind, here):
        return [{"source": "tomtom", "name": "SPEEDY RENT A CAR LLC", "phone": "04 111 2222", "email": "", "website": "https://speedy.test", "address": "", "area": "", "lat": 25.1, "lng": 55.2},
                {"source": "tomtom", "name": "Blue Car Rental", "phone": "+97143334444", "email": "", "website": "", "address": "Deira", "area": "Deira", "lat": 25.27, "lng": 55.31}]

    def geoapify(kind, here):
        return [{"source": "geoapify", "name": "Blue Car Rental Deira", "phone": "043334444", "email": "hi@blue.test", "website": "", "address": "", "area": "", "lat": 25.27, "lng": 55.31}]
    return {"osm": osm, "tomtom": tomtom, "geoapify": geoapify}


def test_finder_saves_dedupes_and_respects_limits(user, monkeypatch):
    from app import finder
    from app.db import session
    from app.models import Business

    with session() as db:
        r = finder.search(db, "Dubai", "rental", fetchers=fake_sources())
        assert r["found"] == 5 and r["added"] == 3 and r["same"] == 2 and set(r["sources"]) == {"OpenStreetMap", "TomTom", "Geoapify"}
        speedy = db.scalar(select(Business).where(Business.key == "w:speedy.test"))
        blue = db.scalar(select(Business).where(Business.key == "p:43334444"))  # +971 4 333 4444 = 04 333 4444
        assert speedy.source == "osm,tomtom" and speedy.lat == 25.1 and speedy.area == "Al Quoz"
        assert blue.email == "hi@blue.test" and blue.source == "tomtom,geoapify"      # the second source filled in the email
        assert finder.search(db, "Dubai", "rental", fetchers=fake_sources())["added"] == 0
        assert finder.used(db, "tomtom") == 2 and finder.used(db, "geoapify") == 10
        # reading the website: the contact page has the email
        pages = {"https://speedy.test": "<a href='/contact-us'>Contact</a> <img src='logo@2x.png'>", "https://speedy.test/contact-us": "Write to fleet@speedy.test or x@sentry.io"}
        finder.scan(speedy, fetch=lambda url: pages[url])
        assert speedy.email == "fleet@speedy.test" and speedy.scanned
        # the free limit stops a source before it is passed
        monkeypatch.setenv("TOMTOM_PER_DAY", "2")
        r = finder.search(db, "Dubai", "rental", fetchers=fake_sources())
        assert "free limit" in r["sources"]["TomTom"] and r["sources"]["OpenStreetMap"] == "2 found"
        with pytest.raises(finder.SourceError):
            finder.search(db, "Paris", "rental", fetchers=fake_sources())
    rows = user.get("/api/businesses").json()
    assert len(rows["businesses"]) == 33 and rows["businesses"][0]["sample"] is False
    assert {s["key"]: s["on"] for s in rows["sources"]} == {"osm": True, "tomtom": True, "geoapify": True}
    assert user.post("/api/finder/search", json={"city": "Paris", "kind": "rental"}).status_code == 400


# ------------------------------------------------------------------ email automation

def three_emails(name="Speedy"):
    return [("write_emails", {"emails": [{"subject": f"Cars for {name}", "body": f"Hello {name},\n\nFirst email."}, {"subject": "Following up", "body": "Second email."},
                                         {"subject": "Last note", "body": "Third email."}]})]


def make_campaign(db, addresses):
    from app import outreach
    from app.models import Business

    ids = []
    for n, address in enumerate(addresses):
        b = Business(key=f"t:{n}{address}", name=f"Biz {n}", kind="rental", city="Dubai", area="Deira", email=address, status="new", sample=False)
        db.add(b)
        db.flush()
        ids.append(b.id)
    c = outreach.create(db, "Test campaign", ids)
    for bid in ids:
        outreach.write_one(db, c.id, db.get(Business, bid), FakeModel([three_emails(f"Biz {bid}")]))
    c.status = "ready"
    db.flush()
    return c, ids


def test_campaign_writes_sends_tracks_and_stops(user):
    from app import outreach
    from app.crm import utcnow
    from app.db import session
    from app.models import Business, Email

    with session() as db:
        c, ids = make_campaign(db, ["a@one.example.com", "b@two.example.com", "c@three.example.com"])
        cid = c.id
    page = user.get(f"/api/campaigns/{cid}").json()
    assert page["status"] == "ready" and page["written"] == 3 and page["businesses"][0]["emails"][0]["subject"].startswith("Cars for Biz")
    sent = user.post(f"/api/campaigns/{cid}/send", json={}).json()
    assert sent == {"sent": 3, "real": 0, "failed": 0}          # sample addresses never leave the server
    with session() as db:
        tokens = {e.business_id: e.token for e in db.scalars(select(Email).where(Email.campaign_id == cid, Email.step == 0))}
        html = outreach.as_html(db.scalar(select(Email).where(Email.token == tokens[ids[0]])))
        assert f"/u/{tokens[ids[0]]}" in html and "Unsubscribe" in html and f"/t/o/{tokens[ids[0]]}.gif" in html
    assert user.get(f"/t/o/{tokens[ids[0]]}.gif").headers["content-type"] == "image/gif"
    click = user.get(f"/t/c/{tokens[ids[1]]}", follow_redirects=False)
    assert click.status_code == 302 and "financecarvehicletrading.com" in click.headers["location"]
    assert "Unsubscribe" in user.get(f"/u/{tokens[ids[2]]}").text                 # opening the link changes nothing
    assert user.get(f"/api/campaigns/{cid}").json()["unsubscribed"] == 0
    assert "You are unsubscribed" in user.post(f"/u/{tokens[ids[2]]}").text
    stats = user.get(f"/api/campaigns/{cid}").json()
    assert (stats["opened"], stats["clicked"], stats["unsubscribed"]) == (2, 1, 1)
    with session() as db:
        assert outreach.send_due(db) == 0                                          # day 3 has not come
        assert outreach.send_due(db, utcnow() + timedelta(days=3, minutes=5)) == 2    # not to the unsubscribed one
        outreach.replied(db.get(Business, ids[0]), "Call me")
        assert outreach.send_due(db, utcnow() + timedelta(days=8)) == 1            # replied: its follow-ups stop
        steps = {bid: [bool(e.sent_at) for e in outreach.emails_of(db, cid, bid)] for bid in ids}
        assert steps == {ids[0]: [True, True, False], ids[1]: [True, True, True], ids[2]: [True, False, False]}
    assert user.post(f"/api/businesses/{ids[1]}/reply", json={}).json()["status"] == "replied"
    assert user.post("/api/campaigns", json={"name": "x", "ids": ids}).status_code == 400      # no AI key: it says so


def test_real_emails_only_from_a_connected_account(user):
    from app import mailer, outreach
    from app.db import session
    from app.models import Business

    out = []
    with session() as db:
        c, ids = make_campaign(db, ["fleet@realrental.ae", "x@sample.example.com"])
        assert outreach.send_next(db, c.id, db.get(Business, ids[0]), sender=lambda *a: out.append(a)).real is False     # nothing connected: a sample send
        assert out == []
    with session() as db:
        c, ids = make_campaign(db, ["boss@otherrental.ae", "y@sample.example.com"])
        mailer.connect_smtp(db, "smtp.mail.test", 465, "sales@financecar.test", "app-password-xyz", login=lambda a: SimpleNamespace(quit=lambda: None))
        assert mailer.status(db) == {"connected": True, "kind": "Email account", "address": "sales@financecar.test"}
        assert outreach.send_next(db, c.id, db.get(Business, ids[0]), sender=lambda *a: out.append(a)).real is True
        assert outreach.send_next(db, c.id, db.get(Business, ids[1]), sender=lambda *a: out.append(a)).real is False     # a sample address is never sent
        assert len(out) == 1 and out[0][1] == "boss@otherrental.ae" and "/u/" in out[0][5] and "Unsubscribe" in out[0][3]
        from app.crm import stored
        assert "app-password-xyz" not in stored(db, "mail")                        # kept encrypted
        with pytest.raises(ValueError):
            mailer.connect_smtp(db, "smtp.mail.test", 465, "sales@financecar.test", "bad", login=lambda a: (_ for _ in ()).throw(OSError("no")))
    body = user.get("/api/settings").text
    assert "sales@financecar.test" in body and "app-password-xyz" not in body
    assert user.post("/api/settings/mail/disconnect", json={}).json()["connected"] is False


def test_gmail_sign_in_flow(user, monkeypatch):
    from app import mailer
    from app.db import session

    assert user.get("/oauth/gmail/start", follow_redirects=False).status_code == 400       # the sign-in app is not set up
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    go = user.get("/oauth/gmail/start", follow_redirects=False)
    where = go.headers["location"]
    assert go.status_code == 302 and where.startswith("https://accounts.google.com/") and "gmail.send" in where and "client-secret" not in where
    state = where.split("state=")[1].split("&")[0]
    http = SimpleNamespace(post=lambda url, **kw: SimpleNamespace(status_code=200, json=lambda: {"access_token": "at", "refresh_token": "rt-secret"}),
                           get=lambda url, **kw: SimpleNamespace(status_code=200, json=lambda: {"emailAddress": "owner@gmail.test"}))
    with session() as db:
        with pytest.raises(ValueError):
            mailer.finish_signin(db, "gmail", "code", "wrong-state", http=http)
        assert mailer.finish_signin(db, "gmail", "code", state, http=http) == "owner@gmail.test"
        assert mailer.status(db) == {"connected": True, "kind": "Gmail", "address": "owner@gmail.test"}
    assert "rt-secret" not in user.get("/api/settings").text


# ------------------------------------------------------------------ calls

def signed(body: dict) -> dict:
    from app.retell import sign
    raw = json.dumps(body)
    return {"content": raw, "headers": {"x-retell-signature": sign(raw, SECRETS["RETELL_API_KEY"]), "content-type": "application/json"}}


def test_calls_browser_call_recording_summary_and_score(user):
    from app import voice
    from app.db import session
    from app.models import Call, Lead

    assert user.post("/api/voice/start", json={}).json() == {"ok": False, "reason": "off"}
    api = FakePlatform()
    out = voice.setup_agents(api)
    assert out["inbound"] != out["outbound"]
    llm = next(b for kind, _, b in api.sent if kind == "llm")
    names = [t["name"] for t in llm["general_tools"]]
    assert "book_test_drive" in names and "value_my_car" in names and "show_cars" not in names and "AED 119,000" in llm["general_prompt"]
    assert next(b for kind, _, b in api.sent if kind == "agent")["webhook_url"] == "https://demo.test/voice/webhook"
    x = user.post("/api/leads", json={"name": "Layla Caller", "phone": "0507778899", "car": "BMW i4", "kind": "buyer", "source": "Website"}).json()
    start = user.post("/api/voice/start", json={"lead_id": x["id"]}).json()
    assert start["ok"] and start["mode"] == "browser" and start["agent_id"] == out["outbound"] and start["public_key"] == "retell-public"
    assert start["variables"]["lead_name"] == "Layla" and start["metadata"]["lead_id"] == x["id"] and "retell-secret-key" not in json.dumps(start)
    assert user.post("/api/voice/start", json={}).json()["agent_id"] == out["inbound"]
    assert user.post("/api/voice/start", json={"lead_id": x["id"], "phone": True}).status_code == 400     # no business number connected
    # the platform calls our tools and webhook; only signed requests are let in
    call = {"call_id": "c-1", "call_type": "web_call", "metadata": start["metadata"]}
    assert user.post("/voice/tools/find_cars", json={"call": call, "args": {}}).status_code == 401
    tool = user.post("/voice/tools/book_test_drive", **signed({"call": call, "args": {"ref": "FC-106", "day": tomorrow(), "time": "11:00", "name": "Layla Caller",
                                                                                     "phone": "0507778899", "heat": "hot", "reason": "Wants it this week"}})).json()
    assert tool["booked"] is True
    assert user.post("/voice/webhook", **signed({"event": "call_started", "call": call})).status_code == 204
    ended = {**call, "start_timestamp": 1000, "end_timestamp": 91000, "recording_url": "https://rec.test/c-1.wav",
             "transcript": "Agent: Hi Layla.\nUser: I want to test drive the i4 tomorrow at 11."}
    with session() as db:
        row = voice.record(db, "call_ended", ended)
        assert row and voice.record(db, "call_started", {"call_id": ""}) == 0
    voice.review(row, FakeModel([[("call_review", {"summary": "Layla booked a test drive of the BMW i4.", "heat": "hot", "reason": "Booked for tomorrow", "name": "Layla Caller",
                                                   "phone": "0507778899", "kind": "buyer", "car": "BMW i4"})]]))
    c = user.get("/api/calls").json()["calls"][0]
    assert (c["status"], c["heat"], c["seconds"], c["mode"], c["direction"], c["booked"]) == ("done", "hot", 90, "browser", "outbound", True)
    assert c["recording"] == "https://rec.test/c-1.wav" and "test drive" in c["summary"] and c["lead_id"] == x["id"]
    page = user.get(f"/api/leads/{x['id']}").json()
    assert page["stage"] == "test_drive" and page["heat"] == "hot" and any(e["kind"] == "call" for e in page["history"]) and len(page["calls"]) == 1
    # an unknown caller on the phone becomes a new lead
    with session() as db:
        row2 = voice.record(db, "call_ended", {"call_id": "c-2", "call_type": "phone_call", "direction": "inbound", "from_number": "+971509990000", "transcript": "User: I am Sami, I want a Tesla."})
    voice.review(row2, FakeModel([[("call_review", {"summary": "Sami wants a Tesla.", "heat": "warm", "reason": "No date", "name": "Sami", "phone": "", "kind": "buyer", "car": "Tesla"})]]))
    with session() as db:
        sami = db.scalar(select(Lead).where(Lead.phone == "+971509990000"))
        assert sami.source == "Phone call" and sami.heat == "warm" and db.scalar(select(Call).where(Call.call_id == "c-2")).lead_id == sami.id


def test_real_phone_call_needs_the_business_number(user, monkeypatch):
    from app import voice
    from app.db import session
    from app.models import Lead

    api = FakePlatform()
    monkeypatch.setenv("VOICE_PHONE_NUMBER", "+97145550000")
    assert voice.setup_agents(api)["number"] == "connected"
    x = user.post("/api/leads", json={"name": "Real Lead", "phone": "0501112222", "kind": "seller", "car": "2019 Nissan Patrol"}).json()
    with session() as db:
        assert voice.place_call(db, db.get(Lead, x["id"]), api) == {"ok": True, "mode": "phone"}
    body = next(b for kind, _, b in api.sent if kind == "call")
    assert body["to_number"] == "+971501112222" and body["from_number"] == "+97145550000" and "want to sell" in body["retell_llm_dynamic_variables"]["car"]
    sample = user.get("/api/leads").json()["leads"][-1]
    assert sample["sample"] and user.post("/api/voice/start", json={"lead_id": sample["id"], "phone": True}).status_code == 400    # sample people are never phoned


# ------------------------------------------------------------------ WhatsApp hook

def test_whatsapp_messages_are_checked_answered_and_saved(user):
    assert user.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "wa-verify", "hub.challenge": "777"}).text == "777"
    assert user.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "777"}).status_code == 403
    payload = {"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "1055"}, "contacts": [{"wa_id": "971501230000", "profile": {"name": "Hassan"}}],
                                                 "messages": [{"from": "971501230000", "id": "wamid.1", "type": "text", "text": {"body": "هل عندكم Tesla؟"}}]}}]}]}
    raw = json.dumps(payload).encode()
    good = "sha256=" + hmac.new(b"wa-app-secret", raw, hashlib.sha256).hexdigest()
    assert user.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": "sha256=bad"}).status_code == 401
    assert user.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": good}).status_code == 200
    assert user.post("/whatsapp/webhook", content=raw, headers={"x-hub-signature-256": good}).status_code == 200     # Meta sends twice: saved once
    chats = [c for c in user.get("/api/chats").json()["chats"] if c["where"] == "WhatsApp"]
    assert len(chats) == 1 and chats[0]["name"] == "Hassan" and chats[0]["phone"] == "+971501230000"
    page = user.get("/api/chats/wa:971501230000").json()
    assert [m["role"] for m in page["messages"]] == ["customer", "ai"] and page["lead"]["lang"] == "ar" and page["lead"]["source"] == "WhatsApp"
    other = json.dumps({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "9999"}, "messages": [{"from": "971500000001", "id": "x", "type": "text", "text": {"body": "hi"}}]}}]}]}).encode()
    user.post("/whatsapp/webhook", content=other, headers={"x-hub-signature-256": "sha256=" + hmac.new(b"wa-app-secret", other, hashlib.sha256).hexdigest()})
    assert user.get("/api/chats/wa:971500000001").json()["messages"] == []       # a message for another number is ignored


def test_whatsapp_delivery_sends_words_and_photos(user):
    from app import chat
    from app.db import session

    model = FakeModel([[("show_cars", {"refs": ["FC-101"]})], ["Here is the Model 3."]])
    with session() as db:
        rows = chat.send(db, "wa:971502223333", "Show me the Model 3", model=model)
        chat.deliver("wa:971502223333", rows[1:])
    assert [b["type"] for b in SENT] == ["text", "image"] and SENT[0]["to"] == "971502223333"
    assert SENT[1]["image"]["link"].startswith("https://images.unsplash.com/") and "AED 119,000" in SENT[1]["image"]["caption"]


# ------------------------------------------------------------------ follow-ups, reminders, daily report

def test_followups_reminders_and_daily_report(user, monkeypatch):
    from app import chat, jobs
    from app.crm import utcnow
    from app.db import session
    from app.models import Report

    booking = {"ref": "FC-101", "day": "tomorrow", "time": "12:00", "name": "Quiet Person", "phone": "0504445566", "heat": "warm", "reason": "Looking"}
    with session() as db:
        chat.send(db, "wa:971504445566", "Price of the Model 3?", model=FakeModel([["It is AED 119,000. Would you like a test drive?"]]))
        chat.send(db, "test:quietperson01", "مرحبا", model=FakeModel([[("book_test_drive", booking)], ["تم الحجز."]]))
        SENT.clear()
        assert jobs.followups(db) == 0                                             # they only just wrote
        assert jobs.followups(db, utcnow() + timedelta(hours=21)) == 1             # WhatsApp lead: the test chat lead booked, so it is left alone
        assert SENT[0]["type"] == "text" and "still interested" in SENT[0]["text"]["body"]
        assert jobs.followups(db, utcnow() + timedelta(hours=22)) == 0             # not twice
        lead = chat.lead_for(db, "wa:971504445566")
        lead.last_customer_at = utcnow() - timedelta(hours=80)                     # outside WhatsApp's 24 hours, and no template
        assert jobs.followups(db) == 0 and lead.followups == 2
        monkeypatch.setenv("WA_FOLLOWUP_TEMPLATE", "follow_up")
        lead.followups = 1
        assert jobs.followups(db) == 1 and SENT[-1]["type"] == "template" and SENT[-1]["template"]["name"] == "follow_up"
        chat.send(db, "wa:971504445566", "Yes still interested", model=FakeModel([["Great."]]))
        assert lead.followups == 0                                                 # they answered: the count starts again
        # the reminder for tomorrow's test drive, in the lead's language, once
        assert jobs.reminders(db) == 1 and jobs.reminders(db) == 0
    last = user.get("/api/chats/test:quietperson01").json()["messages"][-1]
    assert "تذكير" in last["text"] and "12:00" in last["text"]
    page = user.get("/api/followups").json()
    assert any("Follow-up 1 sent (WhatsApp)" in e["text"] for e in page["log"]) and any(d["name"] == "Quiet Person" and d["reminded"] for d in page["drives"])
    report = user.post("/api/report/run", json={}).json()
    assert "New leads today: 9" in report["text"] and "Quiet Person" in report["text"] and report["sent_to"] == "shown in the app"
    with session() as db:
        assert len(list(db.scalars(select(Report)))) == 2 and jobs.daily_report(db, force=True).day == report["day"]
    assert user.post("/api/followups/run", json={}).json() == {"followups": 0, "reminders": 0}


# ------------------------------------------------------------------ settings

def test_settings_show_connected_or_not_and_never_a_key(user, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-very-secret")
    r = user.get("/api/settings")
    on = {x["key"]: x["on"] for x in r.json()["items"]}
    assert on == {"ai": True, "whatsapp": True, "voice": False, "phone": False, "tomtom": True, "geoapify": True, "osm": True, "mail": False}
    everything = r.text + user.get("/api/me").text + user.get("/api/calls").text + user.get("/api/businesses").text + user.get("/api/chats").text + user.get("/").text
    for secret in ("sk-ant-very-secret", "retell-secret-key", "wa-secret-token", "wa-app-secret", "wa-verify", "tomtom-secret", "geoapify-secret", PASSWORD, "a-test-secret"):
        assert secret not in everything
    monkeypatch.setenv("TOMTOM_API_KEY", "")
    assert {x["key"]: x["on"] for x in user.get("/api/settings").json()["items"]}["tomtom"] is False


def test_keys_can_be_added_on_the_settings_page(user, monkeypatch):
    monkeypatch.setenv("TOMTOM_API_KEY", "")
    assert {x["key"]: x["on"] for x in user.get("/api/settings").json()["items"]}["tomtom"] is False
    r = user.post("/api/settings/key", json={"name": "TOMTOM_API_KEY", "value": " my-own-tomtom-key "})
    assert r.status_code == 200 and "my-own-tomtom-key" not in r.text
    page = user.get("/api/settings")
    assert {x["key"]: x["on"] for x in page.json()["items"]}["tomtom"] is True and "my-own-tomtom-key" not in page.text
    row = next(k for k in page.json()["keys"] if k["name"] == "TOMTOM_API_KEY")
    assert row["set"] is True and row["here"] is True
    from app import keys
    from app.config import settings
    from app.crm import stored
    from app.db import session
    assert settings().tomtom_api_key == "my-own-tomtom-key"
    with session() as db:
        assert "my-own-tomtom-key" not in stored(db, "keys")                 # kept encrypted
        monkeypatch.setenv("TOMTOM_API_KEY", "")
        keys.load(db)                                                       # after a restart the saved key is used again
        assert settings().tomtom_api_key == "my-own-tomtom-key"
    assert user.post("/api/settings/key", json={"name": "ANTHROPIC_API_KEY", "value": "x"}).status_code == 400     # only the listed keys
    assert user.post("/api/settings/key", json={"name": "SECRET_KEY", "value": "x"}).status_code == 400
    user.post("/api/settings/key", json={"name": "TOMTOM_API_KEY", "value": ""})
    assert {x["key"]: x["on"] for x in user.get("/api/settings").json()["items"]}["tomtom"] is False
    user.post("/api/logout", json={})
    assert user.post("/api/settings/key", json={"name": "TOMTOM_API_KEY", "value": "x"}).status_code == 401      # not without the login
