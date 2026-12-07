"""Candidate founder addresses from name patterns, and pattern inference."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Prior weight of each local-part pattern, used only to ORDER guesses when the
# domain gives no evidence. These numbers are ASSUMPTIONS (rough intuition for
# small startups), NOT measured from any dataset. Change them freely.
PATTERN_PRIORS: dict[str, float] = {
    "first": 0.32,
    "first.last": 0.26,
    "firstl": 0.12,
    "f.last": 0.12,
    "first_last": 0.08,
    "last": 0.10,
}
PATTERNS = tuple(PATTERN_PRIORS)

HONORIFICS = {
    "dr", "mr", "mrs", "ms", "miss", "mx", "prof", "professor", "sir", "shri", "sri", "smt",
    "kumari", "er", "ca", "adv", "capt", "col", "lt", "maj", "jr", "sr", "ii", "iii", "phd",
}


@dataclass(frozen=True)
class NameParts:
    first: str
    last: str | None  # None when the surname is only an initial ("Ramanathan R.V.")
    last_initial: str | None


@dataclass(frozen=True)
class Candidate:
    address: str
    pattern: str


def ascii_fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def split_name(full_name: str) -> NameParts | None:
    tokens = []
    for raw in re.split(r"[\s,]+", ascii_fold(full_name).lower()):
        word = raw.strip(".")
        if not word or word in HONORIFICS:
            continue
        initials_only = bool(re.fullmatch(r"(?:[a-z]\.)+[a-z]?\.?", raw)) or len(re.sub(r"[^a-z]", "", word)) == 1
        cleaned = re.sub(r"[^a-z]", "", word)
        if cleaned:
            tokens.append((cleaned, initials_only))
    if not tokens or tokens[0][1]:
        return None
    first = tokens[0][0]
    if len(tokens) == 1:
        return NameParts(first, None, None)
    last, last_is_initial = tokens[-1]
    if last_is_initial:
        return NameParts(first, None, last[0])
    return NameParts(first, last, last[0])


def render(pattern: str, parts: NameParts) -> str | None:
    f, l = parts.first, parts.last
    if pattern == "first":
        return f
    if pattern == "firstl":
        return f + parts.last_initial if parts.last_initial else None
    if l is None:
        return None
    return {
        "first.last": f"{f}.{l}",
        "f.last": f"{f[0]}.{l}",
        "first_last": f"{f}_{l}",
        "last": l,
    }.get(pattern)


def candidates_for(name: str, domain: str, preferred: list[str] | tuple[str, ...] = ()) -> list[Candidate]:
    """Ranked candidates: `preferred` patterns first (in order), then by prior weight."""
    parts = split_name(name)
    if parts is None:
        return []
    order = [p for p in preferred if p in PATTERN_PRIORS]
    order += sorted((p for p in PATTERNS if p not in order), key=lambda p: -PATTERN_PRIORS[p])
    seen: set[str] = set()
    out = []
    for pattern in order:
        local = render(pattern, parts)
        if local and local not in seen:
            seen.add(local)
            out.append(Candidate(f"{local}@{domain}", pattern))
    return out


def infer_pattern(local_part: str, known_names: list[str]) -> str | None:
    """Which pattern produced `local_part`?

    First try the names of people we know at the company (exact render match).
    Otherwise only unambiguous shapes are accepted: "x.yyy" -> f.last,
    "xxx.yyy" -> first.last, "xxx_yyy" -> first_last. A single token ("rahul")
    could be first, last or firstl, so it gives no pattern without a known name.
    """
    local = local_part.lower().split("+", 1)[0]
    for name in known_names:
        parts = split_name(name)
        if parts is None:
            continue
        for pattern in PATTERNS:
            if render(pattern, parts) == local:
                return pattern
    m = re.fullmatch(r"([a-z]+)([._])([a-z]+)", local)
    if not m:
        return None
    a, sep, b = m.groups()
    if sep == "_":
        return "first_last" if len(a) > 1 and len(b) > 1 else None
    if len(a) == 1 and len(b) > 1:
        return "f.last"
    if len(a) > 1 and len(b) > 1:
        return "first.last"
    return None
