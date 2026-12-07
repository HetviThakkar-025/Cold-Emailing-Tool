import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .domains import source_kind

EMAIL_STATUSES = ("verified", "likely", "catch_all", "unknown")
SIGHTING_KINDS = ("personal", "generic")
OUTREACH_STATUSES = ("drafted", "test_sent", "contacted", "replied", "no_reply", "meeting")
FOLLOW_UP_DAYS = 5


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class UserProfile(Base):
    __tablename__ = "users_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Browser session (X-Session-Id) that owns this profile; null for rows made before sessions existed.
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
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
    domain: Mapped[str] = mapped_column(String(200))  # bare domain, e.g. "sarvam.ai"
    sector: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str] = mapped_column(String(500))
    founded_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Filled by the email pipeline (MX lookup) and by seeding ("GENERIC:" inboxes).
    mx_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mx_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    generic_email: Mapped[str | None] = mapped_column(String(320), nullable=True)

    founders: Mapped[list["Founder"]] = relationship(back_populates="startup", cascade="all, delete-orphan")
    sightings: Mapped[list["EmailSighting"]] = relationship(back_populates="startup", cascade="all, delete-orphan")

    @property
    def source_kind(self) -> str | None:
        return source_kind(self.source_url, self.domain)


class Founder(Base):
    __tablename__ = "founders"
    __table_args__ = (CheckConstraint(_in("email_status", EMAIL_STATUSES), name="ck_founder_email_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str | None] = mapped_column(String(120), nullable=True)
    education: Mapped[str | None] = mapped_column(Text, nullable=True)
    past_companies: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)  # stored only; never fetched
    source_url: Mapped[str] = mapped_column(String(500))
    enrichment_source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Comma-separated columns that the enrichment pass filled (their source is enrichment_source_url).
    enriched_fields: Mapped[str | None] = mapped_column(String(100), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    email_status: Mapped[str] = mapped_column(String(20), default="unknown")
    email_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    email_method: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email_evidence_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    email_candidates_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    startup: Mapped[Startup] = relationship(back_populates="founders")
    outreach: Mapped[list["Outreach"]] = relationship(back_populates="founder", cascade="all, delete-orphan")

    @property
    def source_kind(self) -> str | None:
        return source_kind(self.source_url, self.startup.domain if self.startup else None)

    def field_source_url(self, column: str) -> str:
        """URL that a column's value came from: the enrichment page if enrichment filled it."""
        filled = (self.enriched_fields or "").split(",")
        if column in filled and self.enrichment_source_url:
            return self.enrichment_source_url
        return self.source_url

    @property
    def email_candidates(self) -> list[dict]:
        return json.loads(self.email_candidates_json) if self.email_candidates_json else []


class EmailSighting(Base):
    """An address on a startup's own domain, seen on one of its public pages by the crawler."""

    __tablename__ = "email_sightings"
    __table_args__ = (CheckConstraint(_in("kind", SIGHTING_KINDS), name="ck_sighting_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    startup_id: Mapped[int] = mapped_column(ForeignKey("startups.id"), index=True)
    address: Mapped[str] = mapped_column(String(320))
    kind: Mapped[str] = mapped_column(String(10))
    page_url: Mapped[str] = mapped_column(String(500))
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    startup: Mapped[Startup] = relationship(back_populates="sightings")


class Outreach(Base):
    __tablename__ = "outreach"
    __table_args__ = (CheckConstraint(_in("status", OUTREACH_STATUSES), name="ck_outreach_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    founder_id: Mapped[int] = mapped_column(ForeignKey("founders.id"), index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    email_subject: Mapped[str] = mapped_column(String(300), default="")
    email_body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="drafted")
    notes: Mapped[str] = mapped_column(Text, default="")
    # Set when the status first becomes "contacted"; a follow-up is due FOLLOW_UP_DAYS later.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    follow_up_due: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    followup_subject: Mapped[str | None] = mapped_column(String(300), nullable=True)
    followup_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    founder: Mapped[Founder] = relationship(back_populates="outreach")

    @property
    def founder_name(self) -> str:
        return self.founder.name

    @property
    def startup_id(self) -> int:
        return self.founder.startup_id

    @property
    def startup_name(self) -> str:
        return self.founder.startup.name

    def mark_sent(self, when: datetime | None = None) -> None:
        """First move to 'contacted': record the send date and when a follow-up is due."""
        if self.sent_at is None:
            self.sent_at = when or _utcnow()
            self.follow_up_due = self.sent_at + timedelta(days=FOLLOW_UP_DAYS)
