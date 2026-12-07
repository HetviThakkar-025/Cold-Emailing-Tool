"""Mini eval of matching and email drafting on synthetic profiles.

Usage (from backend/, or `python backend/eval/run_eval.py` from the repo root):
    python -m eval.run_eval                     # prints a table, writes data/eval_report.md
    python -m eval.run_eval --emails-per-profile 20

Loads data/*.csv into a throwaway SQLite file (your app.db is never touched) and, for
each profile in eval/profiles.json, checks:
  1. the top 5 matches include an expected sector or city
  2. every generated email verifies as faithful (no unsupported claims)
  3. no CGPA or phone-number patterns
  4. all emails are distinct
  5. every body is 90-130 words
No network access, no LLM.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

if __package__ in (None, ""):  # run as a file (python backend/eval/run_eval.py): make backend/ importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session, joinedload

from app.database import init_db
from app.loader import load_all
from app.models import Founder
from app.services import email_gen, matching
from app.services.cv_extract import contains_phone, facts_from_manual

BACKEND = Path(__file__).resolve().parents[1]
DATA_DIR = BACKEND.parent / "data"
PROFILES = Path(__file__).resolve().parent / "profiles.json"
REPORT = DATA_DIR / "eval_report.md"
TOP_K = 5


@dataclass
class ProfileResult:
    id: str
    top_hit: bool
    top_hit_detail: str
    top_connection: str
    emails: int = 0
    unfaithful: int = 0
    unsupported_items: list[str] = field(default_factory=list)
    cgpa_or_phone: int = 0
    duplicates: int = 0
    out_of_range: int = 0
    min_words: int = 0
    max_words: int = 0

    @property
    def passed(self) -> bool:
        return self.top_hit and not (self.unfaithful or self.cgpa_or_phone or self.duplicates or self.out_of_range)


def _expected_hit(m: matching.Match, expect: dict) -> str | None:
    sectors = {s.lower() for s in expect.get("sectors", [])}
    cities = {matching.canonical_city(c) for c in expect.get("cities", [])}
    if (m.startup.sector or "").lower() in sectors:
        return f"sector {m.startup.sector} ({m.startup.name})"
    for city in (matching.canonical_city(m.startup.city), matching.canonical_city(m.founder.city)):
        if city and city in cities:
            return f"city {city} ({m.startup.name})"
    return None


def evaluate(db: Session, profiles: list[dict], emails_per_profile: int) -> tuple[list[ProfileResult], int]:
    founders = list(db.scalars(select(Founder).options(joinedload(Founder.startup)).order_by(Founder.id)).unique())
    results: list[ProfileResult] = []
    all_bodies: list[str] = []
    for p in profiles:
        facts = facts_from_manual(**p["form"])
        ranked = matching.rank_founders(facts, founders)
        hits = [h for m in ranked[:TOP_K] if (h := _expected_hit(m, p["expect"]))]
        result = ProfileResult(
            id=p["id"],
            top_hit=bool(hits),
            top_hit_detail=hits[0] if hits else "none in top 5",
            top_connection=ranked[0].connection or "-",
        )
        bodies: list[str] = []
        counts: list[int] = []
        for m in ranked[:emails_per_profile]:
            draft = email_gen.generate(facts, m.founder, m.reasons)
            text = f"{draft.subject}\n{draft.body}"
            result.emails += 1
            if not draft.verification.faithful:
                result.unfaithful += 1
                result.unsupported_items += [f"{u.kind}: {u.text}" for u in draft.verification.unsupported]
            if email_gen.CGPA_RE.search(text) or contains_phone(text):
                result.cgpa_or_phone += 1
            counts.append(draft.word_count)
            if not email_gen.WORD_MIN <= draft.word_count <= email_gen.WORD_MAX:
                result.out_of_range += 1
            bodies.append(draft.body)
        result.duplicates = len(bodies) - len(set(bodies))
        result.min_words, result.max_words = (min(counts), max(counts)) if counts else (0, 0)
        all_bodies += bodies
        results.append(result)
    cross_duplicates = len(all_bodies) - len(set(all_bodies))
    return results, cross_duplicates


def render_table(results: list[ProfileResult]) -> list[str]:
    header = "| profile | top-5 sector/city | strongest connection | emails | unfaithful | CGPA/phone | duplicates | words (min-max) | out of range | result |"
    rows = [header, "|" + "---|" * 10]
    for r in results:
        rows.append(
            f"| {r.id} | {'pass' if r.top_hit else 'FAIL'}: {r.top_hit_detail} | {r.top_connection} | {r.emails} "
            f"| {r.unfaithful} | {r.cgpa_or_phone} | {r.duplicates} | {r.min_words}-{r.max_words} "
            f"| {r.out_of_range} | {'PASS' if r.passed else 'FAIL'} |"
        )
    return rows


def render_report(results: list[ProfileResult], cross_duplicates: int) -> str:
    emails = sum(r.emails for r in results)
    checks = [
        ("Top 5 contains an expected sector or city", sum(r.top_hit for r in results), len(results), "profiles"),
        ("Emails with zero unsupported claims", emails - sum(r.unfaithful for r in results), emails, "emails"),
        ("Emails with no CGPA or phone pattern", emails - sum(r.cgpa_or_phone for r in results), emails, "emails"),
        ("Emails distinct (no duplicate bodies across the run)", emails - cross_duplicates, emails, "emails"),
        (f"Word count within {email_gen.WORD_MIN}-{email_gen.WORD_MAX}", emails - sum(r.out_of_range for r in results),
         emails, "emails"),
    ]
    lines = [
        "# Eval report",
        "",
        "Generated by `python -m eval.run_eval` from `backend/eval/profiles.json` (10 synthetic profiles) "
        "against the seed data in `data/*.csv`. Deterministic: rerunning gives the same numbers.",
        "",
        "## Summary",
        "",
        "| check | passed | total |",
        "|---|---|---|",
    ]
    lines += [f"| {name} | {ok} | {total} {unit} |" for name, ok, total, unit in checks]
    lines += ["", f"Profiles passing every check: {sum(r.passed for r in results)} of {len(results)}.", "",
              "## Per profile", ""]
    lines += render_table(results)
    unsupported = [(r.id, item) for r in results for item in r.unsupported_items]
    lines += ["", "## Unsupported claims found", ""]
    lines += [f"- {pid}: {item}" for pid, item in unsupported] or ["None."]
    lines += [
        "",
        "## Notes",
        "",
        "- Checks 2-5 are measured on the top-ranked emails per profile; the verifier is the same one "
        "`POST /api/emails/check` uses, so a pass means it found nothing unsupported, not that a human reviewed the text.",
        "- The match weights are assumptions (see docs/matching.md); check 1 only shows that ranking surfaces "
        "an expected sector or city, not that the order is optimal.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--emails-per-profile", type=int, default=10)
    parser.add_argument("--profiles", type=Path, default=PROFILES)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args(argv)

    profiles = json.loads(args.profiles.read_text(encoding="utf-8"))["profiles"]
    with tempfile.TemporaryDirectory(prefix="proofr-eval-") as tmp:
        engine = create_engine(f"sqlite:///{(Path(tmp) / 'eval.db').as_posix()}")
        init_db(engine)
        with Session(engine) as db:
            load_all(db, args.data_dir)
            db.commit()
            results, cross_duplicates = evaluate(db, profiles, args.emails_per_profile)
        engine.dispose()

    for row in render_table(results):
        print(row)
    report = render_report(results, cross_duplicates)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")
    print(f"\nCross-profile duplicate emails: {cross_duplicates}")
    print(f"Report written to {args.report}")
    return 0 if all(r.passed for r in results) and cross_duplicates == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
