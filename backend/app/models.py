from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

EMAIL_STATUSES = ("verified", "likely", "catch_all", "unknown")
OUTREACH_STATUSES = ("drafted", "test_sent", "contacted", "replied", "no_reply", "meeting")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class UserProfile(Base):
    __tablename__ = "users_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # List-like fields are stored as newline-separated text.
    education: Mapped[str] = mapped_column(Text, default="")
    companies: Mapped[str] = mapped_column(Text, default="")
    skills: Mapped[str] = mapped_column(Text, default="")
    interests: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(120), default="")
    raw_text: Mapped[str] = mapped_column(Text, default="")  # phone numbers removed
    github_url: Mapped[str] = mapped_column(String(500), default="")
    linkedin_url: Mapped[str] = mapped_column(String(500), default="")
    portfolio_url: Mapped[str] = mapped_column(String(500), default="")
    # Full ProfileFacts JSON (with provenance); the columns above are flat summaries.
    facts_json: Mapped[str] = mapped_column(Text, default="")


class Startup(Base):
    __tablename__ = "startups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    domain: Mapped[str] = mapped_column(String(200), default="")
    sector: Mapped[str] = mapped_column(String(120), default="")
    city: Mapped[str] = mapped_column(String(120), default="")
    stage: Mapped[str] = mapped_column(String(60), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")

    founders: Mapped[list["Founder"]] = relationship(back_populates="startup", cascade="all, delete-orphan")


class Founder(Base):
    __tablename__ = "founders"
    __table_args__ = (CheckConstraint(_in("email_status", EMAIL_STATUSES), name="ck_founder_email_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(120), default="")
    education: Mapped[str] = mapped_column(Text, default="")
    past_companies: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(120), default="")
    linkedin_url: Mapped[str] = mapped_column(String(500), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    email: Mapped[str] = mapped_column(String(320), default="")
    email_status: Mapped[str] = mapped_column(String(20), default="unknown")
    email_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    email_method: Mapped[str] = mapped_column(String(120), default="")

    startup: Mapped[Startup] = relationship(back_populates="founders")
    outreach: Mapped[list["Outreach"]] = relationship(back_populates="founder", cascade="all, delete-orphan")


class Outreach(Base):
    __tablename__ = "outreach"
    __table_args__ = (CheckConstraint(_in("status", OUTREACH_STATUSES), name="ck_outreach_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    founder_id: Mapped[int] = mapped_column(ForeignKey("founders.id"), index=True)
    email_subject: Mapped[str] = mapped_column(String(300), default="")
    email_body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="drafted")
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    founder: Mapped[Founder] = relationship(back_populates="outreach")
