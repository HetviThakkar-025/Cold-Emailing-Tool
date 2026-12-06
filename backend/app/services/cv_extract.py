"""Rule-based CV extraction: PDF -> text -> ProfileFacts.

No ML and no network calls. Every fact records the exact CV line it came
from in `source_snippet` so later steps can refuse to use unsupported facts.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field as dc_field
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader

from ..schemas import (
    CompanyFact,
    EducationFact,
    InterestFact,
    ProfileFacts,
    ProjectFact,
    SkillFact,
    ValueFact,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class CvExtractError(ValueError):
    """The upload could not be turned into text."""


class ScannedPdfError(CvExtractError):
    """At least one page has no extractable text (image-only / scanned)."""


# --------------------------------------------------------------------------
# PDF -> text
# --------------------------------------------------------------------------
def extract_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:  # pypdf raises many different error types
        raise CvExtractError(f"Could not read the PDF: {exc}") from exc

    if not pages:
        raise CvExtractError("The PDF has no pages.")
    empty = [str(i) for i, text in enumerate(pages, start=1) if not text.strip()]
    if empty:
        label = "Page" if len(empty) == 1 else "Pages"
        raise ScannedPdfError(
            f"{label} {', '.join(empty)} contain no extractable text. This PDF looks scanned "
            "(image-only). Upload a text-based PDF exported from Word/Google Docs/LaTeX, "
            "or enter your profile manually."
        )
    return "\n".join(pages)


def extract_profile(data: bytes) -> tuple[str, ProfileFacts]:
    text = extract_text(data)
    return text, parse_profile(text)


# --------------------------------------------------------------------------
# Term matching (skills taxonomy, cities)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class _Term:
    pattern: re.Pattern[str]
    canonical: str
    category: str | None
    length: int


def _compile_terms(entries: list[dict]) -> list[_Term]:
    terms: list[_Term] = []
    for entry in entries:
        canonical = entry["name"]
        category = entry.get("category")
        case_sensitive = set(entry.get("case_sensitive", []))
        insensitive = ({canonical, *entry.get("aliases", [])}) - case_sensitive
        variants = [(a, re.IGNORECASE) for a in insensitive] + [(a, 0) for a in case_sensitive]
        for alias, flags in variants:
            body = r"\s+".join(re.escape(part) for part in alias.split())
            # Short case-sensitive tokens (Go, R, AI, ML) must not touch a hyphenated word.
            strict = flags == 0 and len(alias) <= 3
            before = r"(?<![\w+#.\-])" if strict else r"(?<![\w+#.])"
            after = r"(?![\w+#&]|-\w)" if strict else r"(?![\w+#&])"
            terms.append(_Term(re.compile(before + body + after, flags), canonical, category, len(alias)))
    terms.sort(key=lambda t: -t.length)  # longest alias wins on overlap
    return terms


@lru_cache
def _skill_terms() -> list[_Term]:
    data = json.loads((DATA_DIR / "skills.json").read_text(encoding="utf-8"))
    return _compile_terms(data["skills"])


@lru_cache
def _city_terms() -> list[_Term]:
    data = json.loads((DATA_DIR / "cities.json").read_text(encoding="utf-8"))
    return _compile_terms(data["cities"])


_LINK_RE = re.compile(
    r"(?:https?://|www\.)\S+|\S+@\S+|\b[\w.-]+\.(?:com|in|io|dev|org|net|me|ai|app|co)/\S*",
    re.IGNORECASE,
)


def _find(terms: list[_Term], text: str) -> list[_Term]:
    """Non-overlapping matches in reading order, longest alias first."""
    text = _LINK_RE.sub(lambda m: " " * len(m.group(0)), text)
    taken: list[tuple[int, int]] = []
    hits: list[tuple[int, _Term]] = []
    for term in terms:
        for m in term.pattern.finditer(text):
            start, end = m.span()
            if any(start < e and s < end for s, e in taken):
                continue
            taken.append((start, end))
            hits.append((start, term))
    hits.sort(key=lambda h: h[0])
    return [t for _, t in hits]


def _unique(terms: list[_Term]) -> list[_Term]:
    seen: set[str] = set()
    out = []
    for t in terms:
        if t.canonical not in seen:
            seen.add(t.canonical)
            out.append(t)
    return out


def match_skills(text: str) -> list[str]:
    """Canonical skill names mentioned in `text`, in order, without duplicates."""
    return [t.canonical for t in _unique(_find(_skill_terms(), text))]


def match_city(text: str) -> str | None:
    hits = _find(_city_terms(), text)
    return hits[0].canonical if hits else None


def _is_city(text: str) -> bool:
    return len(text.split()) <= 3 and match_city(text) is not None


# --------------------------------------------------------------------------
# Lines and sections
# --------------------------------------------------------------------------
@dataclass
class _Line:
    raw: str  # exact CV line (stripped) -> used as source_snippet
    text: str  # bullet removed, whitespace normalised -> used for parsing
    bullet: bool
    section: str = "header"


_BULLET_RE = re.compile(
    r"^(?:[•●▪■◦‣⁃∙·➢➤✓✔▸►▶→]+\s*"
    r"|[-*>–—o]\s+)"
)

_SECTION_PHRASES: dict[str, list[str]] = {
    "education": [
        "education", "academic background", "academics", "academic qualifications",
        "educational qualifications", "qualifications", "education and training",
    ],
    "experience": [
        "experience", "work experience", "professional experience", "employment",
        "employment history", "work history", "internships", "internship",
        "internship experience", "industry experience", "experience and internships",
    ],
    "projects": [
        "projects", "personal projects", "academic projects", "key projects",
        "selected projects", "project work", "side projects", "project experience",
    ],
    "skills": [
        "skills", "technical skills", "key skills", "core skills", "skills and tools",
        "tools and technologies", "technologies", "tech stack", "core competencies",
        "skill set", "skillset", "technical proficiency", "skills and technologies",
    ],
    "interests": [
        "interests", "hobbies", "hobbies and interests", "interests and hobbies",
        "areas of interest", "personal interests",
    ],
    "other": [
        "summary", "profile", "professional summary", "objective", "career objective",
        "about", "about me", "certifications", "certificates", "achievements", "awards",
        "honors", "honours", "awards and achievements", "publications", "languages",
        "positions of responsibility", "leadership", "extracurricular activities",
        "extracurriculars", "extra curricular activities", "activities", "volunteering",
        "volunteer experience", "references", "contact", "personal details", "declaration",
    ],
}


def _squash(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower().replace("&", "and"))


_HEADINGS = {_squash(p): section for section, phrases in _SECTION_PHRASES.items() for p in phrases}
# Headings that may carry content on the same line, e.g. "Skills: Python, Docker".
_INLINE_HEADINGS = {_squash(p) for p in (
    "skills", "technical skills", "key skills", "education", "interests", "hobbies", "areas of interest",
)}


def _despace(text: str) -> str:
    """'S K I L L S' -> 'SKILLS'."""
    tokens = text.split()
    if len(tokens) >= 3 and sum(len(t) == 1 for t in tokens) / len(tokens) >= 0.8:
        return "".join(tokens)
    return text


def _heading(text: str) -> tuple[str, str] | None:
    if not re.search(r"\d", text) and len(text) <= 48:
        collapsed = _despace(text)
        if len(collapsed.split()) <= 5:
            section = _HEADINGS.get(_squash(collapsed))
            if section:
                return section, ""
    m = re.match(r"^([^:]{2,40}):\s*(\S.*)$", text)
    if m and _squash(_despace(m.group(1))) in _INLINE_HEADINGS:
        return _HEADINGS[_squash(_despace(m.group(1)))], m.group(2).strip()
    return None


def _normalise(text: str) -> str:
    text = text.replace(" ", " ").replace("​", "")
    text = re.sub(r"\t|\s{3,}", " | ", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _prepare(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for raw in text.splitlines():
        raw = raw.strip()
        norm = _normalise(raw)
        if not norm or re.fullmatch(r"[\W_]+", norm):
            continue
        stripped = _BULLET_RE.sub("", norm, count=1).strip()
        lines.append(_Line(raw=raw, text=stripped or norm, bullet=stripped != norm))
    return lines


def _sectionize(lines: list[_Line]) -> list[_Line]:
    current = "header"
    out: list[_Line] = []
    for ln in lines:
        head = _heading(ln.text)
        if head:
            current, rest = head
            if rest:
                out.append(_Line(raw=ln.raw, text=rest, bullet=False, section=current))
            continue
        ln.section = current
        out.append(ln)
    return out


def _in(lines: list[_Line], section: str) -> list[_Line]:
    return [ln for ln in lines if ln.section == section]


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------
_YEAR_RE = re.compile(r"(?<!\d)(19[6-9]\d|20[0-4]\d)(?!\d)")
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_DATE_RE = re.compile(
    rf"\b{_MONTH}\s*'?\d{{2,4}}\b|\b\d{{1,2}}/\d{{2,4}}\b|(?<!\d)(?:19|20)\d{{2}}(?!\d)"
    r"|\b(?:present|current|now|ongoing|till\s+date|to\s+date)\b",
    re.IGNORECASE,
)
_DATE_ONLY_RE = re.compile(rf"(?:\s|\b{_MONTH}\b|\bto\b|\btill\b|\bfrom\b)+", re.IGNORECASE)
_SEP_RE = re.compile(r"\s*[|,·•]\s*|\s+[-–—]\s+|\s*[–—]\s*")
_SEGMENT_RE = re.compile(r"\s*\|\s*|\s+[-–—]\s+|\s*[–—]\s*")
_NOT_COMPANY = {
    "remote", "hybrid", "onsite", "on-site", "in-office", "india", "wfh", "work from home",
    "full-time", "part-time", "full time", "part time", "contract", "freelance",
}
_ACTION_VERBS = {
    "built", "developed", "created", "designed", "implemented", "used", "worked", "led",
    "wrote", "deployed", "trained", "achieved", "improved", "reduced", "integrated",
    "automated", "made", "managed", "collaborated", "optimized", "optimised", "increased",
    "researched", "analyzed", "analysed", "conducted", "migrated", "maintained", "contributed",
    "responsible", "ranked", "helped", "won", "published", "launched", "architected",
}


def _is_description(text: str) -> bool:
    words = text.split()
    return (
        text.rstrip().endswith(".")
        or len(words) > 12
        or (bool(words) and words[0].lower().strip(",:") in _ACTION_VERBS)
    )


def _clean_parts(text: str) -> list[str]:
    """Split a header-like line into meaningful parts, dropping dates and locations."""
    text = re.sub(r"\([^)]*\)", " ", text)
    text = _DATE_RE.sub(" ", text)
    parts = []
    for p in _SEP_RE.split(text):
        p = p.strip(" .:;'\"-–—")
        if not re.search(r"[A-Za-z]{2,}", p):
            continue
        if _DATE_ONLY_RE.fullmatch(p) or p.lower() in _NOT_COMPANY or _is_city(p):
            continue
        parts.append(p)
    return parts


# --------------------------------------------------------------------------
# Field extractors
# --------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_NAME_SKIP = {"resume", "curriculumvitae", "cv", "biodata"}
_ROLE_RE = re.compile(
    r"\b(?:engineer|developer|intern|internship|analyst|scientist|manager|lead|founder|"
    r"co-?founder|consultant|designer|researcher|associate|architect|head|director|assistant|"
    r"trainee|fellow|sde|swe|programmer|specialist|administrator|officer|executive|member|"
    r"volunteer|tutor|freelancer?|owner|president|cto|ceo|coo|vp|apprentice)\b",
    re.IGNORECASE,
)


def _extract_name(header: list[_Line]) -> ValueFact | None:
    for ln in header[:5]:
        text = ln.text
        if _squash(text) in _NAME_SKIP:
            continue
        if re.search(r"[\d@/:|]|www\.|http", text) or _ROLE_RE.search(text) or match_city(text):
            continue
        words = text.replace(",", " ").split()
        if text.endswith("."):
            continue
        if 2 <= len(words) <= 4 and all(re.fullmatch(r"[A-Z][A-Za-z.'\-]*", w) for w in words):
            value = text.title() if text.isupper() else text
            return ValueFact(value=value, source_snippet=ln.raw)
    return None


def _extract_email(lines: list[_Line]) -> ValueFact | None:
    for ln in lines:
        m = _EMAIL_RE.search(ln.text)
        if m:
            return ValueFact(value=m.group(0).rstrip("."), source_snippet=ln.raw)
    return None


def _extract_city(lines: list[_Line]) -> ValueFact | None:
    header = _in(lines, "header")
    labelled = [
        ln for ln in lines
        if ln.section != "header"
        and re.search(r"\b(?:location|address|based in|city|residence)\b", ln.text, re.IGNORECASE)
    ]
    for ln in header + labelled:
        city = match_city(ln.text)
        if city:
            return ValueFact(value=city, source_snippet=ln.raw)
    return None


# ---- Education ----
_INSTITUTION_RE = re.compile(
    r"\b(?:universit(?:y|ies)|institute|institution|college|school|academy|vidyalaya|"
    r"vidyapeeth|vidyapith|polytechnic|IIT|NIT|IIIT|BITS|IIM|IISc)\b",
    re.IGNORECASE,
)
_DEGREE_RE = re.compile(
    r"(?<![A-Za-z])(?:"
    r"(?:Integrated\s+)?[BM]\.?\s?Tech"
    r"|[BM]\.\s?E\.?"
    r"|[BM]\.?\s?Sc"
    r"|[BM]\.?\s?Com"
    r"|[BM]\.?\s?Des"
    r"|[BM]\.?\s?Arch"
    r"|[BM]\.?\s?Pharm"
    r"|BCA|MCA|MBA|BBA|PGDM|LLB|LLM|MBBS"
    r"|Ph\.?\s?D"
    r"|[BM]\.S\.?|[BM]S(?=\s+(?:in|of)\b)"
    r"|(?i:bachelor|master)(?:'?s)?(?:\s+of\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)?"
    r"|(?:PG\s+)?(?i:diploma)"
    r"|(?i:dual\s+degree)"
    r"|HSC|SSC"
    r"|(?i:higher|senior)\s+(?i:secondary)"
    r"|(?i:class)\s+(?:XII|X|12|10)(?:th)?"
    r"|(?:12|10)th"
    r")\.?(?![A-Za-z])"
)


def _degree_and_field(segment: str) -> tuple[str, str | None] | None:
    m = _DEGREE_RE.search(segment)
    if not m:
        return None
    degree = re.sub(r"\s+", " ", m.group(0)).strip()
    rest = segment[m.end():]
    paren = re.match(r"\s*\(([^)]+)\)", rest)
    if paren:
        candidate = paren.group(1)
    else:
        candidate = re.sub(r"^[\s,:\-–—]*(?:(?:in|of)\s+)?", "", rest, flags=re.IGNORECASE)
    candidate = candidate.split(",")[0]
    candidate = re.split(r"\s+(?:from|at)\s+", candidate)[0]
    candidate = re.split(r"\b(?:CGPA|GPA|CPI|SGPA|Percentage|Grade)\b|\d+(?:\.\d+)?\s*%", candidate, flags=re.IGNORECASE)[0]
    candidate = _YEAR_RE.sub("", re.sub(r"\([^)]*\)", "", candidate)).strip(" -–—,:;.()")
    field_name = candidate if candidate and not _INSTITUTION_RE.search(candidate) and len(candidate.split()) <= 6 else None
    return degree, field_name


def _find_institution(text: str) -> str | None:
    for seg in _SEGMENT_RE.split(text):
        parts = [p.strip() for p in seg.split(",") if p.strip()]
        for i, part in enumerate(parts):
            candidate = part
            if _DEGREE_RE.search(part):
                m = re.search(r"\b(?:from|at)\s+(.+)$", part)
                if not m:
                    continue
                candidate = m.group(1).strip()
            if not _INSTITUTION_RE.search(candidate):
                continue
            candidate = re.sub(r"\([^)]*\d[^)]*\)", "", candidate)
            candidate = _YEAR_RE.sub("", candidate).strip(" -–—,:;")
            if i + 1 < len(parts) and _is_city(parts[i + 1]):
                candidate += ", " + parts[i + 1]
            return candidate
    return None


def _find_degree(text: str) -> tuple[str | None, str | None]:
    for seg in _SEGMENT_RE.split(text):
        found = _degree_and_field(seg)
        if found:
            return found
    return None, None


@dataclass
class _EduDraft:
    institution: str | None = None
    degree: str | None = None
    field: str | None = None
    year: int | None = None
    lines: list[str] = dc_field(default_factory=list)


def _extract_education(lines: list[_Line]) -> list[EducationFact]:
    drafts: list[_EduDraft] = []
    for ln in lines:
        inst = _find_institution(ln.text)
        degree, field_name = _find_degree(ln.text)
        years = [int(y) for y in _YEAR_RE.findall(ln.text)]
        if not (inst or degree or years):
            continue
        cur = drafts[-1] if drafts else None
        if cur is None or (inst and cur.institution) or (degree and cur.degree and not inst):
            cur = _EduDraft()
            drafts.append(cur)
        if inst:
            cur.institution = inst
        if degree:
            cur.degree = degree
            cur.field = field_name or cur.field
        if years:
            cur.year = max(years + ([cur.year] if cur.year else []))
        cur.lines.append(ln.raw)
    return [
        EducationFact(
            institution=d.institution, degree=d.degree, field=d.field, year=d.year,
            source_snippet="\n".join(d.lines),
        )
        for d in drafts
        if d.institution or d.degree
    ]


# ---- Experience ----
def _parse_job(text: str) -> tuple[str | None, str | None]:
    """Return (company, role) from a job header line."""
    m = re.search(r"\s+(?:at|@)\s+", text)
    if m:
        roles, companies = _clean_parts(text[: m.start()]), _clean_parts(text[m.end():])
        return (companies[0] if companies else None), (roles[0] if roles else None)
    parts = _clean_parts(text)
    role = next((p for p in parts if _ROLE_RE.search(p)), None)
    company = next((p for p in parts if not _ROLE_RE.search(p)), None)
    return company, role


def _extract_companies(lines: list[_Line]) -> list[CompanyFact]:
    out: list[CompanyFact] = []
    seen: set[tuple[str, str]] = set()
    pending: _Line | None = None  # a bare "Company" line waiting for its role line

    def emit(name: str | None, role: str | None, snippet: str) -> None:
        if not name:
            return
        key = (name.lower(), (role or "").lower())
        if key not in seen:
            seen.add(key)
            out.append(CompanyFact(name=name, role=role, source_snippet=snippet))

    def flush_pending() -> None:
        if pending is not None:
            parts = _clean_parts(pending.text)
            emit(parts[0] if parts else None, None, pending.raw)

    for ln in lines:
        text = ln.text
        if ln.bullet or _is_description(text):
            if ln.bullet:
                flush_pending()
            pending = None
            continue
        if _ROLE_RE.search(text) or re.search(r"\s(?:at|@)\s", text) or "|" in text:
            company, role = _parse_job(text)
            snippet = ln.raw
            if company is None and pending is not None:
                parts = _clean_parts(pending.text)
                company = parts[0] if parts else None
                snippet = pending.raw + "\n" + ln.raw
            pending = None
            emit(company, role, snippet)
            continue
        if len(text.split()) <= 6 and _clean_parts(text):
            flush_pending()
            pending = ln
    flush_pending()
    return out


# ---- Projects ----
_TECH_LINE_RE = re.compile(
    r"^(?:tech(?:nolog(?:y|ies))?(?:\s+stack)?(?:\s+used)?|stack|tools(?:\s+used)?|built\s+(?:with|using))\s*[:\-–]\s*",
    re.IGNORECASE,
)
_PROJECT_NAME_SPLIT = re.compile(r"\s*\|\s*|\s+[-–—:]\s+|\s*[–—(:]\s*")


def _project_name(text: str) -> str | None:
    text = _LINK_RE.sub("", text).strip()
    name = _PROJECT_NAME_SPLIT.split(text, maxsplit=1)[0].strip(" -–—:|")
    if not name or len(name.split()) > 8 or not re.search(r"[A-Za-z]", name):
        return None
    return name


def _extract_projects(lines: list[_Line]) -> list[ProjectFact]:
    drafts: list[dict] = []
    cur: dict | None = None
    for ln in lines:
        is_tech_line = bool(_TECH_LINE_RE.match(ln.text))
        name = None if is_tech_line else _project_name(ln.text)
        starts_project = name is not None and (
            (not ln.bullet and not _is_description(ln.text)) or cur is None
        )
        if starts_project:
            cur = {"name": name, "tech": [], "lines": [ln.raw]}
            drafts.append(cur)
            for tech in match_skills(ln.text):
                if tech not in cur["tech"]:
                    cur["tech"].append(tech)
            continue
        if cur is None:
            continue
        techs = [t for t in match_skills(ln.text) if t not in cur["tech"]]
        if techs:
            cur["tech"].extend(techs)
            cur["lines"].append(ln.raw)
    return [
        ProjectFact(name=d["name"], tech=d["tech"], source_snippet="\n".join(d["lines"]))
        for d in drafts
    ]


# ---- Skills ----
def _extract_skills(lines: list[_Line]) -> list[SkillFact]:
    # Skills section first so its lines win as provenance, then the rest of the CV.
    ordered = _in(lines, "skills") + [ln for ln in lines if ln.section != "skills"]
    seen: set[str] = set()
    out: list[SkillFact] = []
    for ln in ordered:
        for term in _unique(_find(_skill_terms(), ln.text)):
            if term.canonical in seen:
                continue
            seen.add(term.canonical)
            out.append(SkillFact(name=term.canonical, category=term.category, source_snippet=ln.raw))
    return out


# ---- Interests ----
def _split_items(text: str) -> list[str]:
    items = []
    for item in re.split(r"[,;|•·]", text):
        item = item.strip(" .-–—:")
        if item and len(item.split()) <= 6:
            items.append(item)
    return items


def _extract_interests(lines: list[_Line]) -> list[InterestFact]:
    seen: set[str] = set()
    out: list[InterestFact] = []
    for ln in lines:
        for item in _split_items(ln.text):
            if item.lower() not in seen:
                seen.add(item.lower())
                out.append(InterestFact(name=item, source_snippet=ln.raw))
    return out


# --------------------------------------------------------------------------
# Public entry points
# --------------------------------------------------------------------------
def parse_profile(text: str) -> ProfileFacts:
    lines = _sectionize(_prepare(text))
    return ProfileFacts(
        name=_extract_name(_in(lines, "header")),
        email=_extract_email(lines),
        city=_extract_city(lines),
        education=_extract_education(_in(lines, "education")),
        companies=_extract_companies(_in(lines, "experience")),
        skills=_extract_skills(lines),
        interests=_extract_interests(_in(lines, "interests")),
        projects=_extract_projects(_in(lines, "projects")),
    )


def facts_from_manual(
    *,
    name: str = "",
    email: str = "",
    city: str = "",
    education: str = "",
    companies: str = "",
    skills: str = "",
    interests: str = "",
    projects: str = "",
) -> ProfileFacts:
    """Build ProfileFacts from form text. The snippet is exactly what the user typed.

    Line formats (fields separated by '|', trailing fields optional):
      education:  Institution | Degree | Field | Year
      companies:  Company | Role
      projects:   Name | tech1, tech2
      skills / interests: comma- or newline-separated
    """

    def lines(text: str) -> list[str]:
        return [ln.strip() for ln in text.splitlines() if ln.strip()]

    def items(text: str) -> list[str]:
        return [i.strip() for i in re.split(r"[,;\n]", text) if i.strip()]

    def cols(line: str, n: int) -> list[str | None]:
        parts = [p.strip() for p in line.split("|")] + [""] * n
        return [p or None for p in parts[:n]]

    def manual(text: str) -> ValueFact:
        return ValueFact(value=text, source_snippet=text, source="manual")

    email = email.strip()
    if email and not _EMAIL_RE.fullmatch(email):
        raise ValueError(f"Invalid email address: {email!r}")

    facts = ProfileFacts(
        name=manual(name.strip()) if name.strip() else None,
        email=manual(email) if email else None,
    )
    if city.strip():
        facts.city = ValueFact(value=match_city(city) or city.strip(), source_snippet=city.strip(), source="manual")

    for line in lines(education):
        inst, degree, field_name, year = cols(line, 4)
        year_match = _YEAR_RE.search(year or "")
        facts.education.append(EducationFact(
            institution=inst, degree=degree, field=field_name,
            year=int(year_match.group(0)) if year_match else None,
            source_snippet=line, source="manual",
        ))

    for line in lines(companies):
        company, role = cols(line, 2)
        if company:
            facts.companies.append(CompanyFact(name=company, role=role, source_snippet=line, source="manual"))

    seen_skills: set[str] = set()
    for item in items(skills):
        # Known skills are normalised to canonical names; anything else is kept as typed.
        terms = _unique(_find(_skill_terms(), item))
        found = [(t.canonical, t.category) for t in terms] or [(item, None)]
        for skill_name, category in found:
            if skill_name.lower() not in seen_skills:
                seen_skills.add(skill_name.lower())
                facts.skills.append(SkillFact(name=skill_name, category=category, source_snippet=item, source="manual"))

    seen_interests: set[str] = set()
    for item in items(interests):
        if item.lower() not in seen_interests:
            seen_interests.add(item.lower())
            facts.interests.append(InterestFact(name=item, source_snippet=item, source="manual"))

    for line in lines(projects):
        project_name, tech_text = cols(line, 2)
        if not project_name:
            continue
        tech: list[str] = []
        for item in items(tech_text or ""):
            for t in match_skills(item) or [item]:
                if t not in tech:
                    tech.append(t)
        facts.projects.append(ProjectFact(name=project_name, tech=tech, source_snippet=line, source="manual"))

    return facts
