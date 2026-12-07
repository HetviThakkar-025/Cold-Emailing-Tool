"""Rule-based CV extraction: PDF -> text -> ProfileFacts.

No ML and no network calls. Every fact records the exact CV line it came
from in `source_snippet` so later steps can refuse to use unsupported facts.
"""

from __future__ import annotations

import io
import json
import re
import unicodedata
from dataclasses import dataclass, field as dc_field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pypdf import PdfReader

from ..schemas import (
    ActivityFact,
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
# PDF -> text + hyperlinks
# --------------------------------------------------------------------------
@dataclass
class _Fragment:
    page: int
    x: float
    y: float
    text: str


@dataclass
class PdfLink:
    url: str
    label: str | None  # visible text under the link, if any
    page: int  # 0-based
    in_header: bool  # first page, above the first section heading


@dataclass
class _PdfContent:
    text: str
    links: list[PdfLink]


def _read_pdf(data: bytes) -> _PdfContent:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            reader.decrypt("")
        pages: list[str] = []
        fragments: list[_Fragment] = []
        for index, page in enumerate(reader.pages):
            def visit(text, cm, tm, _font, _size, _page=index):
                if text and text.strip():
                    x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                    y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                    fragments.append(_Fragment(_page, x, y, text))

            pages.append(page.extract_text(visitor_text=visit) or "")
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
    # Phone numbers are never kept, not even in the stored raw text.
    text = "\n".join(_tidy(scrub_phones(line)) for line in "\n".join(pages).splitlines())
    return _PdfContent(text=text, links=_read_links(reader, fragments))


def _header_floor(reader: PdfReader, fragments: list[_Fragment]) -> float:
    """y of the first section heading on page 1; links above it are in the header area."""
    for frag in sorted((f for f in fragments if f.page == 0), key=lambda f: -f.y):
        if _heading(_normalise(_clean(frag.text))):
            return frag.y
    return float(reader.pages[0].mediabox.top) * 0.75


def _label_under(fragments: list[_Fragment], page: int, rect: tuple[float, float, float, float]) -> str | None:
    x0, y0, x1, y1 = rect
    parts = [
        f for f in fragments
        if f.page == page and y0 - 2 <= f.y <= y1 + 2 and x0 - 2 <= f.x < x1 - 1
    ]
    text = " ".join(f.text for f in sorted(parts, key=lambda f: f.x))
    text = re.sub(r"\s+", " ", "".join(" " if _is_glyph(ch) else ch for ch in text)).strip(" |•·:")
    if not text or "|" in text or len(text) > 60 or not re.search(r"[A-Za-z0-9]", text):
        return None
    return text


def _read_links(reader: PdfReader, fragments: list[_Fragment]) -> list[PdfLink]:
    floor = _header_floor(reader, fragments)
    links: list[PdfLink] = []
    for index, page in enumerate(reader.pages):
        try:
            annots = page.get("/Annots")
            annots = annots.get_object() if annots is not None else []
        except Exception:
            continue
        for ref in annots:
            try:
                annot = ref.get_object()
                if annot.get("/Subtype") != "/Link":
                    continue
                action = annot.get("/A")
                action = action.get_object() if action is not None else None
                uri = action.get("/URI") if action is not None else None
                if uri is None:
                    continue
                url = str(uri.get_object() if hasattr(uri, "get_object") else uri).strip()
                coords = [float(v) for v in annot.get("/Rect", [0, 0, 0, 0])]
            except Exception:
                continue
            x0, x1 = sorted(coords[0::2])
            y0, y1 = sorted(coords[1::2])
            links.append(PdfLink(
                url=url,
                label=_label_under(fragments, index, (x0, y0, x1, y1)),
                page=index,
                in_header=index == 0 and y0 > floor,
            ))
    return links


def extract_text(data: bytes) -> str:
    return _read_pdf(data).text


def extract_links(data: bytes) -> list[PdfLink]:
    return _read_pdf(data).links


def extract_profile(data: bytes) -> tuple[str, ProfileFacts]:
    content = _read_pdf(data)
    facts = parse_profile(content.text)
    apply_links(facts, content.links)
    return content.text, facts


# --------------------------------------------------------------------------
# Link classification
# --------------------------------------------------------------------------
_GITHUB_RESERVED = {
    "about", "explore", "features", "marketplace", "orgs", "pricing", "settings", "login", "join",
    "topics", "trending", "sponsors", "collections", "events", "enterprise", "security", "site", "contact",
}
_GITHUB_USER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")


def _with_scheme(url: str) -> str:
    url = url.strip()
    return url if re.match(r"^[a-z][a-z0-9+.\-]*://", url, re.IGNORECASE) else "https://" + url.lstrip("/")


def classify_url(url: str) -> tuple[str, str] | None:
    """Return (kind, normalised_url); kind is github | linkedin | web | other, or None to ignore."""
    if re.match(r"^\s*(?:mailto|tel|sms|javascript):", url, re.IGNORECASE):
        return None
    full = _with_scheme(url)
    parsed = urlparse(full)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    host = parsed.netloc.lower().rsplit("@", 1)[-1].split(":")[0]
    host = host.removeprefix("www.")
    segments = [s for s in parsed.path.split("/") if s]
    if host == "github.com":
        if len(segments) == 1 and segments[0].lower() not in _GITHUB_RESERVED and _GITHUB_USER_RE.fullmatch(segments[0]):
            return "github", f"https://github.com/{segments[0]}"
        return "other", full  # a repo, gist, org page...: not a profile
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        if len(segments) >= 2 and segments[0].lower() == "in":
            return "linkedin", f"https://www.linkedin.com/in/{segments[1]}"
        return "other", full
    return "web", full.rstrip("/") if parsed.path in ("", "/") else full


def apply_links(facts: ProfileFacts, links: list[PdfLink]) -> None:
    """Fill github_url / linkedin_url / portfolio_url from the first matching link."""
    for link in links:
        classified = classify_url(link.url)
        if classified is None:
            continue
        kind, url = classified
        fact = ValueFact(value=url, source_snippet=link.label or link.url, source="cv_link")
        if kind == "github" and facts.github_url is None:
            facts.github_url = fact
        elif kind == "linkedin" and facts.linkedin_url is None:
            facts.linkedin_url = fact
        elif kind == "web" and link.in_header and facts.portfolio_url is None:
            facts.portfolio_url = fact


# --------------------------------------------------------------------------
# Phone numbers (never extracted or stored)
# --------------------------------------------------------------------------
_PHONE_LABEL = (
    r"(?:\b(?:mobile|mob|phone|ph|tel|telephone|cell|contact|whatsapp)\b\.?"
    r"(?:\s*(?:no|number)\b\.?)?[^\w+(\n]{0,6})"
)
_PHONE_RE = re.compile(
    rf"{_PHONE_LABEL}?(?<![\w/.])(?:\(?\+\d{{1,3}}\)?[\s\-.]*)?(?:\(?\d\)?[\s\-.]?){{9,13}}\d(?![\w/])",
    re.IGNORECASE,
)
_ORPHAN_PHONE_LABEL = re.compile(
    r"(?:^|(?<=[|•·]))\s*(?:mobile|mob|phone|ph|tel|telephone|cell|whatsapp)"
    r"(?:\s*(?:no|number))?\s*[.:]?\s*(?=[|•·]|$)",
    re.IGNORECASE,
)


def _drop_phone(m: re.Match[str]) -> str:
    groups = re.findall(r"\d+", m.group(0))
    if all(len(g) == 4 and g[:2] in ("19", "20") for g in groups):
        return m.group(0)  # a run of years, not a phone number
    return " "


def _tidy(line: str) -> str:
    """Drop separators left dangling where a phone number was removed."""
    line = re.sub(r"(?:\s*\|\s*){2,}", " | ", line)
    return re.sub(r"^\s*\|\s*|\s*\|\s*$", "", line).rstrip()


def scrub_phones(text: str) -> str:
    text = _PHONE_RE.sub(_drop_phone, text)
    return _ORPHAN_PHONE_LABEL.sub(" ", text)


# --------------------------------------------------------------------------
# Term matching (skills taxonomy, cities)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class _Term:
    pattern: re.Pattern[str]
    canonical: str
    category: str | None
    length: int
    generic: bool = False  # concept/phrase (e.g. "Machine Learning"), not a specific tool


def _compile_terms(entries: list[dict]) -> list[_Term]:
    terms: list[_Term] = []
    for entry in entries:
        canonical = entry["name"]
        category = entry.get("category")
        generic = bool(entry.get("generic", False))
        case_sensitive = set(entry.get("case_sensitive", []))
        insensitive = ({canonical, *entry.get("aliases", [])}) - case_sensitive
        variants = [(a, re.IGNORECASE) for a in insensitive] + [(a, 0) for a in case_sensitive]
        for alias, flags in variants:
            body = r"\s+".join(re.escape(part) for part in alias.split())
            # Short case-sensitive tokens (Go, R, AI, ML) must not touch a hyphenated word.
            strict = flags == 0 and len(alias) <= 3
            before = r"(?<![\w+#.\-])" if strict else r"(?<![\w+#.])"
            after = r"(?![\w+#&]|-\w)" if strict else r"(?![\w+#&])"
            terms.append(_Term(re.compile(before + body + after, flags), canonical, category, len(alias), generic))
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


def match_cities(text: str) -> list[str]:
    """Every canonical city mentioned in `text`, in order, without duplicates."""
    return [t.canonical for t in _unique(_find(_city_terms(), text))]


def contains_phone(text: str) -> bool:
    """True if `text` holds something scrub_phones would remove (a run of years does not count)."""
    return any(_drop_phone(m) != m.group(0) for m in _PHONE_RE.finditer(text))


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
    raw: str  # CV line minus icon glyphs / link labels (wrapped lines joined) -> source_snippet
    text: str  # bullet removed, whitespace normalised -> used for parsing
    bullet: bool
    section: str = "header"
    label: bool = False  # "Label: value" line, e.g. "Tech: Python, FastAPI"
    from_heading: bool = False  # content that followed an inline heading ("Skills: ...")


_LABEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 &/+.#()\-]{0,40}:\s*\S")

# Icon fonts (FontAwesome etc.) extract as symbols such as "♂¶"; link buttons as "Source Code".
_GLYPH_EXTRA = set("¶§†‡¤")
_MARK = "\x00"
_LABEL_UNAMBIGUOUS = re.compile(
    r"\b(?:Source\s+Code|SOURCE\s+CODE|Live\s+Link|LIVE\s+LINK|Live\s+Demo|LIVE\s+DEMO)\b"
)
_AMBIGUOUS = r"(?:GitHub|LinkedIn|Demo|Portfolio|Website)(?![\w./])"
_SEPS = r"[|•·\x00]"
# GitHub/LinkedIn/Demo are only labels when they sit between separators or icons.
_LABEL_AMBIGUOUS = (
    re.compile(rf"(?<={_SEPS})\s*{_AMBIGUOUS}\s*(?={_SEPS}|$)", re.IGNORECASE),
    re.compile(rf"(?:^|(?<=\s))\s*{_AMBIGUOUS}\s*(?={_SEPS})", re.IGNORECASE),
)


def _is_glyph(ch: str) -> bool:
    return ch in _GLYPH_EXTRA or unicodedata.category(ch) in ("So", "Co", "Cn", "Cs")


def _clean(text: str) -> str:
    """Remove phone numbers, icon glyph noise and link labels (GitHub, LinkedIn, Live Link, Source Code)."""
    text = scrub_phones(text)
    text = "".join(_MARK if _is_glyph(ch) else ch for ch in text)
    text = _LABEL_UNAMBIGUOUS.sub(_MARK, text)
    previous = None
    while previous != text:
        previous = text
        for pattern in _LABEL_AMBIGUOUS:
            text = pattern.sub(_MARK, text)
    text = scrub_phones(text.replace(_MARK, " "))  # again: labels may have been split by glyphs
    text = re.sub(r"(?:\s*\|\s*){2,}", " | ", text)
    return re.sub(r"\s{2,}", " ", text).strip(" |")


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
        # Detect the bullet before glyph cleaning: many bullets (●, ➢, ✓) are symbols too.
        m = _BULLET_RE.match(norm)
        body = norm[m.end():] if m else norm
        clean_text = _normalise(_clean(body))
        if not clean_text or re.fullmatch(r"[\W_]+", clean_text):
            continue
        raw_m = _BULLET_RE.match(raw)
        prefix = raw[: raw_m.end()] if raw_m else ""
        snippet = prefix + _clean(raw[len(prefix):])
        lines.append(_Line(
            raw=snippet, text=clean_text, bullet=m is not None, label=bool(_LABEL_RE.match(clean_text)),
        ))
    return lines


def _sectionize(lines: list[_Line]) -> list[_Line]:
    current = "header"
    out: list[_Line] = []
    for ln in lines:
        head = _heading(ln.text)
        if head:
            current, rest = head
            if rest:
                out.append(_Line(raw=ln.raw, text=rest, bullet=False, section=current, from_heading=True))
            continue
        ln.section = current
        out.append(ln)
    return out


_CONNECTIVES = {
    "and", "or", "with", "of", "to", "for", "in", "on", "using", "via", "the", "a", "an", "by",
    "from", "into", "across", "including", "as", "at", "&", "that", "which", "while",
}


def _looks_like_entry_header(text: str) -> bool:
    """A new job/project/degree line rather than the wrapped tail of a bullet."""
    if re.search(r"\||\s[-–—]\s", text) or _YEAR_RE.search(text):
        return True
    words = text.split()
    if text.endswith("."):
        return False
    if len(words) <= 6 and _ROLE_RE.search(text):
        return True
    return len(words) <= 5 and all(not w[0].isalpha() or w[0].isupper() for w in words)


def _is_continuation(prev: _Line, ln: _Line) -> bool:
    if ln.bullet or ln.label or ln.from_heading or prev.section != ln.section:
        return False
    tail = prev.text.rstrip()
    last_word = tail.split()[-1].lower() if tail else ""
    dangling = tail.endswith((",", "-", "/", "&", "(")) or last_word in _CONNECTIVES
    if prev.bullet:
        return dangling or not ln.text[0].isupper() or not _looks_like_entry_header(ln.text)
    if prev.label:  # e.g. "Frameworks: React, Node," wrapping onto the next line
        return dangling or ln.text[0].islower()
    return False


def _join_wrapped(lines: list[_Line]) -> list[_Line]:
    """Merge PDF line-wraps into the bullet (or Label: line) they belong to."""
    out: list[_Line] = []
    for ln in lines:
        if out and _is_continuation(out[-1], ln):
            prev = out[-1]
            prev.text = f"{prev.text} {ln.text}"
            prev.raw = f"{prev.raw} {ln.raw}"
            continue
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
_PRESENT_RE = re.compile(r"\b(?:present|current|ongoing|pursuing|till\s+date|to\s+date)\b", re.IGNORECASE)
_LONE_MONTH_RE = re.compile(rf"\b{_MONTH}(?![A-Za-z])", re.IGNORECASE)


def _strip_dates(text: str) -> str:
    """Remove "Sept 2023 – Present", "2019 - 2023", "(Aug 2021)" and leftover joiners."""
    text = re.sub(r"\([^)]*\)", " ", text)
    text = _DATE_RE.sub(" ", text)
    text = _PRESENT_RE.sub(" ", text)
    text = _LONE_MONTH_RE.sub(" ", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" -\u2013\u2014,:;.()")
    return re.sub(r"\s+(?:to|till|until|from)$", "", text, flags=re.IGNORECASE).strip(" -\u2013\u2014,:;.()")


def _year_span(text: str) -> tuple[int | None, int | None]:
    """(start_year, end_year). end_year is None for "… – Present"; a lone year is the end year."""
    years = sorted({int(y) for y in _YEAR_RE.findall(text)})
    if not years:
        return None, None
    if _PRESENT_RE.search(text):
        return years[0], None
    if len(years) == 1:
        return None, years[0]
    return years[0], years[-1]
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
            email = m.group(0).rstrip(".")
            return ValueFact(value=email, source_snippet=email)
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
    candidate = _strip_dates(candidate)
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
            candidate = _strip_dates(candidate)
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
    lines: list[str] = dc_field(default_factory=list)
    date_text: list[str] = dc_field(default_factory=list)


def _extract_education(lines: list[_Line]) -> list[EducationFact]:
    drafts: list[_EduDraft] = []
    for ln in lines:
        inst = _find_institution(ln.text)
        degree, field_name = _find_degree(ln.text)
        has_dates = bool(_YEAR_RE.search(ln.text) or _PRESENT_RE.search(ln.text))
        if not (inst or degree or has_dates):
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
        if has_dates:
            cur.date_text.append(ln.text)
        cur.lines.append(ln.raw)
    facts = []
    for d in drafts:
        if not (d.institution or d.degree):
            continue
        start, end = _year_span(" ".join(d.date_text))
        facts.append(EducationFact(
            institution=d.institution, degree=d.degree, field=d.field,
            year=end or start, start_year=start, end_year=end,
            source_snippet="\n".join(d.lines),
        ))
    return facts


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
    seen: dict[tuple[str, str], CompanyFact] = {}
    pending: _Line | None = None  # a bare "Company" line waiting for its role line
    current: CompanyFact | None = None  # the job that following bullets describe

    def emit(name: str | None, role: str | None, snippet: str) -> None:
        nonlocal current
        if not name:
            return
        key = (name.lower(), (role or "").lower())
        if key not in seen:
            seen[key] = CompanyFact(name=name, role=role, source_snippet=snippet)
            out.append(seen[key])
        current = seen[key]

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
            if current is not None and text and text not in current.details:
                current.details.append(text)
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
_TRAILING_LINK_LABEL = re.compile(
    r"(?:\s*[|•·:\-–—]\s*|\s+)(?:Source\s*Code|Live\s*Link|Live\s*Demo|GitHub|Demo)\s*$",
    re.IGNORECASE,
)


def _project_name(text: str) -> str | None:
    text = _LINK_RE.sub("", text).strip()
    name = _PROJECT_NAME_SPLIT.split(text, maxsplit=1)[0]
    previous = None
    while previous != name:  # "DocQA Source Code Live Link" -> "DocQA"
        previous = name
        name = _TRAILING_LINK_LABEL.sub("", name).strip(" -–—:|")
    if not name or len(name.split()) > 8 or not re.search(r"[A-Za-z]", name):
        return None
    if re.fullmatch(r"(?:Source\s*Code|Live\s*Link|Live\s*Demo|GitHub|Demo)", name, re.IGNORECASE):
        return None
    return name


def _specific_skills(text: str) -> list[_Term]:
    """Specific tools named in free text. Generic phrases ("machine learning", "AI agents") are ignored."""
    return [t for t in _unique(_find(_skill_terms(), text)) if not t.generic]


def _list_items(text: str) -> list[str]:
    """Split "a, b (c, d); e" on separators outside parentheses."""
    items, buf, depth = [], [], 0
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if depth == 0 and ch in ",;|•·":
            items.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    items.append("".join(buf))
    return [i.strip(" .-–—:") for i in items if i.strip(" .-–—:")]


def _canonical_items(text: str) -> list[tuple[str, str | None]]:
    """Every listed item: (canonical name, category) if known, else (item as typed, None)."""
    out: list[tuple[str, str | None]] = []
    for item in _list_items(text):
        terms = _unique(_find(_skill_terms(), item))
        found = [(t.canonical, t.category) for t in terms] or [(item, None)]
        for name, category in found:
            if name.lower() not in {n.lower() for n, _ in out}:
                out.append((name, category))
    return out


@dataclass
class _ProjectDraft:
    name: str
    header: str
    inferred: list[str] = dc_field(default_factory=list)
    inferred_lines: list[str] = dc_field(default_factory=list)
    tech_line: list[str] | None = None  # set when the project has an explicit "Tech:" line
    tech_lines: list[str] = dc_field(default_factory=list)
    details: list[str] = dc_field(default_factory=list)  # description bullets, as written


def _extract_projects(lines: list[_Line]) -> list[ProjectFact]:
    drafts: list[_ProjectDraft] = []
    cur: _ProjectDraft | None = None
    for ln in lines:
        tech_m = _TECH_LINE_RE.match(ln.text)
        if tech_m:
            if cur is not None:
                cur.tech_line = cur.tech_line or []
                for name, _ in _canonical_items(ln.text[tech_m.end():]):
                    if name not in cur.tech_line:
                        cur.tech_line.append(name)
                cur.tech_lines.append(ln.raw)
            continue
        name = _project_name(ln.text)
        if name is not None and ((not ln.bullet and not _is_description(ln.text)) or cur is None):
            cur = _ProjectDraft(name=name, header=ln.raw)
            drafts.append(cur)
            cur.inferred = [t.canonical for t in _specific_skills(ln.text)]
            continue
        if cur is None:
            continue
        if ln.text and ln.text not in cur.details:
            cur.details.append(ln.text)
        new = [t.canonical for t in _specific_skills(ln.text) if t.canonical not in cur.inferred]
        if new:
            cur.inferred.extend(new)
            cur.inferred_lines.append(ln.raw)

    facts = []
    for d in drafts:
        # An explicit Tech line is authoritative; bullet inference is only a fallback.
        if d.tech_line is not None:
            tech, extra = d.tech_line, d.tech_lines
        else:
            tech, extra = d.inferred, d.inferred_lines
        facts.append(ProjectFact(name=d.name, tech=tech, details=d.details,
                                 source_snippet="\n".join([d.header, *extra])))
    return facts


# ---- Skills ----
_CONTACT_RE = re.compile(r"@|\+?\d[\d\s\-]{8,}\d|linkedin|github\.com", re.IGNORECASE)


def _extract_skills(lines: list[_Line]) -> list[SkillFact]:
    seen: set[str] = set()
    out: list[SkillFact] = []

    def add(name: str, category: str | None, snippet: str) -> None:
        if name.lower() not in seen:
            seen.add(name.lower())
            out.append(SkillFact(name=name, category=category, source_snippet=snippet))

    # 1. Skills section: keep every listed item ("Category: a, b, c" or plain lists).
    for ln in _in(lines, "skills"):
        body = ln.text
        is_label = bool(_LABEL_RE.match(body))
        if is_label:
            body = body.split(":", 1)[1]
        items = _list_items(body)
        if is_label or len(items) >= 2:
            for name, category in _canonical_items(body):
                if category is None and (len(name.split()) > 5 or not re.search(r"[A-Za-z]", name)):
                    continue
                add(name, category or "other", ln.raw)
        else:
            for term in _unique(_find(_skill_terms(), body)):
                add(term.canonical, term.category, ln.raw)

    # 2. Experience/project lines: specific tool names only, never the header/contact lines.
    for ln in lines:
        if ln.section not in ("experience", "projects") or _CONTACT_RE.search(ln.text):
            continue
        for term in _specific_skills(ln.text):
            add(term.canonical, term.category, ln.raw)
    return out


# ---- Interests ----
def _extract_interests(lines: list[_Line]) -> list[InterestFact]:
    seen: set[str] = set()
    out: list[InterestFact] = []
    for ln in lines:
        for item in _list_items(ln.text):
            if len(item.split()) <= 6 and item.lower() not in seen:
                seen.add(item.lower())
                out.append(InterestFact(name=item, source_snippet=ln.raw))
    return out


# --------------------------------------------------------------------------
# Public entry points
# --------------------------------------------------------------------------
def parse_profile(text: str) -> ProfileFacts:
    lines = _join_wrapped(_sectionize(_prepare(text)))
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
    github_url: str = "",
    linkedin_url: str = "",
    portfolio_url: str = "",
    hometown: str = "",
    activities: str = "",
) -> ProfileFacts:
    """Build ProfileFacts from form text. The snippet is exactly what the user typed.

    Line formats (fields separated by '|', trailing fields optional):
      education:  Institution | Degree | Field | Years ("2024", "2020 - 2024", "2023 - Present")
      companies:  Company | Role | what you did (several items split by ';')
      projects:   Name | tech1, tech2 | what it does / what you did (split by ';')
      skills / interests / activities: comma- or newline-separated
      hometown: a city name (normalised like city)
      github_url: github.com/<user>; linkedin_url: linkedin.com/in/<id>; portfolio_url: any http(s) URL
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
    for field_name, typed, wanted in (
        ("github_url", github_url, "github"),
        ("linkedin_url", linkedin_url, "linkedin"),
        ("portfolio_url", portfolio_url, "web"),
    ):
        typed = typed.strip()
        if not typed:
            continue
        classified = classify_url(typed)
        if classified is None or classified[0] != wanted:
            expected = {
                "github": "a GitHub profile URL like https://github.com/<user>",
                "linkedin": "a LinkedIn profile URL like https://www.linkedin.com/in/<id>",
                "web": "a website URL (not GitHub or LinkedIn)",
            }[wanted]
            raise ValueError(f"{field_name} must be {expected}: {typed!r}")
        setattr(facts, field_name, ValueFact(value=classified[1], source_snippet=typed, source="manual"))

    if city.strip():
        facts.city = ValueFact(value=match_city(city) or city.strip(), source_snippet=city.strip(), source="manual")
    if hometown.strip():
        facts.hometown = ValueFact(
            value=match_city(hometown) or hometown.strip(), source_snippet=hometown.strip(), source="manual"
        )

    for line in lines(education):
        inst, degree, field_name, year = cols(line, 4)
        start, end = _year_span(year or "")
        facts.education.append(EducationFact(
            institution=inst, degree=degree, field=field_name,
            year=end or start, start_year=start, end_year=end,
            source_snippet=line, source="manual",
        ))

    def details(text: str | None) -> list[str]:
        return [d.strip() for d in (text or "").split(";") if d.strip()]

    for line in lines(companies):
        company, role, did = cols(line, 3)
        if company:
            facts.companies.append(CompanyFact(name=company, role=role, details=details(did),
                                               source_snippet=line, source="manual"))

    seen_skills: set[str] = set()
    for item in items(skills):
        # Known skills are normalised to canonical names; anything else is kept as typed.
        terms = _unique(_find(_skill_terms(), item))
        found = [(t.canonical, t.category) for t in terms] or [(item, "other")]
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
        project_name, tech_text, did = cols(line, 3)
        if not project_name:
            continue
        tech: list[str] = []
        for item in items(tech_text or ""):
            for t in match_skills(item) or [item]:
                if t not in tech:
                    tech.append(t)
        facts.projects.append(ProjectFact(name=project_name, tech=tech, details=details(did),
                                          source_snippet=line, source="manual"))

    seen_activities: set[str] = set()
    for item in items(activities):
        if item.lower() not in seen_activities:
            seen_activities.add(item.lower())
            facts.activities.append(ActivityFact(name=item, source_snippet=item, source="manual"))

    return facts
