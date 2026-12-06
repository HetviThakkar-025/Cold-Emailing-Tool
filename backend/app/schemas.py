from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EmailStatus = Literal["verified", "likely", "catch_all", "unknown"]
OutreachStatus = Literal["drafted", "test_sent", "contacted", "replied", "no_reply", "meeting"]


def split_lines(value: str) -> list[str]:
    return [v.strip() for v in value.splitlines() if v.strip()]


def join_lines(values: list[str]) -> str:
    return "\n".join(v.strip() for v in values if v.strip())


# ---------- Profile ----------
class ProfileIn(BaseModel):
    education: list[str] = Field(default_factory=list)
    companies: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    interests: list[str] = Field(default_factory=list)
    city: str = ""


class ProfileOut(ProfileIn):
    id: int
    raw_text: str = ""


# ---------- Startups / founders ----------
class StartupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    domain: str
    sector: str
    city: str
    stage: str
    description: str
    source_url: str


class FounderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    startup_id: int
    name: str
    role: str
    education: str
    past_companies: str
    city: str
    linkedin_url: str
    source_url: str
    email: str
    email_status: EmailStatus
    email_confidence: float
    email_method: str


class FounderDetail(FounderOut):
    startup: StartupOut


# ---------- Matches ----------
class MatchOut(BaseModel):
    founder: FounderOut
    startup: StartupOut
    score: float = Field(ge=0, le=1)
    reasons: list[str] = Field(default_factory=list)


# ---------- Emails ----------
class EmailGenerateIn(BaseModel):
    founder_id: int


class EmailDraftOut(BaseModel):
    outreach_id: int
    founder_id: int
    email_subject: str
    email_body: str


class EmailTestSendIn(BaseModel):
    outreach_id: int


class EmailTestSendOut(BaseModel):
    outreach_id: int
    sent_to: EmailStr
    status: OutreachStatus


# ---------- Outreach ----------
class OutreachOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    founder_id: int
    email_subject: str
    email_body: str
    status: OutreachStatus
    notes: str
    updated_at: datetime


class OutreachPatch(BaseModel):
    id: int
    email_subject: str | None = None
    email_body: str | None = None
    status: OutreachStatus | None = None
    notes: str | None = None
