from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

EmailStatus = Literal["verified", "likely", "catch_all", "unknown"]
OutreachStatus = Literal["drafted", "test_sent", "contacted", "replied", "no_reply", "meeting"]


# cv: text of the CV; cv_link: a hyperlink annotation in the CV PDF; manual: typed by the user
FactSource = Literal["cv", "cv_link", "manual"]


# ---------- Profile facts ----------
# Every fact carries provenance: source_snippet is the exact line it came from
# (a CV line, or the text the user typed). Downstream email generation only
# uses facts that have a snippet.
class ValueFact(BaseModel):
    value: str
    source_snippet: str | None = None
    source: FactSource = "cv"


class EducationFact(BaseModel):
    institution: str | None = None
    degree: str | None = None
    field: str | None = None
    year: int | None = None  # end_year when known, otherwise start_year
    start_year: int | None = None
    end_year: int | None = None  # None when ongoing ("Present")
    source_snippet: str | None = None
    source: FactSource = "cv"


class CompanyFact(BaseModel):
    name: str
    role: str | None = None
    source_snippet: str | None = None
    source: FactSource = "cv"


class SkillFact(BaseModel):
    name: str
    category: str | None = None
    source_snippet: str | None = None
    source: FactSource = "cv"


class InterestFact(BaseModel):
    name: str
    source_snippet: str | None = None
    source: FactSource = "cv"


class ProjectFact(BaseModel):
    name: str
    tech: list[str] = Field(default_factory=list)
    source_snippet: str | None = None
    source: FactSource = "cv"


class ProfileFacts(BaseModel):
    name: ValueFact | None = None
    email: ValueFact | None = None
    city: ValueFact | None = None
    github_url: ValueFact | None = None
    linkedin_url: ValueFact | None = None
    portfolio_url: ValueFact | None = None
    education: list[EducationFact] = Field(default_factory=list)
    companies: list[CompanyFact] = Field(default_factory=list)
    skills: list[SkillFact] = Field(default_factory=list)
    interests: list[InterestFact] = Field(default_factory=list)
    projects: list[ProjectFact] = Field(default_factory=list)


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
