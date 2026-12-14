"""The tables. Sample rows have sample = True: they are made again every day so the demo always looks alive."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


def S(n: int = 200, **kw):  # noqa: ANN003, N802
    return mapped_column(String(n), default="", **kw)


def T():  # noqa: N802
    return mapped_column(Text, default="")


def D(**kw):  # noqa: ANN003, N802
    return mapped_column(DateTime(timezone=True), nullable=True, **kw)


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    kind: Mapped[str] = S(10)            # buyer or seller
    name: Mapped[str] = S(120)
    phone: Mapped[str] = S(40, index=True)
    car: Mapped[str] = S(200)            # the car wanted, or the car to sell
    source: Mapped[str] = S(30)          # WhatsApp, Phone call, Website, Instagram, Facebook ad, Walk-in, Referral
    stage: Mapped[str] = S(20)           # new, contacted, hot, test_drive, offer, won, lost
    heat: Mapped[str] = S(10)            # hot, warm, cold
    reason: Mapped[str] = S(300)
    lang: Mapped[str] = S(5)             # en or ar
    thread: Mapped[str] = S(80, index=True)   # wa:<number> or test:<id>: where the AI talks to this lead
    last_customer_at: Mapped[datetime | None] = D()
    followups: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    """One line of a lead's history."""
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lead_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = S(20)            # note, stage, whatsapp, call, estimate, drive, followup, alert
    text: Mapped[str] = T()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    thread: Mapped[str] = S(80, index=True)
    role: Mapped[str] = S(10)            # customer, ai, system
    kind: Mapped[str] = S(10)            # text, cars, drive, estimate, notice
    text: Mapped[str] = T()
    data: Mapped[str] = T()
    external_id: Mapped[str] = S(120, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TestDrive(Base):
    __tablename__ = "test_drives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    code: Mapped[str] = S(12, index=True)
    lead_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    ref: Mapped[str] = S(12)
    name: Mapped[str] = S(120)
    phone: Mapped[str] = S(40)
    day: Mapped[str] = S(10)
    time: Mapped[str] = S(5)
    source: Mapped[str] = S(20)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Estimate(Base):
    __tablename__ = "estimates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    lead_id: Mapped[int] = mapped_column(Integer, default=0)
    make: Mapped[str] = S(40)
    model: Mapped[str] = S(60)
    year: Mapped[int] = mapped_column(Integer, default=0)
    km: Mapped[int] = mapped_column(Integer, default=0)
    condition: Mapped[str] = S(12)
    spec: Mapped[str] = S(10)            # gcc or import
    low: Mapped[int] = mapped_column(Integer, default=0)
    mid: Mapped[int] = mapped_column(Integer, default=0)
    high: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[str] = S(10)
    reason: Mapped[str] = T()
    detail: Mapped[str] = T()            # JSON: the similar cars and the car facts
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Listing(Base):
    """A car for sale on another dealer's website: an asking price."""
    __tablename__ = "listings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    business_id: Mapped[int] = mapped_column(Integer, default=0, index=True)
    dealer: Mapped[str] = S(160)
    make: Mapped[str] = S(40, index=True)
    model: Mapped[str] = S(60)
    year: Mapped[int] = mapped_column(Integer, default=0)
    km: Mapped[int] = mapped_column(Integer, default=0)
    price: Mapped[int] = mapped_column(Integer, default=0)
    url: Mapped[str] = S(300)


class Sale(Base):
    """A car this dealer sold: a real sold price."""
    __tablename__ = "sales"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    make: Mapped[str] = S(40, index=True)
    model: Mapped[str] = S(60)
    year: Mapped[int] = mapped_column(Integer, default=0)
    km: Mapped[int] = mapped_column(Integer, default=0)
    price: Mapped[int] = mapped_column(Integer, default=0)
    spec: Mapped[str] = S(10)
    sold_on: Mapped[str] = S(10)


class Business(Base):
    __tablename__ = "businesses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    key: Mapped[str] = S(170, unique=True)   # what makes two finds the same business
    name: Mapped[str] = S(160)
    kind: Mapped[str] = S(12)            # rental, leasing, office, garage, dealer
    city: Mapped[str] = S(40)
    area: Mapped[str] = S(120)
    address: Mapped[str] = S(300)
    phone: Mapped[str] = S(40)
    website: Mapped[str] = S(300)
    email: Mapped[str] = S(200)
    lat: Mapped[float] = mapped_column(Float, default=0.0)
    lng: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = S(60)
    scanned: Mapped[bool] = mapped_column(Boolean, default=False)
    site_note: Mapped[str] = S(200)
    status: Mapped[str] = S(14)          # new, emailed, opened, clicked, replied, unsubscribed
    reply: Mapped[str] = S(400)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    name: Mapped[str] = S(120)
    status: Mapped[str] = S(12)          # writing, ready, sending
    note: Mapped[str] = S(300)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Email(Base):
    __tablename__ = "emails"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(Integer, index=True)
    business_id: Mapped[int] = mapped_column(Integer, index=True)
    step: Mapped[int] = mapped_column(Integer, default=0)     # 0 first email, 1 day 3, 2 day 7
    subject: Mapped[str] = S(200)
    body: Mapped[str] = T()
    token: Mapped[str] = S(40, index=True)
    due_at: Mapped[datetime | None] = D()
    sent_at: Mapped[datetime | None] = D()
    real: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_at: Mapped[datetime | None] = D()
    clicked_at: Mapped[datetime | None] = D()


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False)
    call_id: Mapped[str] = S(80, index=True)
    lead_id: Mapped[int] = mapped_column(Integer, default=0)
    direction: Mapped[str] = S(10)       # inbound or outbound
    mode: Mapped[str] = S(10)            # phone or browser
    status: Mapped[str] = S(10)          # calling, ended, done
    name: Mapped[str] = S(120)
    phone: Mapped[str] = S(40)
    duration_sec: Mapped[int] = mapped_column(Integer, default=0)
    transcript: Mapped[str] = T()
    recording_url: Mapped[str] = S(600)
    summary: Mapped[str] = T()
    heat: Mapped[str] = S(10)
    reason: Mapped[str] = S(300)
    booked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    day: Mapped[str] = S(10, index=True)
    text: Mapped[str] = T()
    sent_to: Mapped[str] = S(200)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = T()
