from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

# SQLite returns naive datetimes; they are stored in UTC, so say so on the way out.
UtcDatetime = Annotated[datetime, AfterValidator(lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc))]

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
    # What the user did there: each entry is an exact CV bullet (or typed text), kept as provenance.
    details: list[str] = Field(default_factory=list)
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


class ActivityFact(BaseModel):
    """Clubs, sports, volunteering, hackathons: anything outside work and study."""

    name: str
    source_snippet: str | None = None
    source: FactSource = "manual"


class ProjectFact(BaseModel):
    name: str
    tech: list[str] = Field(default_factory=list)
    # What the project does / what the user did: exact CV lines (or typed text).
    details: list[str] = Field(default_factory=list)
    source_snippet: str | None = None
    source: FactSource = "cv"


class ProfileFacts(BaseModel):
    name: ValueFact | None = None
    email: ValueFact | None = None
    city: ValueFact | None = None
    hometown: ValueFact | None = None
    github_url: ValueFact | None = None
    linkedin_url: ValueFact | None = None
    portfolio_url: ValueFact | None = None
    education: list[EducationFact] = Field(default_factory=list)
    companies: list[CompanyFact] = Field(default_factory=list)
    skills: list[SkillFact] = Field(default_factory=list)
    interests: list[InterestFact] = Field(default_factory=list)
    projects: list[ProjectFact] = Field(default_factory=list)
    activities: list[ActivityFact] = Field(default_factory=list)


# ---------- Startups / founders ----------
SourceKind = Literal["primary", "secondary"]
MxProvider = Literal["google", "microsoft", "zoho", "other"]


class StartupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    domain: str
    sector: str | None = None
    city: str | None = None
    stage: str | None = None
    description: str | None = None
    source_url: str
    source_kind: SourceKind | None = None  # primary = source page is on the startup's own domain
    founded_year: int | None = None
    generic_email: str | None = None  # shared inbox (info@...), never a founder's personal address
    mx_ok: bool | None = None
    mx_provider: MxProvider | None = None


class EmailCandidateOut(BaseModel):
    address: str
    pattern: str | None = None
    rank: int
    confidence: float
    is_guess: bool = False
    smtp: Literal["accepted", "rejected", "tempfail"] | None = None
    evidence: list[dict] = Field(default_factory=list)


class FounderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    startup_id: int
    name: str
    role: str | None = None
    education: str | None = None
    past_companies: str | None = None
    city: str | None = None
    linkedin_url: str | None = None
    source_url: str
    source_kind: SourceKind | None = None
    enrichment_source_url: str | None = None
    email: str | None = None
    email_status: EmailStatus
    email_confidence: float
    email_method: str | None = None
    email_evidence_url: str | None = None
    email_candidates: list[EmailCandidateOut] = Field(default_factory=list)


class FounderDetail(FounderOut):
    startup: StartupOut


# ---------- Matches ----------
ReasonType = Literal["same_city", "hometown", "same_college", "past_company", "domain_fit", "sector_interest", "role_fit"]


class ReasonOut(BaseModel):
    """One match reason. Every reason carries evidence from both sides; reasons without it are dropped."""

    type: ReasonType
    label: str  # short chip text, e.g. "Same city: Ahmedabad"
    profile_snippet: str  # the profile line the reason rests on
    founder_or_startup_field: str  # e.g. "startup.city: Ahmedabad"
    source_url: str  # page the founder/startup field came from
    points: float
    terms: list[str] = Field(default_factory=list)  # domain_fit only: top overlapping terms
    value: str = ""  # the matched value (city, institution, company, sector, role or terms)


class MatchOut(BaseModel):
    rank: int
    score: int = Field(ge=0, le=100)
    connection: str | None = None  # label of the strongest reason
    reasons: list[ReasonOut] = Field(default_factory=list)
    founder: FounderOut
    startup: StartupOut


# ---------- Emails ----------
class EmailGenerateIn(BaseModel):
    founder_ids: list[int] = Field(min_length=1, max_length=100)


class ClaimOut(BaseModel):
    """One factual statement in a draft and where it came from."""

    sentence: str
    fact_type: str  # profile.<kind> | founder.<column> | startup.<column>
    fact_ref: str  # the value used
    source: str  # profile snippet, or "field: value" for founder/startup facts
    source_url: str | None = None


class FactUsedOut(BaseModel):
    """A "Facts used" chip: claims de-duplicated, plain names dropped, labelled by type."""

    label: str  # "Your skill", "Your project", "Founder role", "Startup sector", ...
    value: str
    source: str
    source_url: str | None = None


class UnsupportedOut(BaseModel):
    text: str
    kind: Literal["number", "skill", "city", "name", "url", "cgpa", "phone", "product_claim", "cliche", "time"]
    sentence: str


class EmailDraftOut(BaseModel):
    outreach_id: int
    founder_id: int
    email_subject: str
    email_body: str
    word_count: int
    claims: list[ClaimOut]
    facts_used: list[FactUsedOut]
    faithful: bool
    unsupported: list[UnsupportedOut]
    to_email: str | None  # the founder address on record; never used by test-send
    email_status: EmailStatus
    email_confidence: float


class EmailCheckIn(BaseModel):
    text: str
    founder_id: int


class EmailCheckOut(BaseModel):
    faithful: bool
    unsupported: list[UnsupportedOut]
    warnings: list[str]  # human-readable; the user may still save or send
    word_count: int


class FollowupIn(BaseModel):
    outreach_id: int


class FollowupOut(BaseModel):
    outreach_id: int
    founder_id: int
    followup_subject: str
    followup_body: str
    claims: list[ClaimOut]
    facts_used: list[FactUsedOut]
    faithful: bool
    unsupported: list[UnsupportedOut]
    follow_up_due: UtcDatetime | None


class EmailTestSendIn(BaseModel):
    outreach_id: int


class EmailTestSendOut(BaseModel):
    outreach_id: int
    sent_to: EmailStr
    status: OutreachStatus
    intended_recipient: str  # what a real send would have targeted, shown in the footer


# ---------- Outreach ----------
class OutreachOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    founder_id: int
    founder_name: str
    startup_id: int
    startup_name: str
    email_subject: str
    email_body: str
    status: OutreachStatus
    notes: str
    sent_at: UtcDatetime | None = None
    follow_up_due: UtcDatetime | None = None
    followup_subject: str | None = None
    followup_body: str | None = None
    updated_at: UtcDatetime


class OutreachPatch(BaseModel):
    id: int
    email_subject: str | None = None
    email_body: str | None = None
    status: OutreachStatus | None = None
    notes: str | None = None
