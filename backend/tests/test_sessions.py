"""Session isolation: two browsers (X-Session-Id) never see each other's profile, matches or outreach."""

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, inspect, select, text

from app.config import Settings
from app.database import SessionLocal, init_db
from app.loader import load_all
from app.main import app
from app.models import Founder, Outreach, UserProfile

REPO_DATA = Path(__file__).resolve().parents[2] / "data"
FORM_A = {"name": "Asha Example", "city": "Pune", "skills": "Python, React", "interests": "fintech",
          "education": "Example University | B.Tech | Computer Science | 2024 - Present"}
FORM_B = {"name": "Bala Example", "city": "Surat", "skills": "Go", "interests": "climate"}


@pytest.fixture
def two():
    with SessionLocal() as db:
        db.execute(delete(Outreach))
        db.execute(delete(UserProfile))
        db.commit()
        load_all(db, REPO_DATA)
        db.commit()
        founder_ids = list(db.scalars(select(Founder.id).order_by(Founder.id)).all())
    with TestClient(app, headers={"X-Session-Id": str(uuid.uuid4())}) as a, \
            TestClient(app, headers={"X-Session-Id": str(uuid.uuid4())}) as b:
        yield a, b, founder_ids


def test_header_required_and_validated():
    with TestClient(app) as c:
        r = c.get("/api/matches")
        assert r.status_code == 400 and "X-Session-Id" in r.json()["detail"]
        assert c.get("/api/outreach", headers={"X-Session-Id": "bad id!"}).status_code == 400
        assert c.get("/api/outreach", headers={"X-Session-Id": "short"}).status_code == 400
        assert c.delete("/api/me").status_code == 400
        # global data and health need no session
        assert c.get("/api/health").json() == {"status": "ok"}


def test_profiles_are_isolated(two):
    a, b, _ = two
    assert a.post("/api/profile/manual", data=FORM_A).status_code == 200
    assert a.get("/api/profile").json()["name"]["value"] == "Asha Example"
    assert b.get("/api/profile").status_code == 404
    assert b.get("/api/matches").status_code == 409
    assert a.get("/api/matches").status_code == 200

    assert b.post("/api/profile/manual", data=FORM_B).status_code == 200
    assert a.get("/api/profile").json()["name"]["value"] == "Asha Example"
    assert b.get("/api/profile").json()["name"]["value"] == "Bala Example"


def test_matches_use_the_sessions_own_profile(two):
    a, b, _ = two
    a.post("/api/profile/manual", data=FORM_A)
    b.post("/api/profile/manual", data=FORM_B)
    snippets_a = {r["profile_snippet"] for m in a.get("/api/matches").json() for r in m["reasons"]}
    snippets_b = {r["profile_snippet"] for m in b.get("/api/matches").json() for r in m["reasons"]}
    assert "Pune" in snippets_a and "Surat" not in snippets_a and "Go" not in snippets_a
    assert "Surat" in snippets_b and "Pune" not in snippets_b


def test_outreach_is_isolated(two, monkeypatch):
    from app.routers import emails

    a, b, ids = two
    a.post("/api/profile/manual", data=FORM_A)
    b.post("/api/profile/manual", data=FORM_B)
    draft = a.post("/api/emails/generate", json={"founder_ids": ids[:2]}).json()[0]
    oid = draft["outreach_id"]
    assert len(a.get("/api/outreach").json()) == 2
    assert b.get("/api/outreach").json() == []
    # B cannot read, change, follow up or test-send A's rows
    assert b.patch("/api/outreach", json={"id": oid, "status": "replied"}).status_code == 404
    assert b.post("/api/emails/followup", json={"outreach_id": oid}).status_code == 404
    monkeypatch.setattr(emails, "get_settings", lambda: Settings(_env_file=None, smtp_host="smtp.test.invalid",
                                                                 my_email="me@example.com"))
    assert b.post("/api/emails/test-send", json={"outreach_id": oid}).status_code == 404
    assert next(o for o in a.get("/api/outreach").json() if o["id"] == oid)["status"] == "drafted"
    # the same founder drafted by B is a separate row
    b_draft = b.post("/api/emails/generate", json={"founder_ids": ids[:1]}).json()[0]
    assert b_draft["outreach_id"] != oid
    assert len(a.get("/api/outreach").json()) == 2


def test_outreach_rows_carry_names_for_the_tracker(two):
    a, _, ids = two
    a.post("/api/profile/manual", data=FORM_A)
    a.post("/api/emails/generate", json={"founder_ids": ids[:1]})
    row = a.get("/api/outreach").json()[0]
    assert row["founder_name"] and row["startup_name"] and row["startup_id"]


def test_delete_me_removes_only_that_session(two):
    a, b, ids = two
    a.post("/api/profile/manual", data=FORM_A)
    b.post("/api/profile/manual", data=FORM_B)
    a.post("/api/emails/generate", json={"founder_ids": ids[:3]})
    b.post("/api/emails/generate", json={"founder_ids": ids[:1]})
    r = a.delete("/api/me")
    assert r.status_code == 200 and r.json() == {"profiles": 1, "outreach": 3}
    assert a.get("/api/profile").status_code == 404
    assert a.get("/api/outreach").json() == []
    assert b.get("/api/profile").status_code == 200
    assert len(b.get("/api/outreach").json()) == 1
    assert a.get(f"/api/founders/{ids[0]}").status_code == 200  # founders are global
    assert a.delete("/api/me").json() == {"profiles": 0, "outreach": 0}


def test_put_profile_replaces_facts_and_fills_provenance(two):
    a, b, _ = two
    facts = a.post("/api/profile/manual", data=FORM_A).json()
    facts["skills"] = [s for s in facts["skills"] if s["name"] != "React"]
    facts["hometown"] = {"value": "Nashik", "source_snippet": None, "source": "manual"}
    facts["activities"] = [{"name": "Chess club"}]
    r = a.put("/api/profile", json=facts)
    assert r.status_code == 200, r.text
    saved = a.get("/api/profile").json()
    assert [s["name"] for s in saved["skills"]] == ["Python"]
    assert saved["hometown"]["source_snippet"] == "Nashik"
    assert saved["activities"][0] == {"name": "Chess club", "source_snippet": "Chess club", "source": "manual"}
    assert b.get("/api/profile").status_code == 404


def test_migration_adds_session_columns(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'old.db').as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users_profile (id INTEGER PRIMARY KEY, education TEXT, companies TEXT, "
                          "skills TEXT, interests TEXT, city VARCHAR(120), raw_text TEXT)"))
        conn.execute(text("INSERT INTO users_profile (id, city) VALUES (3, 'Pune')"))
    init_db(engine)
    insp = inspect(engine)
    assert "session_id" in {c["name"] for c in insp.get_columns("users_profile")}
    assert "session_id" in {c["name"] for c in insp.get_columns("outreach")}
    assert any(i["column_names"] == ["session_id"] for i in insp.get_indexes("users_profile"))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT id, session_id FROM users_profile")).one() == (3, None)
    engine.dispose()
