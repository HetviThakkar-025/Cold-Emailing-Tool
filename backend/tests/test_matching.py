"""Matching: each signal, school exclusion, the evidence rule, ranking and filters.

All people and companies here are made up, except the seed CSVs used by the API test.
"""

from pathlib import Path

import uuid

import pytest
from sqlalchemy import delete

from app.models import Founder, Startup
from app.schemas import EducationFact, ProfileFacts, ValueFact
from app.services import matching
from app.services.cv_extract import facts_from_manual

REPO_DATA = Path(__file__).resolve().parents[2] / "data"

_ids = iter(range(1, 10_000))


def make_startup(name="Acme", *, sector="AI/ML", city="Pune", description="Builds speech recognition for Indian languages.",
                 source_url="https://acme.example/about"):
    return Startup(id=next(_ids), name=name, domain=f"{name.lower()}.example", sector=sector, city=city,
                   description=description, source_url=source_url, stage="Seed")


def make_founder(startup, name="Test Founder", *, role="Co-Founder", education=None, past_companies=None, city=None,
                 source_url="https://acme.example/team", enrichment_source_url=None, enriched_fields=None):
    return Founder(id=next(_ids), name=name, startup=startup, role=role, education=education,
                   past_companies=past_companies, city=city, source_url=source_url,
                   enrichment_source_url=enrichment_source_url, enriched_fields=enriched_fields,
                   email_status="unknown", email_confidence=0.0)


def profile(**kw) -> ProfileFacts:
    base = dict(name="Mira Test", city="", skills="", interests="", projects="", education="", companies="")
    base.update(kw)
    return facts_from_manual(**base)


def reasons(facts, founder):
    domain = matching.DomainFit(facts, [founder.startup])
    return {r.type: r for r in matching.reasons_for(facts, founder, domain)}


# ---------------------------------------------------------------- same_city / hometown
def test_same_city_with_founder_city_uses_founder_source():
    f = make_founder(make_startup(city="Pune"), city="Ahmedabad")
    r = reasons(profile(city="Ahmedabad"), f)["same_city"]
    assert r.label == "Same city: Ahmedabad"
    assert r.founder_or_startup_field == "founder.city: Ahmedabad"
    assert r.source_url == f.source_url
    assert r.profile_snippet == "Ahmedabad"


def test_same_city_falls_back_to_startup_city_and_handles_aliases():
    s = make_startup(city="Bengaluru")
    r = reasons(profile(city="Bangalore"), make_founder(s))["same_city"]
    assert r.label == "Same city: Bengaluru"
    assert r.founder_or_startup_field == "startup.city: Bengaluru"
    assert r.source_url == s.source_url


def test_different_city_gives_no_reason():
    assert "same_city" not in reasons(profile(city="Surat"), make_founder(make_startup(city="Pune")))


def test_hometown_signal():
    r = reasons(profile(city="Pune", hometown="Surat"), make_founder(make_startup(city="Mumbai"), city="Surat"))
    assert r["hometown"].label == "Hometown: Surat"
    assert "same_city" not in r


# ---------------------------------------------------------------- same_college
@pytest.mark.parametrize("theirs", [
    "Indian Institute of Technology Delhi",
    "B.Tech, Electrical Engineering, IIT Delhi; M.S., Carnegie Mellon University",
    "I.I.T. Delhi",
    "Indian Institute of Technology, Delhi",
])
def test_same_college_normalises_iit_names(theirs):
    f = make_founder(make_startup(), education=theirs)
    r = reasons(profile(education="IIT Delhi | B.Tech | Computer Science | 2023 - Present"), f)
    assert r["same_college"].type == "same_college"
    assert r["same_college"].founder_or_startup_field == f"founder.education: {theirs}"
    assert r["same_college"].profile_snippet == "IIT Delhi | B.Tech | Computer Science | 2023 - Present"


@pytest.mark.parametrize("a,b,expected", [
    ("IIT Delhi", "Indian Institute of Technology Delhi", True),
    ("IIT Bombay", "Indian Institute of Technology Bombay", True),
    ("IIT Bombay", "IIT Mumbai", True),
    ("IIT BHU", "IIT (BHU) Varanasi", True),
    ("IIT Delhi", "IIT Bombay", False),
    ("Indian Institute of Technology", "IIT Delhi", False),  # too generic to prefix-match
    ("IIM Calcutta", "IIT Delhi", False),
    ("NIT Trichy", "National Institute of Technology Trichy", True),
])
def test_institutions_match(a, b, expected):
    assert matching.institutions_match(a, b) is expected


def test_school_entries_are_ignored():
    # The profile's only Delhi entry is Class XII; a founder from that school must not match.
    facts = profile(education="Delhi Public School | Class XII | Science | 2021\n"
                              "Some State University | B.E. | Mechanical | 2021 - Present")
    f = make_founder(make_startup(), education="Delhi Public School")
    assert "same_college" not in reasons(facts, f)


@pytest.mark.parametrize("degree,inst", [
    ("HSC", "Navrachana Vidyalaya"),
    ("SSC", "Some High School"),
    ("Class X", "Kendriya Vidyalaya"),
    ("12th", "St. Mary's"),
    (None, "Kendriya Vidyalaya No. 2"),
])
def test_is_school_level(degree, inst):
    assert matching.is_school_level(EducationFact(institution=inst, degree=degree))


def test_college_named_school_of_is_not_school_level():
    assert not matching.is_school_level(EducationFact(institution="School of Engineering, Example University",
                                                       degree="B.Tech"))


def test_founder_without_education_never_matches_college():
    f = make_founder(make_startup(), education="")
    assert "same_college" not in reasons(profile(education="IIT Delhi | B.Tech | CS | 2025"), f)


def test_enriched_education_cites_enrichment_page():
    f = make_founder(make_startup(), education="IIT Delhi", enrichment_source_url="https://news.example/profile",
                     enriched_fields="education")
    r = reasons(profile(education="IIT Delhi | B.Tech | CS | 2025"), f)["same_college"]
    assert r.source_url == "https://news.example/profile"


# ---------------------------------------------------------------- past_company
def test_past_company_ignores_legal_suffixes_and_case():
    f = make_founder(make_startup(), past_companies="ZOMATO; Example Labs")
    r = reasons(profile(companies="Zomato Pvt Ltd | Backend Intern"), f)["past_company"]
    assert r.label == "Both worked at ZOMATO"
    assert r.profile_snippet == "Zomato Pvt Ltd | Backend Intern"
    assert r.founder_or_startup_field == "founder.past_companies: ZOMATO; Example Labs"


def test_past_company_no_partial_match():
    f = make_founder(make_startup(), past_companies="Tata 1MG")
    assert "past_company" not in reasons(profile(companies="Tata Steel | Intern"), f)


# ---------------------------------------------------------------- domain_fit
def test_domain_fit_reports_overlapping_terms_and_snippets():
    s = make_startup(description="Voice AI agents with speech recognition for call centres.")
    other = make_startup("Ledger", sector="Fintech", description="Payments reconciliation for small shops.")
    facts = profile(skills="Python", projects="Call Bot | speech recognition, Python")
    domain = matching.DomainFit(facts, [s, other])
    r = domain.reason(s)
    assert r is not None
    assert "speech recognition" in r.terms
    assert r.profile_snippet == "Call Bot | speech recognition, Python"
    assert r.founder_or_startup_field.startswith("startup.description: Voice AI agents")
    assert 0 < r.points <= matching.SIGNAL_WEIGHTS["domain_fit"]
    assert domain.reason(other) is None  # no shared vocabulary


def test_domain_fit_needs_profile_text():
    s = make_startup()
    assert matching.DomainFit(profile(), [s]).reason(s) is None


# ---------------------------------------------------------------- sector_interest / role_fit
@pytest.mark.parametrize("interest,sector", [
    ("Machine Learning", "AI/ML"),
    ("AI", "AI/ML"),
    ("fintech", "Fintech"),
    ("Climate", "Climate Tech"),
    ("open source", "Developer Tools"),
    ("SaaS products", "B2B SaaS"),
])
def test_sector_interest(interest, sector):
    r = reasons(profile(interests=interest), make_founder(make_startup(sector=sector, description="")))
    assert r["sector_interest"].label == f"Interested in {sector}"
    assert r["sector_interest"].profile_snippet == interest


def test_sector_interest_whole_words_only():
    # "rain" must not match "training", "ai" must not match "chair"
    r = reasons(profile(interests="chairs"), make_founder(make_startup(sector="AI/ML", description="")))
    assert "sector_interest" not in r


def test_role_fit_for_technical_founder_needs_a_tech_skill():
    s = make_startup(description="")
    cto = make_founder(s, role="Co-Founder & CTO")
    ceo = make_founder(s, role="Founder & CEO")
    assert reasons(profile(skills="Python"), cto)["role_fit"].profile_snippet == "Python"
    assert "role_fit" not in reasons(profile(skills="Python"), ceo)
    assert "role_fit" not in reasons(profile(skills="Public speaking"), cto)  # no technical evidence


# ---------------------------------------------------------------- evidence rule
def test_reason_without_profile_snippet_is_dropped():
    facts = ProfileFacts(city=ValueFact(value="Pune", source_snippet=None))
    assert "same_city" not in reasons(facts, make_founder(make_startup(city="Pune")))


def test_reason_without_source_url_is_dropped():
    s = make_startup(city="Pune", source_url="")
    assert "same_city" not in reasons(profile(city="Pune"), make_founder(s))


def test_every_reason_has_full_evidence():
    s = make_startup(city="Pune", sector="AI/ML")
    f = make_founder(s, role="CTO", education="IIT Delhi", past_companies="Zomato", city="Pune")
    facts = profile(city="Pune", education="IIT Delhi | B.Tech | CS | 2025", companies="Zomato | Intern",
                    skills="Python, speech recognition", interests="AI")
    found = matching.reasons_for(facts, f, matching.DomainFit(facts, [s]))
    assert {r.type for r in found} == {"same_city", "same_college", "past_company", "domain_fit",
                                       "sector_interest", "role_fit"}
    for r in found:
        assert r.profile_snippet and r.founder_or_startup_field and r.source_url and r.label
        assert "similar background" not in r.label.lower()


# ---------------------------------------------------------------- ranking
def test_ranking_order_and_connection():
    s1 = make_startup("Alpha", city="Pune")
    s2 = make_startup("Beta", city="Surat", sector="Fintech", description="Payments.")
    strong = make_founder(s1, "Strong Match", education="IIT Delhi", city="Pune")
    medium = make_founder(s1, "City Only")
    weak = make_founder(s2, "No Link")
    facts = profile(city="Pune", education="IIT Delhi | B.Tech | CS | 2025")
    ranked = matching.rank_founders(facts, [weak, medium, strong])
    assert [m.founder.name for m in ranked] == ["Strong Match", "City Only", "No Link"]
    assert [m.rank for m in ranked] == [1, 2, 3]
    assert ranked[0].score == 45 and ranked[0].connection.startswith("Same college")
    assert ranked[1].connection == "Same city: Pune"
    assert ranked[2].score == 0 and ranked[2].connection is None and ranked[2].reasons == []


def test_scores_are_capped_at_100():
    s = make_startup(city="Pune", sector="AI/ML", description="speech recognition python")
    f = make_founder(s, role="CTO", education="IIT Delhi", past_companies="Zomato", city="Pune")
    facts = profile(city="Pune", hometown="Pune", education="IIT Delhi | B.Tech | CS | 2025",
                    companies="Zomato | Intern", skills="Python, speech recognition", interests="AI")
    assert matching.rank_founders(facts, [f])[0].score == 100


# ---------------------------------------------------------------- filters
def test_filters():
    a = make_founder(make_startup("Alpha", city="Bengaluru", sector="AI/ML"), "Ann One")
    b = make_founder(make_startup("Beta", city="Surat", sector="Fintech"), "Bob Two", city="Bengaluru")
    b.email_status = "verified"
    c = make_founder(make_startup("Gamma", city="Pune", sector="Fintech"), "Cat Three")
    ranked = matching.rank_founders(profile(), [a, b, c])
    names = lambda ms: sorted(m.founder.name for m in ms)  # noqa: E731
    assert names(matching.filter_matches(ranked, sector="fintech")) == ["Bob Two", "Cat Three"]
    assert names(matching.filter_matches(ranked, city="Bangalore")) == ["Ann One", "Bob Two"]
    assert names(matching.filter_matches(ranked, status="verified")) == ["Bob Two"]
    assert names(matching.filter_matches(ranked, q="gamma")) == ["Cat Three"]
    assert names(matching.filter_matches(ranked, q="ann")) == ["Ann One"]
    assert names(matching.filter_matches(ranked, sector="Fintech", city="Pune")) == ["Cat Three"]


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
            session.execute(delete(UserProfile))
            session.commit()
            load_all(session, REPO_DATA)
            session.commit()
        yield c


def test_matches_requires_profile(client):
    r = client.get("/api/matches")
    assert r.status_code == 409
    assert "profile" in r.json()["detail"].lower()


def test_matches_api_ranks_with_evidence_and_filters(client):
    form = {"name": "Mira Test", "city": "Ahmedabad", "skills": "Python, Computer Vision",
            "interests": "AI", "education": "IIT Delhi | B.Tech | CS | 2024 - Present"}
    assert client.post("/api/profile/manual", data=form).status_code == 200
    body = client.get("/api/matches").json()
    assert len(body) == 55
    assert [m["rank"] for m in body] == list(range(1, 56))
    assert all(body[i]["score"] >= body[i + 1]["score"] for i in range(54))
    top = body[0]
    assert top["connection"] == top["reasons"][0]["label"]
    for m in body:
        for r in m["reasons"]:
            assert r["profile_snippet"] and r["founder_or_startup_field"] and r["source_url"]
    assert {"email_status", "email_confidence", "source_kind"} <= set(top["founder"])
    assert "source_kind" in top["startup"]

    ahmedabad = client.get("/api/matches", params={"city": "Ahmedabad"}).json()
    assert ahmedabad and all("Ahmedabad" in (m["startup"]["city"], m["founder"]["city"]) for m in ahmedabad)
    assert all(any(r["type"] == "same_city" for r in m["reasons"]) for m in ahmedabad)
    fintech = client.get("/api/matches", params={"sector": "Fintech"}).json()
    assert fintech and all(m["startup"]["sector"] == "Fintech" for m in fintech)
    found = client.get("/api/matches", params={"q": "sarvam"}).json()
    assert {m["startup"]["name"] for m in found} == {"Sarvam AI"}
    assert client.get("/api/matches", params={"status": "bogus"}).status_code == 422


def test_display_term_casing():
    from app.services.matching import display_term
    assert [display_term(t) for t in ("ci cd", "llms", "ai", "saas", "speech recognition")] == [
        "CI/CD", "LLMs", "AI", "SaaS", "speech recognition"]
