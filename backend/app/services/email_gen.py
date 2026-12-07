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

from ..models import Founder, Startup
from ..schemas import CompanyFact, EducationFact, ProfileFacts, ProjectFact
from .cv_extract import contains_phone, match_cities, match_skills
from .matching import Reason, is_school_level, normalise_company, startup_text

WORD_MIN, WORD_MAX = 90, 130
ASK_MINUTES = "15"  # the only number the templates introduce themselves

# ---------------------------------------------------------------------------
# Templates: three phrasings per slot, picked by a stable hash of the founder id.
# Placeholders are filled only with stored facts. No flattery, no product-use claims.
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
        "I'm {name}, currently doing my {study} at {inst}.",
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
        "I'm {name}, currently doing my {study}.",
    ),
    "name_only": (
        "I'm {name}, and I'm looking for an engineering internship.",
        "My name is {name}, and I'm looking for an engineering internship.",
        "I'm {name}, and I'm hoping to find an engineering internship.",
    ),
}
HOOKS = {
    "same_city": (
        "I'm based in {city}, which is how {startup} first came onto my radar.",
        "I live in {city}, so {startup} was one of the first teams I looked up.",
        "Being in {city} myself, I wanted to reach out to {startup} directly.",
    ),
    "hometown": (
        "{city} is my hometown, so the {city} connection made me want to write.",
        "I grew up in {city}, so I was glad to see the {city} link with {startup}.",
        "Growing up in {city} is part of why {startup} caught my attention.",
    ),
    "same_college": (
        "We're both from {inst}, which is how I came across your work at {startup}.",
        "I noticed we share {inst}, and that led me to read about {startup}.",
        "As someone from {inst} as well, I was keen to learn more about {startup}.",
    ),
    "past_company": (
        "I saw you were at {company} before {startup}; I've worked there too{as_role}.",
        "We have {company} in common: I worked there{as_role}, and you were there before {startup}.",
        "Your time at {company} caught my eye, since I've worked there as well{as_role}.",
    ),
    "domain_fit": (
        "{startup}'s work on {terms} lines up closely with what I've been building.",
        "What drew me to {startup} is {terms}, which is the area I've been working in.",
        "I've been working on {terms} myself, so {startup} stood out to me.",
    ),
    "sector_interest": (
        "{sector} is the space I most want to work in, and {startup} is building in it.",
        "My interest in {sector} is what led me to {startup}.",
        "I'm keen to work in {sector}, which is why {startup} stood out to me.",
    ),
    "role_fit": (
        "Since you lead the technical side at {startup} as {role}, I thought you'd be the right person to ask.",
        "As {role} at {startup}, you're probably the best person to ask about engineering roles.",
        "I'm writing to you as {role} at {startup} because I'm looking for an engineering internship.",
    ),
    "none": (
        "I came across {startup} while looking at {sector}startups to write to.",
        "I've been reading about {sector}teams, and {startup} is one I wanted to contact.",
        "{startup} is one of the {sector}teams I most wanted to write to.",
    ),
}
# A shorter line for the second-strongest reason, used only when the draft is too short.
SECOND_REASON = {
    "same_city": "I'm also in {city}, so meeting in person would be easy.",
    "hometown": "{city} also happens to be my hometown.",
    "same_college": "We also share {inst}.",
    "past_company": "We also both spent time at {company}.",
    "domain_fit": "My own work on {terms} overlaps with what {startup} does.",
    "sector_interest": "I'm also keen on {sector} in general.",
    "role_fit": "Since you're {role}, I hoped you'd be the right person to ask.",
}
DESCRIPTION = (
    "I read that {startup} {description}",
    "As I understand it, {startup} {description}",
    "From what I've read, {startup} {description}",
)
PROOF_PROJECT = (
    "Recently I built {project} using {tech}.",
    "One project I'm proud of is {project}, built with {tech}.",
    "The most relevant thing I've built is {project}, which uses {tech}.",
)
PROOF_PROJECT_NO_TECH = (
    "Recently I built {project}.",
    "One project I'm proud of is {project}.",
    "The most relevant thing I've built is {project}.",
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
    "I'd like to bring that experience to a small team where I can ship real features.",
    "I'm looking for a place where I can apply that and learn from people building in production.",
    "I want to keep doing that kind of work on a team that ships to real users.",
)
ASKS = (
    "Would you be open to a " + ASK_MINUTES + "-minute chat about engineering internships at {startup}?",
    "Do you take engineering interns at {startup}, and if so, could we talk for " + ASK_MINUTES + " minutes?",
    "Could we find " + ASK_MINUTES + " minutes for a short call about interning at {startup}?",
)
CLOSINGS = ("Thanks for reading.", "Thank you for your time.", "I appreciate you reading this.")
SIGNOFFS = ("Best,", "Thanks,", "Regards,")
FOLLOWUP_OPENERS = (
    "Just following up on my note from a few days ago about an engineering internship at {startup}.",
    "I wanted to check back on my email from a few days ago about interning at {startup}.",
    "Bumping my earlier note about an engineering internship at {startup} in case it got buried.",
)
FOLLOWUP_ASKS = (
    "If now isn't a good time, a one-line reply on whether you take interns would still help a lot.",
    "Even a quick yes or no on whether you take interns would be really helpful.",
    "If someone else on the team handles internships, I'd be grateful for a pointer.",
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
@dataclass
class Claim:
    sentence: str
    fact_type: str  # e.g. profile.project, founder.education, startup.name
    fact_ref: str  # the value used
    source: str  # the profile snippet, or "field: value" for founder/startup facts
    source_url: str | None = None


@dataclass
class Unsupported:
    text: str
    kind: str  # number|skill|city|name|url|cgpa|phone|product_claim|cliche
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


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#]+", text.lower()) if len(w) > 1}


def _startup_skills(startup: Startup) -> set[str]:
    return {s.lower() for s in match_skills(startup_text(startup))}


def _overlap(names: list[str], startup: Startup) -> list[str]:
    words = _tokens(startup_text(startup))
    skills = _startup_skills(startup)
    return [n for n in names if n.lower() in skills or (_tokens(n) and _tokens(n) <= words)]


def pick_proof(facts: ProfileFacts, startup: Startup) -> ProjectFact | CompanyFact | None:
    """The project or job with the best tech overlap with the startup; projects win ties."""
    best: tuple[int, int, ProjectFact | CompanyFact] | None = None
    for i, p in enumerate(facts.projects):
        score = len(_overlap(p.tech, startup)) * 2 + len(_tokens(p.name) & _tokens(startup_text(startup)))
        if best is None or (score, -i) > (best[0], best[1]):
            best = (score, -i, p)
    for i, c in enumerate(facts.companies):
        score = len(_tokens(c.role or "") & _tokens(startup_text(startup)))
        if best is None or score > best[0]:
            best = (score, -100 - i, c)
    return best[2] if best else None


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _terms_text(terms: list[str]) -> str:
    shown = [t.upper() if len(t) <= 3 else t for t in terms[:2]]
    return _join(shown)


def _description_clause(description: str | None) -> str | None:
    """'Builds X.' -> 'builds X.' so it reads after the startup name; None if it is not a verb phrase."""
    if not description:
        return None
    first = description.split()[0]
    if not re.fullmatch(r"[A-Z][a-z]+s", first):
        return None
    text = description[0].lower() + description[1:]
    return text if text.endswith(".") else text + "."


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
        return {
            "startup": self.startup.name, "city": r.value, "inst": r.value, "company": r.value,
            "terms": _terms_text(r.terms), "sector": r.value, "role": r.value, "as_role": role,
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
        clause = _description_clause(self.startup.description)
        if clause is None:
            return None
        text = self._pick("description", DESCRIPTION).format(startup=self.startup.name, description=clause)
        return _Sentence(text, [self._startup_claim(text, "description")])

    def proof(self) -> _Sentence | None:
        item = pick_proof(self.facts, self.startup)
        if isinstance(item, ProjectFact):
            tech = (_overlap(item.tech, self.startup) + [t for t in item.tech if t not in _overlap(item.tech, self.startup)])[:2]
            options = PROOF_PROJECT if tech else PROOF_PROJECT_NO_TECH
            text = self._pick("proof", options).format(project=item.name, tech=_join(tech))
            ref = f"{item.name} ({', '.join(tech)})" if tech else item.name
            return _Sentence(text, [self._profile_claim(text, "profile.project", ref, item.source_snippet)])
        if isinstance(item, CompanyFact):
            as_role = f" as {item.role}" if item.role else ""
            text = self._pick("proof", PROOF_COMPANY).format(company=item.name, as_role=as_role)
            ref = f"{item.role} at {item.name}" if item.role else item.name
            return _Sentence(text, [self._profile_claim(text, "profile.company", ref, item.source_snippet)])
        skills = self._top_skills()
        if not skills:
            return None
        text = self._pick("proof", PROOF_SKILLS).format(skills=_join([s.name for s in skills]))
        return _Sentence(text, [self._profile_claim(text, "profile.skill", s.name, s.source_snippet) for s in skills])

    def _top_skills(self, used: str = "") -> list:
        startup_skills = _startup_skills(self.startup)
        skills = [s for s in self.facts.skills if s.name.lower() not in used.lower()]
        skills.sort(key=lambda s: (s.name.lower() not in startup_skills, s.category in (None, "other")))
        return skills[:3]

    def skills_line(self, used: str) -> _Sentence | None:
        skills = self._top_skills(used)
        if len(skills) < 2:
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
            ("proof", self.skills_line(used=proof.text if proof else "")),
            ("ask", self.closing()),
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
        values += [c.name, c.role or ""]
    values += [x.name for x in facts.skills] + [x.name for x in facts.interests] + [x.name for x in facts.activities]
    for p in facts.projects:
        values += [p.name, *p.tech]
    founder_values = [founder.name, founder.role, founder.education, founder.past_companies, founder.city]
    startup_values = [s.name, s.domain, s.sector, s.city, s.description, s.stage, s.source_url]
    values += [v for v in founder_values + startup_values if v]
    urls = {v.rstrip("/").lower() for v in values if v.startswith("http")}
    return Allowed(text=" \n ".join(v for v in values if v), urls=urls, startup_name=s.name)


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
    texts: list[str] = [*SUBJECTS, *GREETINGS, *DESCRIPTION, *PROOF_PROJECT, *PROOF_PROJECT_NO_TECH, *PROOF_COMPANY,
                        *PROOF_SKILLS, *SKILLS_LINE, *MOTIVATION, *ASKS, *CLOSINGS, *SIGNOFFS, *FOLLOWUP_OPENERS,
                        *FOLLOWUP_ASKS, *SECOND_REASON.values()]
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
