"""Email status rules.

verified  - this exact founder address is printed on a public page of the company.
likely    - MX ok AND the address pattern was inferred from >= 1 personal address
            seen on that domain.
unknown   - MX ok but no pattern evidence: ranked guesses with low confidence,
            the top one flagged `is_guess`. Also used when MX is missing/failed
            (confidence 0, no candidates: the domain cannot receive mail).
catch_all - never set here; only the SMTP module (smtp_check.py) may set it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .candidates import PATTERN_PRIORS, candidates_for, infer_pattern
from .crawl import Sighting

VERIFIED_CONFIDENCE = 0.95
GUESS_SCALE = 0.5  # unknown: confidence = prior * 0.5  -> top guess ~0.16
OTHER_CANDIDATE_CAP = 0.1


@dataclass
class DomainEvidence:
    domain: str
    mx_ok: bool | None
    mx_error: str | None = None
    personal: dict[str, str] = field(default_factory=dict)  # address -> page URL
    pattern_support: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # pattern -> [(addr, url)]

    def ranked_patterns(self) -> list[str]:
        return sorted(self.pattern_support, key=lambda p: (-len(self.pattern_support[p]), -PATTERN_PRIORS[p]))


@dataclass
class EmailDecision:
    status: str
    email: str | None
    confidence: float
    method: str
    evidence_url: str | None = None
    candidates: list[dict] = field(default_factory=list)


def build_evidence(
    domain: str, mx_ok: bool | None, sightings: list[Sighting], known_names: list[str], mx_error: str | None = None
) -> DomainEvidence:
    evidence = DomainEvidence(domain=domain, mx_ok=mx_ok, mx_error=mx_error)
    for s in sightings:
        if s.kind != "personal" or s.address in evidence.personal:
            continue
        evidence.personal[s.address] = s.page_url
        pattern = infer_pattern(s.address.split("@", 1)[0], known_names)
        if pattern:
            evidence.pattern_support.setdefault(pattern, []).append((s.address, s.page_url))
    return evidence


def _entry(address: str, pattern: str, rank: int, confidence: float, *, guess: bool = False, evidence=None) -> dict:
    return {
        "address": address,
        "pattern": pattern,
        "rank": rank,
        "confidence": round(confidence, 2),
        "is_guess": guess,
        "smtp": None,
        "evidence": evidence or [],
    }


def decide(founder_name: str, evidence: DomainEvidence) -> EmailDecision:
    ranked_patterns = evidence.ranked_patterns()
    cands = candidates_for(founder_name, evidence.domain, preferred=ranked_patterns)
    if not cands:
        return EmailDecision("unknown", None, 0.0, "name could not be parsed into a pattern")

    # verified: the exact address is printed on the company's own site
    for cand in cands:
        url = evidence.personal.get(cand.address)
        if url:
            others = [c for c in cands if c.address != cand.address]
            entries = [_entry(cand.address, cand.pattern, 1, VERIFIED_CONFIDENCE, evidence=[{"address": cand.address, "url": url}])]
            entries += [_entry(c.address, c.pattern, i + 2, 0.0) for i, c in enumerate(others)]
            return EmailDecision("verified", cand.address, VERIFIED_CONFIDENCE, "found on company page", url, entries)

    if not evidence.mx_ok:
        reason = evidence.mx_error or ("MX lookup not run" if evidence.mx_ok is None else "no MX records")
        return EmailDecision("unknown", None, 0.0, f"no mail server: {reason}")

    if ranked_patterns:
        top = ranked_patterns[0]
        support = len(evidence.pattern_support[top])
        total = sum(len(v) for v in evidence.pattern_support.values())
        confidence = min(0.8, 0.5 + 0.1 * support) * (support / total)
        best = next((c for c in cands if c.pattern == top), None)
        if best is not None:
            proof = [{"address": a, "url": u} for a, u in evidence.pattern_support[top]]
            entries = [_entry(best.address, best.pattern, 1, confidence, evidence=proof)]
            entries += [
                _entry(c.address, c.pattern, i + 2, min(OTHER_CANDIDATE_CAP, PATTERN_PRIORS[c.pattern] * 0.3))
                for i, c in enumerate(x for x in cands if x is not best)
            ]
            method = f"pattern '{top}' inferred from {support} personal address(es) on {evidence.domain}"
            if total > support:
                method += f" ({total - support} conflicting)"
            return EmailDecision("likely", best.address, round(confidence, 2), method, proof[0]["url"], entries)
        # The inferred pattern needs a surname this founder lacks: fall through to guesses.

    entries = [
        _entry(c.address, c.pattern, i + 1, PATTERN_PRIORS[c.pattern] * GUESS_SCALE, guess=(i == 0))
        for i, c in enumerate(cands)
    ]
    return EmailDecision(
        "unknown", None, entries[0]["confidence"],
        "guess: no pattern evidence on domain (ranked by assumed priors)", None, entries,
    )

