"""Deterministic cold-email drafts built only from stored facts, plus a faithfulness verifier.

No language model: every sentence comes from a template slot filled with one profile
fact or one stored founder/startup field. Each factual sentence is recorded in
`claims` with its source. `verify()` re-reads the final text (including any edits the
user made) and flags anything it cannot trace back to the allowed facts.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

from ..models import Founder, Startup
from ..schemas import CompanyFact, EducationFact, ProfileFacts, ProjectFact
from .cv_extract import contains_phone, match_cities, match_skills
from .matching import Reason, display_term, is_school_level, normalise_company, startup_text

WORD_MIN, WORD_MAX = 90, 130
ASK_MINUTES = "15"  # the only number the templates introduce themselves

# ---------------------------------------------------------------------------
# Templates: three phrasings per slot, picked by a stable hash of the founder id.
# Placeholders are filled only with stored facts. No flattery, no product-use claims,
# no time words ("recently", "currently") and no claims about why a startup "stood out".
# ---------------------------------------------------------------------------
SUBJECTS = (
    "Engineering internship at {startup}?",
    "{name}: question about interning at {startup}",
    "Do you take engineering interns at {startup}?",
)
GREETINGS = ("Hi {first},", "Hello {first},", "Dear {first},")
INTROS = {
    "full_student": (
        "I'm {name}, a student at {inst} doing my {study}.",
        "My name is {name}, and I'm studying for my {study} at {inst}.",
        "I'm {name}, doing my {study} at {inst}.",
    ),
    "full_graduate": (
        "I'm {name}, and I finished my {study} at {inst}.",
        "My name is {name}, and I did my {study} at {inst}.",
        "I'm {name}; I completed my {study} at {inst}.",
    ),
    "inst_only": (
        "I'm {name}, a student at {inst}.",
        "My name is {name}, and I study at {inst}.",
        "I'm {name}, studying at {inst}.",
    ),
    "study_only": (
        "I'm {name}, and I'm doing my {study}.",
        "My name is {name}, and I'm studying for my {study}.",
        "I'm {name}, studying for my {study}.",
    ),
    "name_only": (
        "I'm {name}, and I'm looking for an engineering internship.",
        "My name is {name}, and I'm looking for an engineering internship.",
        "I'm {name}, and I'm hoping to find an engineering internship.",
    ),
}
# Hooks state the shared fact itself. {anchor} is "you" when the founder's own field matched,
# otherwise the startup's name.
HOOKS = {
    "same_city": (
        "I'm based in {city}, like {anchor}.",
        "{Anchor} and I are both in {city}.",
        "I live in {city}, where {anchor_is} based.",
    ),
    "hometown": (
        "{city} is my hometown, and {anchor_is} based there.",
        "I grew up in {city}, where {anchor_is} based.",
        "My hometown is {city}, where {anchor_is} based.",
    ),
    "same_college": (
        "We're both from {inst}.",
        "We share {inst} as our college.",
        "I'm from {inst}, like you.",
    ),
    "past_company": (
        "We have {company} in common: I worked there{as_role}.",
        "Like you, I've worked at {company}{as_role}.",
        "We both spent time at {company}; I worked there{as_role}.",
    ),
    "domain_fit": (
        "My CV and {startup}'s work overlap on {terms}.",
        "{startup}'s work on {terms} overlaps with my own background.",
        "Both {startup}'s work and my own background touch on {terms}.",
    ),
    "sector_interest": (
        "I'm interested in {sector}, the space {startup} is in.",
        "{sector} is one of my interests, and it's {startup}'s sector.",
        "My interests include {sector}, where {startup} works.",
    ),
    "role_fit": (
        "As {role} at {startup}, you'd know whether the team takes engineering interns.",
        "I'm writing to you as {role} at {startup}, since I'm looking for an engineering internship.",
        "Since you're {role} at {startup}, I hoped you'd be the right person to ask.",
    ),
    "none": (
        "I'm writing to ask about {startup}.",
        "I came across {startup} on my list of {sector}startups.",
        "{startup} is on my list of {sector}teams to contact.",
    ),
}
# A shorter line for the second-strongest reason, used only when the draft is too short.
SECOND_REASON = {
    "same_city": "I'm also based in {city}.",
    "hometown": "{city} also happens to be my hometown.",
    "same_college": "We also share {inst}.",
    "past_company": "We also both spent time at {company}.",
    "domain_fit": "My background also overlaps with {startup}'s work on {terms}.",
    "sector_interest": "I'm also interested in {sector}.",
    "role_fit": "Since you're {role}, I hoped you'd be the right person to ask.",
}
# One short sentence with at most a 12-word noun phrase from the stored description.
DESCRIPTION = (
    "{startup} {verb} {phrase}.",
    "As I understand it, {startup} {verb} {phrase}.",
    "I read that {startup} {verb} {phrase}.",
)
# Proof from the fact's own description line: "I built Fix My City, where I trained NLP models ..."
PROOF_PROJECT_ACTION = (
    "I built {project}, where I {action}.",
    "On my project {project}, I {action}.",
    "For {project}, I {action}.",
)
PROOF_COMPANY_ACTION = (
    "At {company}{comma_role}, I {action}.",
    "{role_lead} at {company}, I {action}.",
    "During my time at {company}, I {action}.",
)
PROOF_EXTRA = ("I also {action}.", "There, I also {action}.", "I also {action} there.")
# Fallbacks when the fact has no usable description line.
PROOF_PROJECT = (
    "I built {project} with {tech}.",
    "One of my projects is {project}, built with {tech}.",
    "My project {project} uses {tech}.",
)
PROOF_PROJECT_NO_TECH = (
    "I built {project}.",
    "One of my projects is {project}.",
    "My project {project} is the closest to your work.",
)
PROOF_COMPANY = (
    "I've worked at {company}{as_role}.",
    "Previously I worked at {company}{as_role}.",
    "My experience includes working at {company}{as_role}.",
)
PROOF_SKILLS = (
    "I work mostly with {skills}.",
    "Most of my work is in {skills}.",
    "My main tools are {skills}.",
)
SKILLS_LINE = (
    "I'm comfortable with {skills}, and happy to pick up whatever the team needs.",
    "Day to day I work with {skills}, and I'm glad to learn whatever stack you use.",
    "My main tools are {skills}, and I'm happy to learn whatever your stack needs.",
)
MOTIVATION = (
    "I'd like to keep building things like this as an engineering intern.",
    "I'm hoping to do similar work as an engineering intern.",
    "I'd like to apply this in an engineering internship.",
)
ASKS = (
    "Would you be open to a " + ASK_MINUTES + "-minute chat about engineering internships at {startup}?",
    "Do you take engineering interns at {startup}, and if so, could we talk for " + ASK_MINUTES + " minutes?",
    "Could we find " + ASK_MINUTES + " minutes for a short call about interning at {startup}?",
)
CLOSINGS = ("Thanks for reading.", "Thank you for your time.", "I appreciate you reading this.")
# A fact-free offer, used only when a sparse profile leaves the draft under WORD_MIN.
OFFERS = (
    "I'm happy to share my CV or walk through any of this in more detail.",
    "If it helps, I can send my CV or more detail on the work above.",
    "I can share my CV or more detail on anything above if that's useful.",
)
SIGNOFFS = ("Best,", "Thanks,", "Regards,")
FOLLOWUP_OPENERS = (
    "I'm following up on my note about an engineering internship at {startup}.",
    "Bumping my previous email about interning at {startup} in case it got buried.",
    "Following up on my message about an engineering internship at {startup}.",
)
FOLLOWUP_ASKS = (
    "If it isn't a fit, a one-line reply on whether you take interns would still help a lot.",
    "Even a quick yes or no on whether you take interns would be really helpful.",
    "If someone else on the team handles internships, I'd be grateful for a pointer.",
)

# Time words need a dated fact behind them. Present-status words ("currently") are allowed only
# when the profile has an ongoing, dated education entry; the rest are never generated.
PRESENT_TIME_RE = re.compile(r"\b(?:currently|right now|at the moment|at present|these days|nowadays|now)\b", re.IGNORECASE)
TIME_RE = re.compile(
    r"\b(?:recently|lately|so far|soon|upcoming|yesterday|today|tomorrow|ago|just now"
    r"|(?:last|this|next|past) (?:few )?(?:week|weeks|month|months|year|years|semester|summer|winter|quarter)"
    r"|over the (?:past|last) \w+)\b",
    re.IGNORECASE,
)

# Phrases a draft must never contain. The verifier flags them in edited text too.
CLICHES = (
    "huge fan", "big fan", "impressed", "amazing", "incredible", "inspiring", "inspirational", "revolutionary",
    "game-changer", "game changer", "game-changing", "groundbreaking", "cutting-edge", "cutting edge",
    "world-class", "visionary", "love what you", "admire", "in awe", "passionate", "rockstar", "ninja",
    "disrupt", "trailblazing", "stellar",
)
_USE_VERBS = r"(?:use|using|used|tried|tested|signed up for|downloaded|subscribed to)"
_PRODUCT_WORDS = r"(?:your|the)\s+(?:product|app|platform|tool|service|api|software)s?"
PRODUCT_CLAIM_RE = re.compile(
    rf"\bI(?:'ve|'m| have| am)?\s+(?:been\s+|already\s+)?{_USE_VERBS}\s+(?:it\b|{_PRODUCT_WORDS})"
    r"|\bas an? (?:happy |long-?time |regular )?(?:user|customer|subscriber)\b",
    re.IGNORECASE,
)


def product_claim_re(startup_name: str) -> re.Pattern[str]:
    """Product-use claims, including ones that name the startup ("I've been using Acme")."""
    name = re.escape(startup_name)
    return re.compile(
        rf"{PRODUCT_CLAIM_RE.pattern}|\bI(?:'ve|'m| have| am)?\s+(?:been\s+|already\s+)?{_USE_VERBS}\s+{name}\b",
        re.IGNORECASE,
    )
CGPA_RE = re.compile(r"\b(?:c\.?\s?g\.?\s?p\.?\s?a|s\.?g\.?p\.?a|gpa|cpi|grade point)\b", re.IGNORECASE)


def _variant(founder_id: int, slot: str, n: int = 3) -> int:
    digest = hashlib.sha256(f"{founder_id}:{slot}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % n


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text))


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------
# Chip labels for "Facts used", by claim type. Names (yours, the founder's, the startup's) are not shown.
CLAIM_LABELS = {
    "profile.education": "Your education", "profile.project": "Your project", "profile.company": "Your experience",
    "profile.skill": "Your skill", "profile.github_url": "Your GitHub", "profile.linkedin_url": "Your LinkedIn",
    "profile.same_city": "Your city", "profile.hometown": "Your hometown", "profile.same_college": "Your college",
    "profile.past_company": "Your experience", "profile.domain_fit": "Shared focus",
    "profile.sector_interest": "Your interest", "profile.role_fit": "Your skill",
    "founder.role": "Founder role", "founder.city": "Founder city", "founder.education": "Founder education",
    "founder.past_companies": "Founder's past companies",
    "startup.sector": "Startup sector", "startup.city": "Startup city", "startup.description": "Startup description",
}
NAME_CLAIMS = {"profile.name", "founder.name", "startup.name"}


@dataclass
class Claim:
    sentence: str
    fact_type: str  # e.g. profile.project, founder.education, startup.name
    fact_ref: str  # the value used
    source: str  # the profile snippet, or "field: value" for founder/startup facts
    source_url: str | None = None

    @property
    def label(self) -> str:
        return CLAIM_LABELS.get(self.fact_type, self.fact_type)


@dataclass
class FactUsed:
    label: str  # "Your skill", "Founder role", ...
    value: str
    source: str
    source_url: str | None = None


def facts_used(claims: list[Claim]) -> list[FactUsed]:
    """Claims as chips: plain name claims dropped, one chip per (label, value).

    A value that is part of another chip's value under the same label (the description phrase
    inside the full description) is folded into the longer chip.
    """
    out: list[FactUsed] = []
    for c in claims:
        if c.fact_type in NAME_CLAIMS or not c.fact_ref.strip():
            continue
        value = c.fact_ref.strip()
        low = value.lower()
        same = [i for i, f in enumerate(out) if f.label == c.label
                and (low in f.value.lower() or f.value.lower() in low)]
        if same:
            i = same[0]
            if len(value) > len(out[i].value):
                out[i] = FactUsed(c.label, value, c.source, c.source_url)
            continue
        out.append(FactUsed(c.label, value, c.source, c.source_url))
    return out


@dataclass
class Unsupported:
    text: str
    kind: str  # number|skill|city|name|url|cgpa|phone|product_claim|cliche|time
    sentence: str


@dataclass
class Verification:
    faithful: bool
    unsupported: list[Unsupported]


@dataclass
class Draft:
    subject: str
    body: str
    claims: list[Claim]
    verification: Verification

    @property
    def word_count(self) -> int:
        return word_count(self.body)

    @property
    def facts_used(self) -> list[FactUsed]:
        return facts_used(self.claims)


@dataclass
class _Sentence:
    text: str
    claims: list[Claim] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Fact selection
# ---------------------------------------------------------------------------
def first_name(full: str) -> str:
    parts = full.split()
    return parts[0] if parts else full


def pick_education(facts: ProfileFacts) -> EducationFact | None:
    """The current college-level entry: ongoing first, else the most recent one."""
    college = [e for e in facts.education if not is_school_level(e) and (e.institution or e.degree or e.field)]
    if not college:
        return None
    ongoing = [e for e in college if e.end_year is None and e.start_year is not None]
    if ongoing:
        return max(ongoing, key=lambda e: e.start_year or 0)
    return max(college, key=lambda e: e.year or 0)


_STOP = {"and", "or", "the", "a", "an", "for", "of", "to", "in", "on", "with", "by", "from", "that", "which",
         "using", "into", "across", "its", "their", "is", "are", "as", "at", "it", "this", "built", "build",
         "builds", "develops", "provides", "platform", "platforms", "tool", "tools", "app", "system", "systems"}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#][a-z0-9+#/-]*", text.lower()) if len(w) > 1}


def _content_tokens(text: str) -> set[str]:
    return _tokens(text) - _STOP


def _startup_skills(startup: Startup) -> set[str]:
    return {s.lower() for s in match_skills(startup_text(startup))}


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _terms_text(terms: list[str]) -> str:
    return _join([display_term(t) for t in terms[:2]])


# ---------------------------------------------------------------------------
# Proof selection: which project or job overlaps most with the startup
# ---------------------------------------------------------------------------
# ASSUMPTIONS, not measured: description words that imply a skill area. A profile term counts as
# overlapping when the startup's text names it, or names a word from its area below.
_AREA_WORDS: dict[str, set[str]] = {
    "nlp": {"conversation", "conversational", "language", "languages", "text", "chat", "chatbot", "chatbots",
            "transcription", "translation", "summarisation", "summarization", "sentiment", "documents", "dubbing",
            "subtitling", "multilingual", "speech", "voice", "call", "calls", "prompts"},
    "speech": {"speech", "voice", "audio", "call", "calls", "dubbing", "transcription"},
    "vision": {"image", "images", "imaging", "video", "vision", "computer-vision", "camera", "visual", "satellite",
               "satellites", "imagery", "deepfake", "media", "sorting", "robotic", "thermal"},
    "genai": {"llm", "llms", "generative", "agents", "agent", "foundational", "copilot", "assistant", "prompts",
              "ai-native", "app-building", "synthetic", "generation"},
    "ml": {"ai", "ml", "ai-powered", "ai-enabled", "intelligence", "models", "predictive", "detection"},
    "data": {"analytics", "data", "insights", "dashboards", "metrics", "geospatial", "reporting", "accounting"},
    "backend": {"api", "apis", "backend", "integrations", "microservice", "databases", "ledger-based", "payment",
                "payments", "reconciliation", "gateway"},
    "frontend": {"ui", "front-end", "frontend", "designs", "web", "interface", "dashboards", "code"},
    "devops": {"cloud", "deployment", "kubernetes-native", "ci/cd", "gitops", "pipelines", "provisioning",
               "observability", "reliability", "logs", "traces", "delivery", "devops", "infrastructure"},
}
_SKILL_AREAS: dict[str, tuple[str, ...]] = {
    "nlp": ("nlp",), "spacy": ("nlp",), "nltk": ("nlp",), "hugging face": ("nlp", "genai"),
    "llms": ("genai", "nlp"), "rag": ("genai", "nlp"), "langchain": ("genai",), "langgraph": ("genai",),
    "generative ai": ("genai",), "ai agents": ("genai",), "agentic workflows": ("genai",),
    "tool calling": ("genai",), "prompt engineering": ("genai",),
    "computer vision": ("vision",), "opencv": ("vision",),
    "machine learning": ("ml",), "deep learning": ("ml",), "artificial intelligence": ("ml",),
    "pytorch": ("ml",), "tensorflow": ("ml",), "keras": ("ml",), "scikit-learn": ("ml",),
}
_CATEGORY_AREAS = {"data": ("data",), "backend": ("backend",), "database": ("backend",), "frontend": ("frontend",),
                   "devtools": ("devops",), "cloud": ("devops",)}
# Broad terms that say little about fit: they count, but a specific term (NLP, RAG, FastAPI) counts 3x.
GENERIC_TERMS = {"python", "java", "javascript", "typescript", "c", "c++", "sql", "html", "css", "git", "github",
                 "linux", "excel", "machine learning", "deep learning", "artificial intelligence",
                 "data analysis", "statistics", "oop", "data structures & algorithms"}
SPECIFIC_WEIGHT, GENERIC_WEIGHT = 3, 1


@lru_cache
def _skill_categories() -> dict[str, str]:
    from .cv_extract import _skill_terms  # canonical name -> category

    return {t.canonical.lower(): t.category or "" for t in _skill_terms()}


def term_weight(term: str) -> int:
    return GENERIC_WEIGHT if term.lower() in GENERIC_TERMS else SPECIFIC_WEIGHT


def _term_overlaps(term: str, startup_words: set[str], startup_skills: set[str]) -> bool:
    key = term.lower()
    if key in startup_skills or (_content_tokens(term) and _content_tokens(term) <= startup_words):
        return True
    areas = _SKILL_AREAS.get(key) or _CATEGORY_AREAS.get(_skill_categories().get(key, ""), ())
    if any(startup_words & _AREA_WORDS[a] for a in areas):
        return True
    # free-text tech ("speech recognition"): any of its words in an area the startup mentions
    words = _content_tokens(term)
    return any(words & ws and startup_words & ws for ws in _AREA_WORDS.values()) and key not in _skill_categories()


def _fact_terms(name: str, tech: list[str], details: list[str], snippet: str | None) -> list[str]:
    terms: list[str] = []
    for t in [*tech, *match_skills(" ".join([name, *details, snippet or ""]))]:
        if t.lower() not in {x.lower() for x in terms}:
            terms.append(t)
    return terms


def overlap_score(terms: list[str], startup: Startup) -> tuple[int, list[str]]:
    words = _content_tokens(startup_text(startup))
    skills = {s.lower() for s in match_skills(startup_text(startup))}
    hits = [t for t in terms if _term_overlaps(t, words, skills)]
    return sum(term_weight(t) for t in hits), hits


@dataclass
class ProofChoice:
    fact: ProjectFact | CompanyFact
    score: int
    terms: list[str]


def pick_proof(facts: ProfileFacts, startup: Startup) -> ProofChoice | None:
    """The project or job whose terms overlap most with the startup, specific terms weighted
    above generic ones. Ties: more words shared with the description, then projects, then order."""
    words = _content_tokens(startup_text(startup))
    best: tuple[tuple, ProofChoice] | None = None
    items: list[ProjectFact | CompanyFact] = [*facts.projects, *facts.companies]
    for i, fact in enumerate(items):
        if isinstance(fact, ProjectFact):
            terms = _fact_terms(fact.name, fact.tech, fact.details, fact.source_snippet)
        else:
            terms = _fact_terms(fact.name, [], fact.details, f"{fact.role or ''}")
        score, hits = overlap_score(terms, startup)
        shared = len(words & _content_tokens(" ".join(fact.details)))
        key = (score, shared, isinstance(fact, ProjectFact), -i)
        if best is None or key > best[0]:
            best = (key, ProofChoice(fact, score, hits))
    return best[1] if best else None


# ---------------------------------------------------------------------------
# Light paraphrase: a CV line "Trained NLP models to ..." becomes "trained NLP models to ..."
# ---------------------------------------------------------------------------
_IRREGULAR = {"build": "built", "make": "made", "lead": "led", "write": "wrote", "run": "ran", "set": "set",
              "win": "won", "teach": "taught", "drive": "drove", "bring": "brought", "cut": "cut", "grow": "grew",
              "put": "put", "do": "did", "get": "got", "give": "gave", "find": "found", "take": "took",
              "speak": "spoke", "hold": "held", "begin": "began", "choose": "chose", "spin": "spun"}
_VERBS = {
    "develop", "design", "implement", "create", "train", "deploy", "integrate", "automate", "optimise",
    "optimize", "analyse", "analyze", "improve", "reduce", "increase", "migrate", "refactor", "test", "launch",
    "maintain", "contribute", "collaborate", "research", "prototype", "fine-tune", "evaluate", "benchmark",
    "visualise", "visualize", "model", "engineer", "architect", "configure", "containerise", "containerize",
    "scrape", "clean", "process", "extract", "classify", "detect", "predict", "summarise", "summarize", "add",
    "use", "apply", "handle", "manage", "coordinate", "mentor", "present", "publish", "document", "debug", "fix",
    "monitor", "secure", "scale", "connect", "convert", "generate", "label", "annotate", "collect", "curate",
    "rank", "match", "parse", "index", "serve", "ship", "plan", "map", "scan", "tag", "log", "host", "measure",
    "streamline", "redesign", "rebuild", "port", "translate", "transcribe", "simulate", "compute", "estimate",
    "forecast", "recommend", "personalise", "personalize", "cache", "lower", "expand",
}
_DOUBLE_FINAL = {"ship", "plan", "map", "scan", "tag", "log", "stop"}
_NOT_VERBS = {"embedded", "distributed", "advanced", "based", "red", "need", "speed"}
ACTION_MAX_WORDS = 26


def _past(word: str) -> str | None:
    w = word.lower()
    if w in _NOT_VERBS:
        return None
    if w in _IRREGULAR.values() or (w.endswith("ed") and len(w) > 4):
        return w
    if w in _IRREGULAR:
        return _IRREGULAR[w]
    # "Builds" / "Designing" / "Shipping": map back to the base verb.
    stems = (w[:-1], w[:-2]) if w.endswith("s") else ()
    if w.endswith("ing") and len(w) >= 5:
        stems = (w[:-3], w[:-3] + "e", w[:-4])
    for stem in stems:
        if stem in _IRREGULAR:
            return _IRREGULAR[stem]
        if stem in _VERBS:
            return _past(stem)
    if w in _VERBS:
        if w.endswith("e"):
            return w + "d"
        if w.endswith("y") and w[-2:-1] not in "aeiou":
            return w[:-1] + "ied"
        if w in _DOUBLE_FINAL:
            return w + w[-1] + "ed"
        return w + "ed"
    return None


def action_clause(detail: str) -> str | None:
    """'Trained NLP models to summarise reports.' -> 'trained NLP models to summarise reports'.
    None when the line does not start with a verb, is too long to shorten cleanly, or uses a time word."""
    text = detail.strip().lstrip("-•*·▪–—> ").strip()
    text = re.sub(r"\s+", " ", text).rstrip(" .;:,")
    words = text.split(" ")
    if len(words) < 3:
        return None
    past = _past(words[0].strip(",:"))
    if past is None:
        return None
    clause = " ".join([past, *words[1:]])
    if len(clause.split()) > ACTION_MAX_WORDS:
        head = " ".join(clause.split()[:ACTION_MAX_WORDS])
        cut = max(head.rfind(", "), head.rfind("; "), head.rfind(" and "))
        if cut == -1 or len(head[:cut].split()) < 6:
            return None
        clause = head[:cut]
    if TIME_RE.search(clause) or PRESENT_TIME_RE.search(clause):
        return None
    return clause


# ---------------------------------------------------------------------------
# Startup description -> one short noun phrase (at most 12 words, taken from the stored text)
# ---------------------------------------------------------------------------
PHRASE_MAX_WORDS = 12
_CLAUSE_MARKERS = (" that ", " which ", " including ", " such as ", " supporting ", " enabling ", " using ",
                   " connected ", " with ", " to help ", " so that ", " (")


def description_phrase(description: str | None) -> tuple[str | None, str] | None:
    """('builds', 'an AI conversation intelligence platform'), or (None, phrase) if the description
    does not start with a verb. None when no phrase of 2-12 words can be taken from it."""
    if not description:
        return None
    text = re.sub(r"\s+", " ", description.strip()).rstrip(".")
    first, _, rest = text.partition(" ")
    verb = first.lower() if re.fullmatch(r"[A-Z][a-z]+s", first) and rest else None
    obj = rest if verb else text
    for marker in _CLAUSE_MARKERS:
        idx = obj.find(marker)
        if idx > 0:
            obj = obj[:idx]
    obj = obj.rstrip(" ,;")

    def size(t: str) -> int:
        return len(t.split())

    head, sep, tail = obj.partition(" for ")
    head_first = head.split(",")[0].strip()
    candidates = [obj]
    if sep and "," not in tail:
        candidates.append(f"{head_first} for {tail}")
    candidates += [head.strip(), head_first]
    for c in candidates:
        if 2 <= size(c) <= PHRASE_MAX_WORDS:
            return verb, c
    return None


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------
class EmailBuilder:
    def __init__(self, facts: ProfileFacts, founder: Founder, reasons: list[Reason]):
        if facts.name is None or not facts.name.value.strip():
            raise ValueError("The profile needs a name before drafting emails.")
        self.facts = facts
        self.founder = founder
        self.startup: Startup = founder.startup
        self.reasons = reasons
        self.fid = founder.id

    # -- claim helpers -------------------------------------------------------
    def _profile_claim(self, sentence: str, fact_type: str, ref: str, snippet: str | None) -> Claim:
        return Claim(sentence, fact_type, ref, snippet or ref)

    def _startup_claim(self, sentence: str, column: str) -> Claim:
        value = getattr(self.startup, column)
        return Claim(sentence, f"startup.{column}", str(value), f"startup.{column}: {value}", self.startup.source_url)

    def _founder_claim(self, sentence: str, column: str) -> Claim:
        value = getattr(self.founder, column)
        return Claim(sentence, f"founder.{column}", str(value), f"founder.{column}: {value}",
                     self.founder.field_source_url(column))

    def _pick(self, slot: str, options: tuple[str, ...]) -> str:
        return options[_variant(self.fid, slot, len(options))]

    # -- slots ---------------------------------------------------------------
    def greeting(self) -> _Sentence:
        first = first_name(self.founder.name)
        text = self._pick("greeting", GREETINGS).format(first=first)
        return _Sentence(text, [self._founder_claim(text, "name")])

    def intro(self) -> _Sentence:
        name = self.facts.name.value.strip()
        edu = pick_education(self.facts)
        claims: list[Claim] = []
        if edu is None:
            kind, study, inst = "name_only", "", ""
        else:
            study = " in ".join(p for p in (edu.degree, edu.field) if p)
            inst = edu.institution or ""
            graduated = edu.end_year is not None and edu.end_year < date.today().year
            if study and inst:
                kind = "full_graduate" if graduated else "full_student"
            elif inst:
                kind = "inst_only"
            elif study:
                kind = "study_only"
            else:
                kind = "name_only"
        text = self._pick("intro", INTROS[kind]).format(name=name, study=study, inst=inst)
        claims.append(self._profile_claim(text, "profile.name", name, self.facts.name.source_snippet))
        if edu is not None and kind != "name_only":
            ref = ", ".join(p for p in (study, inst) if p)
            claims.append(self._profile_claim(text, "profile.education", ref, edu.source_snippet))
        return _Sentence(text, claims)

    def _reason_values(self, r: Reason) -> dict[str, str]:
        role = ""
        if r.type == "past_company":
            mine = next((c for c in self.facts.companies if normalise_company(c.name) == normalise_company(r.value)),
                        None)
            role = f" as {mine.role}" if mine and mine.role else ""
        founder_side = r.founder_or_startup_field.startswith("founder.")
        anchor = "you" if founder_side else self.startup.name
        return {
            "startup": self.startup.name, "city": r.value, "inst": r.value, "company": r.value,
            "terms": _terms_text(r.terms), "sector": r.value, "role": r.value, "as_role": role,
            "anchor": anchor, "Anchor": "You" if founder_side else self.startup.name,
            "anchor_is": "you're" if founder_side else f"{self.startup.name} is",
        }

    def _reason_claims(self, text: str, r: Reason) -> list[Claim]:
        claims = [Claim(text, f"profile.{r.type}", r.value, snippet) for snippet in r.profile_snippets]
        if r.type == "domain_fit":
            columns = [c for c in ("description", "sector") if getattr(self.startup, c)]
            return claims + [self._startup_claim(text, c) for c in columns]
        target, column = r.founder_or_startup_field.split(":", 1)[0].split(".", 1)
        if target == "founder":
            return claims + [self._founder_claim(text, column)]
        return claims + [self._startup_claim(text, column)]

    def hook(self) -> _Sentence:
        if not self.reasons:
            sector = f"{self.startup.sector} " if self.startup.sector else ""
            text = self._pick("hook", HOOKS["none"]).format(startup=self.startup.name, sector=sector)
            claims = [self._startup_claim(text, "name")]
            if self.startup.sector:
                claims.append(self._startup_claim(text, "sector"))
            return _Sentence(text, claims)
        r = self.reasons[0]
        text = self._pick("hook", HOOKS[r.type]).format(**self._reason_values(r))
        return _Sentence(text, self._reason_claims(text, r))

    def second_reason(self) -> _Sentence | None:
        if len(self.reasons) < 2:
            return None
        r = self.reasons[1]
        text = SECOND_REASON[r.type].format(**self._reason_values(r))
        return _Sentence(text, self._reason_claims(text, r))

    def description(self) -> _Sentence | None:
        found = description_phrase(self.startup.description)
        if found is None:
            return None
        verb, phrase = found
        text = self._pick("description", DESCRIPTION).format(
            startup=self.startup.name, verb=verb or "works on", phrase=phrase
        )
        claim = Claim(text, "startup.description", phrase, f"startup.description: {self.startup.description}",
                      self.startup.source_url)
        return _Sentence(text, [claim])

    def _actions(self, fact: ProjectFact | CompanyFact) -> list[tuple[str, str]]:
        """(paraphrased action, exact source line) for each usable description line, best overlap first."""
        words = _content_tokens(startup_text(self.startup))
        usable = [(action_clause(d), d) for d in fact.details]
        ranked = sorted(
            ((a, d) for a, d in usable if a),
            key=lambda ad: -(overlap_score(_fact_terms("", [], [ad[1]], None), self.startup)[0] * 10
                             + len(words & _content_tokens(ad[1]))),
        )
        return ranked

    def proof(self) -> _Sentence | None:
        choice = pick_proof(self.facts, self.startup)
        self._proof_choice = choice
        if choice is None:
            skills = self._top_skills()
            if not skills:
                return None
            text = self._pick("proof", PROOF_SKILLS).format(skills=_join([s.name for s in skills]))
            return _Sentence(text, [self._profile_claim(text, "profile.skill", s.name, s.source_snippet) for s in skills])
        item = choice.fact
        actions = self._actions(item)
        if isinstance(item, ProjectFact):
            if actions:
                action, line = actions[0]
                options = PROOF_PROJECT_ACTION
                if action.startswith("built "):
                    options = PROOF_PROJECT_ACTION[1:]  # avoid "I built X, where I built Y"
                text = self._pick("proof", options).format(project=item.name, action=action)
                return _Sentence(text, [self._profile_claim(text, "profile.project", item.name, line)])
            tech = (choice.terms + [t for t in item.tech if t not in choice.terms])[:2]
            options = PROOF_PROJECT if tech else PROOF_PROJECT_NO_TECH
            text = self._pick("proof", options).format(project=item.name, tech=_join(tech))
            ref = f"{item.name} ({', '.join(tech)})" if tech else item.name
            return _Sentence(text, [self._profile_claim(text, "profile.project", ref, item.source_snippet)])
        if actions:
            action, line = actions[0]
            text = self._pick("proof", PROOF_COMPANY_ACTION).format(
                company=item.name,
                comma_role=f", as {item.role}," if item.role else "",
                role_lead=f"As {item.role}" if item.role else "In my role",
                action=action,
            ).replace(",,", ",")
            ref = f"{item.role} at {item.name}" if item.role else item.name
            return _Sentence(text, [self._profile_claim(text, "profile.company", ref, line)])
        as_role = f" as {item.role}" if item.role else ""
        text = self._pick("proof", PROOF_COMPANY).format(company=item.name, as_role=as_role)
        ref = f"{item.role} at {item.name}" if item.role else item.name
        return _Sentence(text, [self._profile_claim(text, "profile.company", ref, item.source_snippet)])

    def proof_extra(self) -> _Sentence | None:
        """A second description line of the same project or job, used only to reach the word minimum."""
        choice = getattr(self, "_proof_choice", None)
        if choice is None:
            return None
        actions = self._actions(choice.fact)
        if len(actions) < 2:
            return None
        action, line = actions[1]
        text = self._pick("proof_extra", PROOF_EXTRA).format(action=action)
        kind = "profile.project" if isinstance(choice.fact, ProjectFact) else "profile.company"
        return _Sentence(text, [self._profile_claim(text, kind, choice.fact.name, line)])

    def _top_skills(self, used: str = "") -> list:
        startup_skills = _startup_skills(self.startup)
        skills = [s for s in self.facts.skills if s.name.lower() not in used.lower()]
        skills.sort(key=lambda s: (s.name.lower() not in startup_skills, s.category in (None, "other")))
        return skills[:3]

    def skills_line(self, used: str) -> _Sentence | None:
        skills = self._top_skills(used)
        if not skills:
            return None
        text = self._pick("skills", SKILLS_LINE).format(skills=_join([s.name for s in skills]))
        return _Sentence(text, [self._profile_claim(text, "profile.skill", s.name, s.source_snippet) for s in skills])

    def motivation(self) -> _Sentence:
        return _Sentence(self._pick("motivation", MOTIVATION))

    def ask(self) -> _Sentence:
        text = self._pick("ask", ASKS).format(startup=self.startup.name)
        return _Sentence(text, [self._startup_claim(text, "name")])

    def closing(self) -> _Sentence:
        return _Sentence(self._pick("closing", CLOSINGS))

    def offer(self) -> _Sentence:
        return _Sentence(self._pick("offer", OFFERS))

    def signoff(self) -> tuple[str, list[Claim]]:
        lines = [self._pick("signoff", SIGNOFFS), self.facts.name.value.strip()]
        claims: list[Claim] = []
        for fact, kind in ((self.facts.github_url, "github_url"), (self.facts.linkedin_url, "linkedin_url")):
            if fact and fact.value:
                lines.append(fact.value)
                claims.append(self._profile_claim(fact.value, f"profile.{kind}", fact.value, fact.source_snippet))
        return "\n".join(lines), claims

    def subject(self) -> str:
        return self._pick("subject", SUBJECTS).format(startup=self.startup.name, name=self.facts.name.value.strip())

    # -- assembly ------------------------------------------------------------
    def build(self) -> tuple[str, str, list[Claim]]:
        greeting = self.greeting()
        intro, hook, proof, motivation, ask = self.intro(), self.hook(), self.proof(), self.motivation(), self.ask()
        signoff, signoff_claims = self.signoff()

        # Optional sentences, in priority order, each with the slot it follows.
        optional: list[tuple[str, _Sentence | None]] = [
            ("hook", self.description()),
            ("hook", self.second_reason()),
            ("proof", self.proof_extra()),
            ("proof", self.skills_line(used=proof.text if proof else "")),
            ("ask", self.closing()),
            ("ask", self.offer()),
        ]
        chosen: dict[str, list[_Sentence]] = {"hook": [], "proof": [], "ask": []}

        def assemble() -> tuple[str, list[_Sentence]]:
            para1 = [intro, hook, *chosen["hook"]]
            para2 = [s for s in (proof, *chosen["proof"], motivation) if s is not None]
            para3 = [ask, *chosen["ask"]]
            paragraphs = [greeting.text] + [" ".join(s.text for s in p) for p in (para1, para2, para3)] + [signoff]
            return "\n\n".join(paragraphs), [greeting, *para1, *para2, *para3]

        body, sentences = assemble()
        for slot, sentence in optional:
            if word_count(body) >= WORD_MIN:
                break
            if sentence is None:
                continue
            chosen[slot].append(sentence)
            candidate, _ = assemble()
            if word_count(candidate) > WORD_MAX:
                chosen[slot].pop()
                continue
            body = candidate
        body, sentences = assemble()
        claims = [c for s in sentences for c in s.claims] + signoff_claims
        return self.subject(), body, claims


def allowed_facts(facts: ProfileFacts, founder: Founder) -> "Allowed":
    """Everything a draft may mention: profile fact values (not raw CV text) plus stored fields."""
    s = founder.startup
    values: list[str] = []
    for single in (facts.name, facts.email, facts.city, facts.hometown, facts.github_url, facts.linkedin_url,
                   facts.portfolio_url):
        if single:
            values.append(single.value)
    for e in facts.education:
        values += [e.institution or "", e.degree or "", e.field or ""]
        values += [str(y) for y in (e.start_year, e.end_year) if y]
    for c in facts.companies:
        values += [c.name, c.role or "", *c.details]
    values += [x.name for x in facts.skills] + [x.name for x in facts.interests] + [x.name for x in facts.activities]
    for p in facts.projects:
        values += [p.name, *p.tech, *p.details]
    founder_values = [founder.name, founder.role, founder.education, founder.past_companies, founder.city]
    startup_values = [s.name, s.domain, s.sector, s.city, s.description, s.stage, s.source_url]
    values += [v for v in founder_values + startup_values if v]
    urls = {v.rstrip("/").lower() for v in values if v.startswith("http")}
    # "currently studying" is backed by a dated, ongoing education entry; nothing else dates the present.
    ongoing = any(e.start_year and e.end_year is None and not is_school_level(e) for e in facts.education)
    return Allowed(text=" \n ".join(v for v in values if v), urls=urls, startup_name=s.name, ongoing=ongoing)


# ---------------------------------------------------------------------------
# Verifier
# ---------------------------------------------------------------------------
_URL_RE = re.compile(r"https?://\S+|www\.\S+|\b[\w.-]+\.(?:com|in|io|dev|org|net|me|ai|app|co)/\S*", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9&.+#'’-]*")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?:;,])\s+|\n+")
# Words that may start a sentence without being a name. Mid-sentence capitals are always checked.
_COMMON_CAPITALISED = {
    "i", "i'm", "i've", "i'd", "i'll", "the", "this", "that", "these", "those", "it", "it's", "we", "we're", "you",
    "you're", "your", "my", "our", "also", "and", "but", "so", "if", "when", "while", "looking", "thanks", "thank",
    "happy", "please", "just", "let", "hope", "would", "could", "can", "do", "does", "did", "are", "is", "was",
    "have", "has", "had", "here", "there", "as", "in", "at", "on", "for", "with", "since", "recently", "currently",
    "best", "regards", "cheers", "sincerely", "warm", "warmly", "kind", "hi", "hello", "hey", "dear", "sure", "yes",
    "no", "ok", "okay", "feel", "any", "both", "only", "even", "most", "many", "some", "what", "why", "how", "who",
    "where", "which", "one", "over", "after", "before", "during", "last", "next", "each", "every", "not", "now",
    "then", "again", "being", "having", "a", "an", "to", "from", "of", "about", "all", "however", "meanwhile",
    "re", "fwd", "p.s", "ps", "lastly", "finally", "first", "second", "also", "either", "unfortunately",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february", "march",
    "april", "may", "june", "july", "august", "september", "october", "november", "december", "english",
}


def _norm_token(tok: str) -> str:
    tok = tok.replace("’", "'").rstrip(".'-")
    tok = re.sub(r"'s$", "", tok)
    return tok.lower()


def _template_vocabulary() -> set[str]:
    texts: list[str] = [*SUBJECTS, *GREETINGS, *DESCRIPTION, *PROOF_PROJECT_ACTION, *PROOF_COMPANY_ACTION,
                        *PROOF_EXTRA, *PROOF_PROJECT, *PROOF_PROJECT_NO_TECH, *PROOF_COMPANY, *PROOF_SKILLS,
                        *SKILLS_LINE, *MOTIVATION, *ASKS, *CLOSINGS, *OFFERS, *SIGNOFFS, *FOLLOWUP_OPENERS, *FOLLOWUP_ASKS,
                        *SECOND_REASON.values(), "As In my role"]
    for group in (*INTROS.values(), *HOOKS.values()):
        texts += list(group)
    vocab: set[str] = set()
    for t in texts:
        vocab |= {_norm_token(m) for m in _TOKEN_RE.findall(re.sub(r"\{\w+\}", " ", t))}
    return vocab


TEMPLATE_VOCAB = _template_vocabulary()


@dataclass
class Allowed:
    text: str
    urls: set[str]
    startup_name: str = ""
    ongoing: bool = False  # the profile has a dated, ongoing education entry

    def __post_init__(self) -> None:
        stripped = _URL_RE.sub(" ", self.text)
        self.tokens = {_norm_token(t) for t in _TOKEN_RE.findall(stripped)}
        self.tokens |= {_norm_token(p) for t in _TOKEN_RE.findall(stripped) for p in re.split(r"[.&+'-]", t) if p}
        self.numbers = set(_NUMBER_RE.findall(stripped)) | {ASK_MINUTES}
        self.skills = {s.lower() for s in match_skills(self.text)}
        self.cities = set(match_cities(self.text))


def _sentence_of(text: str, start: int) -> str:
    left = max(text.rfind(c, 0, start) for c in ".!?\n") + 1
    rights = [i for i in (text.find(c, start) for c in ".!?\n") if i != -1]
    right = min(rights) + 1 if rights else len(text)
    return text[left:right].strip()


def verify(text: str, allowed: Allowed) -> Verification:
    """Re-parse the final text and flag anything not traceable to the allowed facts."""
    found: list[Unsupported] = []
    seen: set[tuple[str, str]] = set()

    def flag(item: str, kind: str, pos: int) -> None:
        key = (item.lower(), kind)
        if key not in seen:
            seen.add(key)
            found.append(Unsupported(item, kind, _sentence_of(text, max(pos, 0))))

    for m in CGPA_RE.finditer(text):
        flag(m.group(0), "cgpa", m.start())
    if contains_phone(_URL_RE.sub(" ", text)):
        flag("phone number", "phone", 0)
    for m in product_claim_re(allowed.startup_name).finditer(text):
        flag(m.group(0), "product_claim", m.start())
    # Time words need a dated fact behind them (see TIME_RE / PRESENT_TIME_RE).
    for m in TIME_RE.finditer(text):
        flag(m.group(0), "time", m.start())
    if not allowed.ongoing:
        for m in PRESENT_TIME_RE.finditer(text):
            flag(m.group(0), "time", m.start())
    lowered = text.lower()
    for phrase in CLICHES:
        for m in re.finditer(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", lowered):
            flag(text[m.start():m.end()], "cliche", m.start())

    for m in _URL_RE.finditer(text):
        url = m.group(0).rstrip(".,);").rstrip("/").lower()
        if url not in allowed.urls and not any(url == u.split("://", 1)[-1] for u in allowed.urls):
            flag(m.group(0), "url", m.start())

    # Blank out URLs and email addresses (keeping offsets) before reading words and numbers.
    plain = _EMAIL_RE.sub(lambda m: " " * len(m.group(0)), _URL_RE.sub(lambda m: " " * len(m.group(0)), text))

    for m in _NUMBER_RE.finditer(plain):
        if m.group(0) not in allowed.numbers:
            flag(m.group(0), "number", m.start())
    for skill in match_skills(plain):
        if skill.lower() not in allowed.skills and _norm_token(skill) not in allowed.tokens:
            flag(skill, "skill", lowered.find(skill.lower()))
    for city in match_cities(plain):
        if city not in allowed.cities:
            flag(city, "city", lowered.find(city.lower()))

    # Capitalised words (companies, institutions, projects, names) must come from the facts.
    for sentence_match in re.finditer(r"[^.!?\n]+[.!?]?", plain):
        sentence = sentence_match.group(0)
        tokens = list(_TOKEN_RE.finditer(sentence))
        for i, tok in enumerate(tokens):
            word = tok.group(0)
            if not word[0].isupper():
                continue
            norm = _norm_token(word)
            if not norm or norm in allowed.tokens or norm.replace("'", "") in allowed.tokens:
                continue
            if norm in TEMPLATE_VOCAB or norm in _COMMON_CAPITALISED:
                continue
            if word.isdigit():
                continue
            flag(word.rstrip(".'’"), "name", sentence_match.start() + tok.start())

    return Verification(faithful=not found, unsupported=found)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def generate(facts: ProfileFacts, founder: Founder, reasons: list[Reason]) -> Draft:
    builder = EmailBuilder(facts, founder, reasons)
    subject, body, claims = builder.build()
    verification = verify(f"{subject}\n{body}", allowed_facts(facts, founder))
    return Draft(subject, body, claims, verification)


def generate_followup(facts: ProfileFacts, founder: Founder, reasons: list[Reason], original_subject: str) -> Draft:
    builder = EmailBuilder(facts, founder, reasons)
    greeting = builder.greeting()
    opener = builder._pick("followup_opener", FOLLOWUP_OPENERS).format(startup=founder.startup.name)
    sentences = [greeting, _Sentence(opener, [builder._startup_claim(opener, "name")])]
    if reasons:
        r = reasons[0]
        text = SECOND_REASON[r.type].format(**builder._reason_values(r))
        sentences.append(_Sentence(text, builder._reason_claims(text, r)))
    sentences.append(_Sentence(builder._pick("followup_ask", FOLLOWUP_ASKS)))
    signoff, signoff_claims = builder.signoff()
    body = "\n\n".join([greeting.text, " ".join(s.text for s in sentences[1:]), signoff])
    subject = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject}"
    claims = [c for s in sentences for c in s.claims] + signoff_claims
    verification = verify(f"{subject}\n{body}", allowed_facts(facts, founder))
    return Draft(subject, body, claims, verification)


def check(text: str, facts: ProfileFacts, founder: Founder) -> Verification:
    return verify(text, allowed_facts(facts, founder))
