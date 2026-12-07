"""Rank founders against the saved profile, with evidence for every reason.

Each signal compares one profile fact (with its source_snippet) against one stored
founder/startup field (with the URL it came from). A signal that cannot name both
sides is dropped, so a reason like "similar background" can never appear.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from sklearn.feature_extraction.text import TfidfVectorizer

from ..models import Founder, Startup
from ..schemas import EducationFact, ProfileFacts
from .cv_extract import match_city, match_skills

# Points per signal. ASSUMPTIONS, not measured: hand-picked so a shared college or past
# employer outranks a shared city, and topical fit sits in between. Revisit with reply data.
SIGNAL_WEIGHTS: dict[str, float] = {
    "same_college": 30.0,
    "past_company": 25.0,
    "domain_fit": 20.0,  # scaled by TF-IDF cosine, see DOMAIN_FIT_*
    "same_city": 15.0,
    "sector_interest": 15.0,
    "hometown": 10.0,
    "role_fit": 5.0,  # technical founders: the user wants engineering internships
}
# ASSUMPTIONS, not measured: cosine below MIN gives no reason; at FULL or above gives full points.
# Startup descriptions are one sentence, so cosines are small (about 0.06 for a clear topical
# overlap on the seed data); the thresholds are set for that scale.
DOMAIN_FIT_MIN = 0.02
DOMAIN_FIT_FULL = 0.10
DOMAIN_FIT_TOP_TERMS = 5

# ASSUMPTIONS: what counts as an interest in each sector in the dataset. Phrases match whole words.
SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ai/ml": ("ai", "ml", "artificial intelligence", "machine learning", "deep learning", "nlp",
              "llm", "llms", "generative ai", "computer vision", "speech", "voice ai"),
    "fintech": ("fintech", "finance", "financial", "payments", "banking", "lending", "insurtech", "credit"),
    "climate tech": ("climate", "climate tech", "sustainability", "clean energy", "renewable",
                     "renewables", "energy", "ev", "electric vehicles", "recycling", "carbon"),
    "developer tools": ("developer tools", "devtools", "dev tools", "developer experience", "open source",
                        "devops", "infrastructure"),
    "b2b saas": ("saas", "b2b", "b2b saas", "enterprise software", "enterprise"),
}

TECH_SKILL_CATEGORIES = {"language", "backend", "frontend", "ml", "data", "devtools", "cloud", "database",
                         "mobile", "fundamentals"}
_TECH_ROLE_RE = re.compile(
    r"\bCTO\b|chief technology|\bengineering\b|\bengineer\b|\btechnical\b|\barchitect\b|\bVP\s*Eng", re.IGNORECASE
)

# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------
_INSTITUTION_ABBREV = {
    "iit": "indian institute of technology",
    "iim": "indian institute of management",
    "iiit": "indian institute of information technology",
    "nit": "national institute of technology",
    "iisc": "indian institute of science",
    "iiser": "indian institute of science education and research",
    "bits": "birla institute of technology and science",
    "dtu": "delhi technological university",
    "nsut": "netaji subhas university of technology",
}
_CITY_RENAMES = {"bombay": "mumbai", "bangalore": "bengaluru", "madras": "chennai", "calcutta": "kolkata",
                 "gurgaon": "gurugram", "baroda": "vadodara", "poona": "pune"}
# Last words that make an institution name too generic to prefix-match ("Indian Institute of Technology").
_GENERIC_INSTITUTION_WORDS = {"technology", "management", "science", "sciences", "engineering", "university",
                              "college", "institute", "research", "of", "and"}

_SCHOOL_LEVEL_RE = re.compile(
    r"\b(?:class|std|standard|grade)\.?\s*(?:x|xii|10|12)(?:th)?\b"
    r"|\b(?:hsc|ssc|cbse|icse|isc|gseb|matriculation|intermediate|higher secondary|senior secondary"
    r"|secondary school|high school|junior college|10th|12th|xii)\b",
    re.IGNORECASE,
)
_SCHOOL_NAME_RE = re.compile(r"\bschool\b|vidyalaya|\bjunior college\b|\bhigh school\b", re.IGNORECASE)
_HIGHER_ED_RE = re.compile(r"universit|institute|\bcollege of\b|\biit\b|\bnit\b|\biiit\b|\bbits\b", re.IGNORECASE)

_COMPANY_SUFFIXES = {"pvt", "private", "ltd", "limited", "inc", "llp", "llc", "corp", "corporation", "co",
                     "technologies", "technology", "labs", "solutions", "software", "services", "the", "india"}


def _words(text: str) -> list[str]:
    text = text.lower().replace("&", " and ").replace(".", "")  # "I.I.T." -> "iit"
    return re.findall(r"[a-z0-9]+", text)


def normalise_institution(name: str) -> str:
    """'IIT Delhi' and 'Indian Institute of Technology, Delhi' both become
    'indian institute of technology delhi'."""
    out: list[str] = []
    for w in _words(name):
        if w == "the":
            continue
        w = _CITY_RENAMES.get(w, w)
        out.extend(_INSTITUTION_ABBREV.get(w, w).split())
    return " ".join(out)


def institutions_match(a: str, b: str) -> bool:
    na, nb = normalise_institution(a), normalise_institution(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = sorted((na.split(), nb.split()), key=len)
    # "IIT Delhi" vs "IIT Delhi New Delhi": allowed. "IIT" vs "IIT Delhi": too generic, refused.
    return (
        len(short) >= 4
        and long_[: len(short)] == short
        and short[-1] not in _GENERIC_INSTITUTION_WORDS
    )


def is_school_level(e: EducationFact) -> bool:
    """Class X/XII, HSC/SSC, CBSE and the like: not a college, never a 'same college' signal."""
    level = " ".join(p for p in (e.degree, e.field) if p)
    if level and _SCHOOL_LEVEL_RE.search(level):
        return True
    inst = e.institution or ""
    if _SCHOOL_LEVEL_RE.search(inst):
        return True
    return bool(_SCHOOL_NAME_RE.search(inst)) and not _HIGHER_ED_RE.search(inst)


def normalise_company(name: str) -> str:
    words = _words(name)
    kept = [w for w in words if w not in _COMPANY_SUFFIXES]
    return " ".join(kept or words)


def canonical_city(text: str | None) -> str | None:
    if not text or not text.strip():
        return None
    return match_city(text) or text.strip().title()


def _split_list(text: str | None, seps: str = r"[;,\n]") -> list[str]:
    return [p.strip() for p in re.split(seps, text or "") if p.strip()]


def _has_phrase(haystack: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", haystack) is not None


# ---------------------------------------------------------------------------
# Reasons
# ---------------------------------------------------------------------------
@dataclass
class Reason:
    type: str
    label: str
    profile_snippet: str
    founder_or_startup_field: str
    source_url: str
    points: float
    terms: list[str] = field(default_factory=list)
    value: str = ""  # the matched value itself (city, institution, company, sector, role, terms)
    snippets: list[str] = field(default_factory=list)  # each profile line, when there are several

    @property
    def profile_snippets(self) -> list[str]:
        return self.snippets or [self.profile_snippet]

    def has_evidence(self) -> bool:
        return bool(
            (self.profile_snippet or "").strip()
            and (self.founder_or_startup_field or "").strip()
            and (self.source_url or "").strip()
        )


@dataclass
class Match:
    founder: Founder
    score: int
    reasons: list[Reason]
    rank: int = 0

    @property
    def startup(self) -> Startup:
        return self.founder.startup

    @property
    def connection(self) -> str | None:
        return self.reasons[0].label if self.reasons else None


def _city_reasons(facts: ProfileFacts, founder: Founder) -> list[Reason]:
    startup = founder.startup
    out: list[Reason] = []
    for kind, fact in (("same_city", facts.city), ("hometown", facts.hometown)):
        if fact is None:
            continue
        mine = canonical_city(fact.value)
        if not mine:
            continue
        prefix = "Same city" if kind == "same_city" else "Hometown"
        if canonical_city(founder.city) == mine:
            out.append(Reason(kind, f"{prefix}: {mine}", fact.source_snippet or "",
                              f"founder.city: {founder.city}", founder.field_source_url("city"),
                              SIGNAL_WEIGHTS[kind], value=mine))
        elif canonical_city(startup.city) == mine:
            out.append(Reason(kind, f"{prefix}: {mine}", fact.source_snippet or "",
                              f"startup.city: {startup.city}", startup.source_url, SIGNAL_WEIGHTS[kind], value=mine))
    return out


def _college_reason(facts: ProfileFacts, founder: Founder) -> Reason | None:
    if not (founder.education or "").strip():
        return None
    pieces: list[str] = []
    for segment in _split_list(founder.education, r"[;\n]"):
        pieces.append(segment)
        pieces.extend(_split_list(segment, r","))
    for edu in facts.education:
        if not edu.institution or is_school_level(edu):
            continue
        for piece in pieces:
            if institutions_match(edu.institution, piece):
                return Reason("same_college", f"Same college: {piece}", edu.source_snippet or "",
                              f"founder.education: {founder.education}", founder.field_source_url("education"),
                              SIGNAL_WEIGHTS["same_college"], value=piece)
    return None


def _company_reason(facts: ProfileFacts, founder: Founder) -> Reason | None:
    theirs = {normalise_company(c): c for c in _split_list(founder.past_companies)}
    for company in facts.companies:
        key = normalise_company(company.name)
        if key and key in theirs:
            return Reason("past_company", f"Both worked at {theirs[key]}", company.source_snippet or "",
                          f"founder.past_companies: {founder.past_companies}",
                          founder.field_source_url("past_companies"), SIGNAL_WEIGHTS["past_company"],
                          value=theirs[key])
    return None


def sector_keywords(sector: str) -> tuple[str, ...]:
    key = sector.strip().lower()
    if key in SECTOR_KEYWORDS:
        return SECTOR_KEYWORDS[key]
    return (key, *[w for w in re.split(r"[/\s]+", key) if len(w) > 1])


def _sector_reason(facts: ProfileFacts, startup: Startup) -> Reason | None:
    if not startup.sector:
        return None
    keywords = sector_keywords(startup.sector)
    for interest in facts.interests:
        text = " ".join(_words(interest.name))
        if any(_has_phrase(text, " ".join(_words(kw))) for kw in keywords):
            return Reason("sector_interest", f"Interested in {startup.sector}", interest.source_snippet or "",
                          f"startup.sector: {startup.sector}", startup.source_url, SIGNAL_WEIGHTS["sector_interest"],
                          value=startup.sector)
    return None


def _role_reason(facts: ProfileFacts, founder: Founder) -> Reason | None:
    if not founder.role or not _TECH_ROLE_RE.search(founder.role):
        return None
    skill = next((s for s in facts.skills if s.category in TECH_SKILL_CATEGORIES and s.source_snippet), None)
    if skill is None:
        return None
    return Reason("role_fit", f"Technical founder: {founder.role}", skill.source_snippet or "",
                  f"founder.role: {founder.role}", founder.source_url, SIGNAL_WEIGHTS["role_fit"], value=founder.role)


# ---------------------------------------------------------------------------
# Domain fit (TF-IDF)
# ---------------------------------------------------------------------------
def profile_items(facts: ProfileFacts) -> list[tuple[str, str]]:
    """(text, source_snippet) pairs that describe what the user works on."""
    items: list[tuple[str, str]] = []
    items += [(s.name, s.source_snippet or "") for s in facts.skills]
    items += [(" ".join([p.name, *p.tech]), p.source_snippet or "") for p in facts.projects]
    items += [(i.name, i.source_snippet or "") for i in facts.interests]
    items += [(a.name, a.source_snippet or "") for a in facts.activities]
    return [(t, s) for t, s in items if t.strip() and s.strip()]


def startup_text(startup: Startup) -> str:
    return " ".join(p for p in (startup.description, startup.sector) if p)


_ACRONYMS = {"ai", "ml", "nlp", "llm", "api", "sdk", "gpu", "ui", "ux", "iot", "ocr", "rag", "saas", "erp", "crm",
             "kyc", "upi", "emr", "ev", "b2b", "gis", "sql", "aws", "ci", "cd", "ar", "vr", "hr"}


_MIXED_CASE = {"saas": "SaaS", "paas": "PaaS", "fintech": "fintech", "devops": "DevOps", "genai": "GenAI"}


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9+#]", "", text.lower())


def display_term(term: str) -> str:
    """A lowercase TF-IDF term as people write it: "ci cd" -> "CI/CD", "llms" -> "LLMs", "ai" -> "AI"."""
    for skill in match_skills(term):
        if _letters(skill) == _letters(term):
            return skill

    def word(w: str) -> str:
        if w in _MIXED_CASE:
            return _MIXED_CASE[w]
        if w in _ACRONYMS:
            return w.upper()
        if w.endswith("s") and w[:-1] in _ACRONYMS:
            return w[:-1].upper() + "s"
        return w

    return " ".join(word(w) for w in term.split())


class DomainFit:
    """TF-IDF over all startup texts plus the profile text, fitted once per ranking."""

    def __init__(self, facts: ProfileFacts, startups: Iterable[Startup]):
        self.items = profile_items(facts)
        self.startups = {s.id: s for s in startups}
        self.vectors: dict[int, object] = {}
        self.profile_vec = None
        docs = [startup_text(s) for s in self.startups.values()]
        profile_doc = " . ".join(t for t, _ in self.items)
        if not profile_doc.strip() or not any(d.strip() for d in docs):
            return
        self.vectorizer = TfidfVectorizer(
            stop_words="english", ngram_range=(1, 2), sublinear_tf=True,
            token_pattern=r"(?u)\b[a-z0-9][a-z0-9+#]+\b",
        )
        matrix = self.vectorizer.fit_transform([*docs, profile_doc])
        self.vocab = self.vectorizer.get_feature_names_out()
        self.analyze = self.vectorizer.build_analyzer()
        self.profile_vec = matrix[len(docs)]
        for i, sid in enumerate(self.startups):
            self.vectors[sid] = matrix[i]

    def score(self, startup: Startup) -> tuple[float, list[str]]:
        if self.profile_vec is None or startup.id not in self.vectors:
            return 0.0, []
        vec = self.vectors[startup.id]
        product = vec.multiply(self.profile_vec)  # rows are L2-normalised, so the sum is the cosine
        cosine = float(product.sum())
        coo = product.tocoo()
        ranked = [str(self.vocab[col]) for col, _ in sorted(zip(coo.col, coo.data), key=lambda t: -t[1])]
        phrases = [t for t in ranked if " " in t]
        terms: list[str] = []
        for term in ranked:
            # A shared phrase replaces its words: "speech recognition", not "speech", "recognition".
            term = next((p for p in phrases if term in p.split()), term)
            if term in terms or any(term in t.split() for t in terms):
                continue
            terms.append(term)
            if len(terms) == DOMAIN_FIT_TOP_TERMS:
                break
        return cosine, terms

    def reason(self, startup: Startup) -> Reason | None:
        cosine, terms = self.score(startup)
        shown = [display_term(t) for t in terms]
        if cosine < DOMAIN_FIT_MIN or not terms:
            return None
        snippets: list[str] = []
        for text, snippet in self.items:
            grams = set(self.analyze(text))
            if any(t in grams for t in terms) and snippet not in snippets:
                snippets.append(snippet)
        points = SIGNAL_WEIGHTS["domain_fit"] * min(1.0, cosine / DOMAIN_FIT_FULL)
        fields = []
        if startup.description:
            fields.append(f"startup.description: {startup.description}")
        if startup.sector:
            fields.append(f"startup.sector: {startup.sector}")
        return Reason("domain_fit", f"Domain fit: {', '.join(shown[:3])}", " | ".join(snippets[:3]),
                      "; ".join(fields), startup.source_url, round(points, 1), terms, value=", ".join(shown),
                      snippets=snippets[:3])


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------
def reasons_for(facts: ProfileFacts, founder: Founder, domain: DomainFit) -> list[Reason]:
    candidates: list[Reason | None] = [
        *_city_reasons(facts, founder),
        _college_reason(facts, founder),
        _company_reason(facts, founder),
        domain.reason(founder.startup),
        _sector_reason(facts, founder.startup),
        _role_reason(facts, founder),
    ]
    reasons = [r for r in candidates if r is not None and r.has_evidence()]  # no evidence, no reason
    reasons.sort(key=lambda r: -r.points)
    return reasons


def rank_founders(facts: ProfileFacts, founders: list[Founder]) -> list[Match]:
    domain = DomainFit(facts, {f.startup.id: f.startup for f in founders}.values())
    matches = []
    for founder in founders:
        reasons = reasons_for(facts, founder, domain)
        score = min(100, round(sum(r.points for r in reasons)))
        matches.append(Match(founder, score, reasons))
    matches.sort(key=lambda m: (-m.score, -len(m.reasons), m.founder.id))
    for i, m in enumerate(matches, start=1):
        m.rank = i
    return matches


def filter_matches(
    matches: list[Match],
    *,
    sector: str | None = None,
    city: str | None = None,
    status: str | None = None,
    q: str | None = None,
) -> list[Match]:
    out = matches
    if sector:
        out = [m for m in out if (m.startup.sector or "").lower() == sector.strip().lower()]
    if city:
        wanted = canonical_city(city)
        out = [m for m in out if wanted in (canonical_city(m.startup.city), canonical_city(m.founder.city))]
    if status:
        out = [m for m in out if m.founder.email_status == status]
    if q and q.strip():
        needle = q.strip().lower()
        out = [m for m in out if needle in m.founder.name.lower() or needle in m.startup.name.lower()]
    return out
