"""Email engine: structure, hard rules, variation, claims, the verifier and the endpoints.

Every person, link and project here is made up.
"""

import re
import smtplib
from datetime import timedelta
from pathlib import Path

import uuid

import pytest
from sqlalchemy import create_engine, delete, inspect, select, text

from app.models import Founder, Outreach, Startup
from app.schemas import EducationFact, ProfileFacts, SkillFact, ValueFact
from app.services import email_gen, matching
from app.services.cv_extract import facts_from_manual

REPO_DATA = Path(__file__).resolve().parents[2] / "data"
_ids = iter(range(1, 100_000))

FULL_PROFILE = dict(
    name="Mira Test",
    city="Pune",
    hometown="Surat",
    education="Example Institute of Technology | B.Tech | Computer Science | 2023 - Present\n"
              "Sunrise School | Class XII | Science | 2023",
    companies="Ledgerly | Backend Intern",
    skills="Python, FastAPI, React, PostgreSQL, Docker",
    interests="AI, climate",
    projects="Call Assistant | Python, speech recognition\nExpense Tracker | React, PostgreSQL",
    github_url="https://github.com/mira-example",
    linkedin_url="https://www.linkedin.com/in/mira-example",
)


def profile(**kw) -> ProfileFacts:
    return facts_from_manual(**{**FULL_PROFILE, **kw})


def make_founder(*, name="Kiran Founder", role="Co-Founder & CTO", city="Pune", education=None,
                 past_companies=None, sector="AI/ML", startup_city="Pune", startup_name="Acme Voice",
                 description="Builds speech recognition and voice agents for Indian languages.", fid=None):
    s = Startup(id=next(_ids), name=startup_name, domain="acme.example", sector=sector, city=startup_city,
                description=description, stage="Seed", source_url="https://acme.example/about")
    return Founder(id=fid or next(_ids), name=name, startup=s, role=role, city=city, education=education,
                   past_companies=past_companies, source_url="https://acme.example/team",
                   email_status="unknown", email_confidence=0.0)


def draft_for(founder, facts=None):
    facts = facts or profile()
    reasons = matching.rank_founders(facts, [founder])[0].reasons
    return email_gen.generate(facts, founder, reasons), reasons


def paragraphs(body):
    return body.split("\n\n")


# ---------------------------------------------------------------- structure
def test_structure_in_order():
    founder = make_founder()
    draft, reasons = draft_for(founder)
    parts = paragraphs(draft.body)
    assert re.fullmatch(r"(Hi|Hello|Dear) Kiran,", parts[0])
    intro = parts[1].split(". ")[0]
    for piece in ("Mira Test", "B.Tech in Computer Science", "Example Institute of Technology"):
        assert piece in intro
    hook_claims = [c for c in draft.claims if c.fact_type == f"profile.{reasons[0].type}"]
    assert hook_claims and hook_claims[0].sentence in parts[1]
    # proof: the project with the best tech overlap (speech recognition) is named
    assert "Call Assistant" in parts[2]
    assert "speech recognition" in parts[2]
    assert parts[3].count("?") == 1 and "15" in parts[3]
    assert parts[4].splitlines() == [parts[4].splitlines()[0], "Mira Test", "https://github.com/mira-example",
                                     "https://www.linkedin.com/in/mira-example"]
    assert draft.body.count("?") == 1  # a single ask


def test_proof_prefers_best_overlap():
    founder = make_founder(sector="Fintech", description="Builds expense dashboards with React and PostgreSQL.")
    draft, _ = draft_for(founder)
    assert "Expense Tracker" in paragraphs(draft.body)[2]


def test_proof_falls_back_to_internship():
    founder = make_founder()
    draft, _ = draft_for(founder, profile(projects=""))
    assert "Ledgerly" in paragraphs(draft.body)[2] and "Backend Intern" in paragraphs(draft.body)[2]


def test_no_graduation_year_when_end_year_null():
    founder = make_founder()
    facts = profile()
    assert facts.education[0].end_year is None
    draft, _ = draft_for(founder, facts)
    assert "2023" not in draft.body and not re.search(r"\b20\d\d\b", draft.body)


def test_never_mentions_a_year_even_when_known():
    draft, _ = draft_for(make_founder(), profile(education="Example University | B.E. | Mechanical | 2019 - 2023"))
    assert not re.search(r"\b(19|20)\d\d\b", draft.body)
    assert "finished" in draft.body or "did my" in draft.body or "completed" in draft.body


def test_school_entry_never_used_for_intro():
    draft, _ = draft_for(make_founder(), profile(education="Sunrise School | Class XII | Science | 2023"))
    assert "Sunrise School" not in draft.body and "Class XII" not in draft.body


def test_word_count_within_range():
    for i in range(30):
        founder = make_founder(fid=1000 + i, startup_name=f"Team {i}", city=None, startup_city="Delhi")
        draft, _ = draft_for(founder)
        assert email_gen.WORD_MIN <= draft.word_count <= email_gen.WORD_MAX, draft.body


def test_missing_name_is_an_error():
    facts = profile()
    facts.name = None
    with pytest.raises(ValueError):
        email_gen.generate(facts, make_founder(), [])


# ---------------------------------------------------------------- hard rules
def test_never_includes_cgpa_or_phone_even_if_snippets_do():
    facts = profile()
    facts.education[0].source_snippet = "Example Institute of Technology, B.Tech CSE, CGPA 9.1/10"
    facts.skills.append(SkillFact(name="Go", category="language", source_snippet="Phone: +91 98765 43210, Go"))
    draft, _ = draft_for(make_founder(), facts)
    assert not email_gen.CGPA_RE.search(draft.body) and "9.1" not in draft.body
    assert "98765" not in draft.body
    assert draft.verification.faithful


def test_no_product_claims_or_cliches_in_any_variant():
    for i in range(60):
        draft, _ = draft_for(make_founder(fid=5000 + i))
        lowered = draft.body.lower()
        assert not email_gen.PRODUCT_CLAIM_RE.search(draft.body), draft.body
        assert not any(re.search(rf"\b{re.escape(c)}\b", lowered) for c in email_gen.CLICHES), draft.body


def test_startup_statements_come_from_stored_fields():
    founder = make_founder()
    draft, _ = draft_for(founder)
    stored = {"name": founder.startup.name, "sector": founder.startup.sector, "city": founder.startup.city,
              "description": founder.startup.description}
    for c in draft.claims:
        if c.fact_type.startswith("startup."):
            column = c.fact_type.split(".", 1)[1]
            if column == "description":  # a short noun phrase taken from the stored description
                assert c.fact_ref.lower() in stored[column].lower()
            else:
                assert c.fact_ref == stored[column]
            assert c.source == f"startup.{column}: {stored[column]}"
            assert c.source_url == founder.startup.source_url


def test_description_is_a_short_phrase_not_the_pasted_description():
    founder = make_founder(city=None, startup_city="Delhi", sector="Fintech")
    draft, _ = draft_for(founder)
    assert "speech recognition and voice agents for Indian languages" in draft.body
    assert "Builds speech recognition and voice agents for Indian languages." not in draft.body


# ---------------------------------------------------------------- claims
def test_every_claim_has_a_source():
    facts = profile()
    snippets = {e.source_snippet for e in facts.education} | {p.source_snippet for p in facts.projects} \
        | {c.source_snippet for c in facts.companies} | {s.source_snippet for s in facts.skills} \
        | {facts.name.source_snippet, facts.city.source_snippet, facts.hometown.source_snippet} \
        | {i.source_snippet for i in facts.interests} | {facts.github_url.source_snippet, facts.linkedin_url.source_snippet}
    draft, _ = draft_for(make_founder(), facts)
    assert draft.claims
    for c in draft.claims:
        assert c.source
        if c.fact_type.startswith("profile."):
            assert c.source in snippets, c
        else:
            assert c.source_url and c.source.startswith(("founder.", "startup."))
    types = {c.fact_type for c in draft.claims}
    assert {"profile.name", "profile.education", "profile.project", "founder.name", "startup.name"} <= types


# ---------------------------------------------------------------- variation
def test_same_founder_gives_identical_draft():
    a, _ = draft_for(make_founder(fid=42))
    b, _ = draft_for(make_founder(fid=42))
    assert (a.subject, a.body) == (b.subject, b.body)


def test_drafts_vary_across_founders():
    bodies = {draft_for(make_founder(fid=7000 + i))[0].body for i in range(12)}
    assert len(bodies) == 12
    greetings = {b.split(" ", 1)[0] for b in bodies}
    assert len(greetings) >= 2
    intros = {paragraphs(b)[1].split(". ")[0] for b in bodies}
    assert len(intros) >= 2


def test_variant_is_stable_hash():
    assert email_gen._variant(17, "hook") == email_gen._variant(17, "hook")
    assert {email_gen._variant(i, "hook") for i in range(50)} == {0, 1, 2}


# ---------------------------------------------------------------- verifier
def verify(text, founder=None, facts=None):
    founder = founder or make_founder()
    return email_gen.check(text, facts or profile(), founder)


def kinds(result):
    return {(u.text, u.kind) for u in result.unsupported}


def test_generated_drafts_verify_clean():
    founder = make_founder()
    draft, _ = draft_for(founder)
    assert verify(f"{draft.subject}\n{draft.body}", founder).faithful


def test_verifier_catches_injected_company_and_number():
    founder = make_founder()
    draft, _ = draft_for(founder)
    edited = draft.body.replace("Thanks for reading.", "") + "\nI also interned at Google for 6 months."
    result = verify(edited, founder)
    assert not result.faithful
    assert ("Google", "name") in kinds(result)
    assert ("6", "number") in kinds(result)
    assert all(u.sentence for u in result.unsupported)
    google = next(u for u in result.unsupported if u.text == "Google")
    assert google.sentence == "I also interned at Google for 6 months."


def test_verifier_catches_cgpa():
    result = verify("Hi Kiran, my CGPA is 9.4 and I study at Example Institute of Technology.")
    assert {"cgpa", "number"} <= {u.kind for u in result.unsupported}
    assert not verify("I have a strong GPA.").faithful


def test_verifier_catches_phone_product_use_and_cliches():
    assert "phone" in {u.kind for u in verify("Call me on +91 98765 43210.").unsupported}
    assert "product_claim" in {u.kind for u in verify("I've been using Acme Voice for months.").unsupported}
    assert "product_claim" in {u.kind for u in verify("As a long-time user of Acme Voice, I know it well.").unsupported}
    assert "product_claim" in {u.kind for u in verify("I tried your app last week.").unsupported}
    assert verify("I used FastAPI at Ledgerly.").faithful  # using a tool is not a product claim
    assert "cliche" in {u.kind for u in verify("I'm a huge fan of your revolutionary work.").unsupported}


def test_verifier_catches_unknown_skill_city_institution_and_link():
    result = verify("I deploy with Kubernetes, moved to Mumbai, studied at IIT Bombay, see https://evil.example/x")
    found = kinds(result)
    assert ("Kubernetes", "skill") in found
    assert ("Mumbai", "city") in found
    assert ("IIT", "name") in found or ("Bombay", "name") in found
    assert any(k == "url" for _, k in found)


def test_verifier_allows_profile_and_founder_facts_and_plain_edits():
    founder = make_founder(education="Example Institute of Technology", past_companies="Ledgerly")
    text = ("Hi Kiran,\n\nLooking forward to hearing from you. I used FastAPI and Docker at Ledgerly, "
            "and I'm in Pune. Acme Voice is in AI/ML. Thanks!\n\nBest,\nMira Test\nhttps://github.com/mira-example")
    result = verify(text, founder)
    assert result.faithful, result.unsupported


def test_verifier_does_not_trust_raw_snippets():
    facts = profile()
    facts.education[0].source_snippet = "Example Institute of Technology, CGPA 9.1"
    assert "9.1" in {u.text for u in verify("My score was 9.1.", facts=facts).unsupported}


# ---------------------------------------------------------------- follow-up
def test_followup_is_short_and_faithful():
    founder = make_founder()
    facts = profile()
    reasons = matching.rank_founders(facts, [founder])[0].reasons
    draft = email_gen.generate_followup(facts, founder, reasons, "Engineering internship at Acme Voice?")
    assert draft.subject == "Re: Engineering internship at Acme Voice?"
    assert draft.verification.faithful
    assert email_gen.word_count(draft.body) < 80
    assert "Kiran" in draft.body and "Acme Voice" in draft.body
    again = email_gen.generate_followup(facts, founder, reasons, draft.subject)
    assert again.subject == draft.subject  # no "Re: Re:"


# ---------------------------------------------------------------- API
@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.database import SessionLocal
    from app.loader import load_all
    from app.main import app
    from app.models import UserProfile

    with TestClient(app, headers={"X-Session-Id": str(uuid.uuid4())}) as c:
        with SessionLocal() as session:
            session.execute(delete(Outreach))
            session.execute(delete(UserProfile))
            session.commit()
            load_all(session, REPO_DATA)
            session.commit()
            ids = list(session.scalars(select(Founder.id).order_by(Founder.id)).all())
        yield c, ids


def save_profile(c):
    form = {k: v for k, v in FULL_PROFILE.items()}
    assert c.post("/api/profile/manual", data=form).status_code == 200


def test_generate_requires_profile(client):
    c, ids = client
    assert c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).status_code == 409


def test_generate_saves_drafts_with_claims(client):
    c, ids = client
    save_profile(c)
    r = c.post("/api/emails/generate", json={"founder_ids": ids[:3]})
    assert r.status_code == 200, r.text
    drafts = r.json()
    assert [d["founder_id"] for d in drafts] == ids[:3]
    for d in drafts:
        assert d["faithful"] is True and d["unsupported"] == []
        assert d["claims"] and all(cl["source"] for cl in d["claims"])
        assert email_gen.WORD_MIN <= d["word_count"] <= email_gen.WORD_MAX
        assert {"to_email", "email_status", "email_confidence"} <= set(d)
        chips = d["facts_used"]
        assert chips and all({"label", "value", "source"} <= set(f) for f in chips)
        assert len({(f["label"], f["value"].lower()) for f in chips}) == len(chips)
        assert "Mira Test" not in {f["value"] for f in chips}
    outreach = c.get("/api/outreach").json()
    assert sorted(o["id"] for o in outreach) == sorted(d["outreach_id"] for d in drafts)
    assert {o["status"] for o in outreach} == {"drafted"}
    # regenerating replaces the unsent draft
    again = c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()
    assert again[0]["outreach_id"] == drafts[0]["outreach_id"]
    assert len(c.get("/api/outreach").json()) == 3


def test_generate_unknown_founder_is_404(client):
    c, _ = client
    save_profile(c)
    r = c.post("/api/emails/generate", json={"founder_ids": [999999]})
    assert r.status_code == 404 and "999999" in r.json()["detail"]
    assert c.post("/api/emails/generate", json={"founder_ids": []}).status_code == 422


def test_check_endpoint_warns_but_never_blocks(client):
    c, ids = client
    save_profile(c)
    draft = c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()[0]
    clean = c.post("/api/emails/check", json={"text": draft["email_body"], "founder_id": ids[0]}).json()
    assert clean["faithful"] is True and clean["warnings"] == []
    edited = draft["email_body"] + "\nMy CGPA is 9.3 and I worked at Initech."
    r = c.post("/api/emails/check", json={"text": edited, "founder_id": ids[0]})
    assert r.status_code == 200
    body = r.json()
    assert body["faithful"] is False
    assert {"cgpa", "number", "name"} <= {u["kind"] for u in body["unsupported"]}
    assert any("Initech" in w for w in body["warnings"])
    timed = c.post("/api/emails/check", json={"text": draft["email_body"] + "\nI shipped it last month.",
                                              "founder_id": ids[0]}).json()
    assert "time" in {u["kind"] for u in timed["unsupported"]}
    assert any("time word" in w for w in timed["warnings"])
    # the edited text can still be saved
    patched = c.patch("/api/outreach", json={"id": draft["outreach_id"], "email_body": edited})
    assert patched.status_code == 200


def test_followup_endpoint_and_due_date(client):
    c, ids = client
    save_profile(c)
    draft = c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()[0]
    o = c.patch("/api/outreach", json={"id": draft["outreach_id"], "status": "contacted"}).json()
    assert o["sent_at"] and o["follow_up_due"]
    from datetime import datetime

    sent, due = datetime.fromisoformat(o["sent_at"]), datetime.fromisoformat(o["follow_up_due"])
    assert due - sent == timedelta(days=5)
    assert sent.utcoffset() == timedelta(0)  # serialised with an explicit UTC offset
    # moving status again keeps the original send date
    c.patch("/api/outreach", json={"id": draft["outreach_id"], "status": "no_reply"})
    o2 = c.patch("/api/outreach", json={"id": draft["outreach_id"], "status": "contacted"}).json()
    assert o2["sent_at"] == o["sent_at"]

    f = c.post("/api/emails/followup", json={"outreach_id": draft["outreach_id"]})
    assert f.status_code == 200, f.text
    fb = f.json()
    assert fb["faithful"] and fb["followup_subject"].startswith("Re: ")
    assert fb["follow_up_due"] is not None
    stored = next(x for x in c.get("/api/outreach").json() if x["id"] == draft["outreach_id"])
    assert stored["followup_body"] == fb["followup_body"]
    assert c.post("/api/emails/followup", json={"outreach_id": 999999}).status_code == 404


def test_test_send_without_smtp_reports_not_configured(client, monkeypatch):
    from app.config import Settings
    from app.routers import emails

    c, ids = client
    save_profile(c)
    monkeypatch.setattr(emails, "get_settings", lambda: Settings(_env_file=None, smtp_host="", my_email=""))
    draft = c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()[0]
    r = c.post("/api/emails/test-send", json={"outreach_id": draft["outreach_id"]})
    assert r.status_code == 503 and "SMTP not configured" in r.json()["detail"]


def test_test_send_goes_only_to_my_email_with_footer(client, monkeypatch):
    from app.config import Settings
    from app.routers import emails

    c, ids = client
    save_profile(c)
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(emails, "get_settings", lambda: Settings(
        _env_file=None, smtp_host="smtp.test.invalid", my_email="me@example.com", smtp_use_tls=False))
    draft = c.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()[0]
    r = c.post("/api/emails/test-send", json={"outreach_id": draft["outreach_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["sent_to"] == "me@example.com"
    assert len(sent) == 1 and sent[0]["To"] == "me@example.com"
    content = sent[0].get_content()
    assert "Intended recipient: " in content
    assert draft["email_status"] in content
    assert r.json()["intended_recipient"] in content


# ---------------------------------------------------------------- migration
def test_migration_adds_follow_up_columns(tmp_path):
    from app.database import init_db

    engine = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE outreach (id INTEGER PRIMARY KEY, founder_id INTEGER, email_subject VARCHAR(300),"
                          " email_body TEXT, status VARCHAR(20), notes TEXT, updated_at DATETIME)"))
        conn.execute(text("INSERT INTO outreach (id, founder_id, email_subject, email_body, status, notes)"
                          " VALUES (7, 1, 's', 'b', 'drafted', '')"))
    init_db(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("outreach")}
    assert {"sent_at", "follow_up_due", "followup_subject", "followup_body"} <= cols
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id FROM outreach")).scalar() == 7
    engine.dispose()
