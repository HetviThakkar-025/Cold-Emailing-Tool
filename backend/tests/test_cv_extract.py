import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.cv_extract import (
    ScannedPdfError,
    extract_profile,
    extract_text,
    facts_from_manual,
    match_skills,
    parse_profile,
)
from pdf_factory import make_pdf

SAMPLE_CV = [
    "Priya Sharma",
    "priya.sharma@example.com | +91 98765 43210 | Ahmedabad, Gujarat",
    "linkedin.com/in/priya-example",
    "EDUCATION",
    "Nirma University, Ahmedabad",
    "B.Tech in Computer Engineering | 2020 - 2024",
    "CGPA: 8.6/10",
    "Delhi Public School, Ahmedabad | Class XII | 2020",
    "Experience",
    "Software Engineer Intern at Acme Robotics (May 2023 - Jul 2023)",
    "• Built REST APIs in FastAPI and Postgres for warehouse telemetry",
    "• Reduced dashboard load time by 40% using React and Redis caching",
    "Ledgerly | Data Science Intern | Jan 2023 - Apr 2023",
    "• Trained sklearn models on invoice data",
    "PROJECTS",
    "Resume Matcher | Python, spaCy, FastAPI",
    "• Ranked job posts against CVs using TF-IDF",
    "Expense Tracker – React Native app",
    "• Tech: ReactJS, Node.js, MongoDB",
    "S K I L L S",
    "Languages: Python, JS, TypeScript, C++, SQL",
    "Frameworks: React.js, Node, Express.js, Django, sklearn, PyTorch",
    "Tools: Git, Docker, k8s, AWS, Postman",
    "  Interests :",
    "Climate tech, developer tools; open source",
]


@pytest.fixture(scope="module")
def sample() -> tuple[str, object]:
    return extract_profile(make_pdf([SAMPLE_CV]))


def _all_snippets(facts) -> list[str]:
    snippets = []
    for key in ("name", "email", "city"):
        fact = getattr(facts, key)
        if fact:
            snippets.append(fact.source_snippet)
    for key in ("education", "companies", "skills", "interests", "projects"):
        snippets += [f.source_snippet for f in getattr(facts, key)]
    return snippets


# ---------------------------------------------------------------- normal CV
def test_normal_cv_header_fields(sample):
    _, facts = sample
    assert facts.name.value == "Priya Sharma"
    assert facts.email.value == "priya.sharma@example.com"
    assert facts.city.value == "Ahmedabad"


def test_normal_cv_education(sample):
    _, facts = sample
    first, second = facts.education
    assert (first.institution, first.degree, first.field, first.year) == (
        "Nirma University, Ahmedabad", "B.Tech", "Computer Engineering", 2024,
    )
    assert (second.institution, second.degree, second.year) == ("Delhi Public School, Ahmedabad", "Class XII", 2020)


def test_normal_cv_companies(sample):
    _, facts = sample
    assert [(c.name, c.role) for c in facts.companies] == [
        ("Acme Robotics", "Software Engineer Intern"),
        ("Ledgerly", "Data Science Intern"),
    ]


def test_normal_cv_projects(sample):
    _, facts = sample
    assert [(p.name, p.tech) for p in facts.projects] == [
        ("Resume Matcher", ["Python", "spaCy", "FastAPI"]),
        ("Expense Tracker", ["React Native", "React", "Node.js", "MongoDB"]),
    ]


def test_normal_cv_skills_and_interests(sample):
    _, facts = sample
    skills = [s.name for s in facts.skills]
    for expected in ("Python", "JavaScript", "C++", "Kubernetes", "scikit-learn", "PostgreSQL", "REST APIs", "Redis"):
        assert expected in skills
    assert len(skills) == len(set(skills))
    assert [i.name for i in facts.interests] == ["Climate tech", "developer tools", "open source"]


def test_every_fact_has_an_exact_cv_snippet(sample):
    raw_text, facts = sample
    cv_lines = {line.strip() for line in raw_text.splitlines()}
    snippets = _all_snippets(facts)
    assert snippets and all(snippets)
    for snippet in snippets:
        for line in snippet.split("\n"):
            assert line in cv_lines, f"snippet line not in CV: {line!r}"
    assert all(f.source == "cv" for f in facts.skills)


# ---------------------------------------------------------- missing sections
def test_missing_sections_do_not_crash():
    facts = parse_profile("Rahul Verma\nrahul@example.com\nSkills: Python, Docker")
    assert facts.name.value == "Rahul Verma"
    assert [s.name for s in facts.skills] == ["Python", "Docker"]
    assert facts.skills[0].source_snippet == "Skills: Python, Docker"
    assert facts.education == [] and facts.companies == [] and facts.projects == [] and facts.interests == []
    assert facts.city is None


def test_cv_without_any_headings():
    _, facts = extract_profile(make_pdf([["Just a paragraph about me.", "I like building things."]]))
    assert facts.name is None and facts.email is None
    assert facts.education == facts.companies == facts.projects == []


def test_two_line_job_header_and_odd_heading_spacing():
    text = "\n".join([
        "Anita Rao",
        "W O R K   E X P E R I E N C E",
        "GreenLoop",
        "Backend Developer | Jun 2022 - Present",
        "- Shipped Django services",
        "  education  ",
        "Bachelor of Technology in Information Technology, Indian Institute of Technology, Bombay, 2021",
    ])
    facts = parse_profile(text)
    assert [(c.name, c.role) for c in facts.companies] == [("GreenLoop", "Backend Developer")]
    assert facts.companies[0].source_snippet == "GreenLoop\nBackend Developer | Jun 2022 - Present"
    edu = facts.education[0]
    assert edu.degree == "Bachelor of Technology"
    assert edu.field == "Information Technology"
    assert edu.institution == "Indian Institute of Technology, Bombay"
    assert edu.year == 2021


# ---------------------------------------------------------------- scanned PDF
def test_scanned_pdf_raises_clear_error():
    with pytest.raises(ScannedPdfError, match="looks scanned"):
        extract_text(make_pdf([[]]))


def test_scanned_page_in_mixed_pdf_is_named():
    with pytest.raises(ScannedPdfError, match="Page 2"):
        extract_text(make_pdf([SAMPLE_CV, []]))


# ------------------------------------------------------- alias normalisation
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("js, sklearn, k8s, Postgres", ["JavaScript", "scikit-learn", "Kubernetes", "PostgreSQL"]),
        ("ReactJS and node.js with expressjs", ["React", "Node.js", "Express.js"]),
        ("React Native app", ["React Native"]),
        ("golang and Go", ["Go"]),
        ("HTML/CSS, Tailwind", ["HTML", "CSS", "Tailwind CSS"]),
        ("C, C++ and C#", ["C", "C++", "C#"]),
        ("GenAI, LLM, ML", ["Generative AI", "LLMs", "Machine Learning"]),
    ],
)
def test_alias_normalisation(text, expected):
    assert match_skills(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "I will go to the rest of the meetings",  # lowercase go / rest are plain words
        "MySQL",  # must not also yield SQL
        "JavaScript",  # must not also yield Java
        "R&D team, Go-to-market",  # R and Go inside other tokens
    ],
)
def test_no_false_positives(text):
    found = match_skills(text)
    assert "Go" not in found and "REST APIs" not in found and "R" not in found
    assert "SQL" not in found and "Java" not in found


def test_only_canonical_names_are_output(sample):
    _, facts = sample
    names = {s.name for s in facts.skills}
    assert not names & {"js", "JS", "sklearn", "k8s", "Postgres", "ReactJS", "React.js", "Node"}


# --------------------------------------------------------------- manual entry
def test_manual_facts_normalise_and_keep_snippets():
    facts = facts_from_manual(
        name="Priya Sharma",
        city="bangalore",
        skills="js, sklearn, Kubernetes operators",
        companies="Acme Robotics | SWE Intern",
        education="Nirma University | B.Tech | Computer Engineering | 2024",
        projects="Resume Matcher | Python, fastapi",
    )
    assert facts.city.value == "Bengaluru" and facts.city.source_snippet == "bangalore"
    assert [s.name for s in facts.skills] == ["JavaScript", "scikit-learn", "Kubernetes"]
    assert facts.skills[2].source_snippet == "Kubernetes operators"
    assert facts.education[0].year == 2024
    assert facts.projects[0].tech == ["Python", "FastAPI"]
    assert all(f.source == "manual" for f in facts.skills + facts.companies)


def test_manual_rejects_bad_email():
    with pytest.raises(ValueError):
        facts_from_manual(email="not-an-email")


# ------------------------------------------------------------------ API
@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_upload_endpoint_returns_and_persists_facts(client):
    pdf = make_pdf([SAMPLE_CV])
    res = client.post("/api/profile/upload", files={"file": ("cv.pdf", pdf, "application/pdf")})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["name"]["value"] == "Priya Sharma"
    assert body["companies"][0]["source_snippet"]

    from app.database import SessionLocal
    from app.models import UserProfile

    with SessionLocal() as db:
        profile = db.query(UserProfile).first()
        assert json.loads(profile.facts_json)["email"]["value"] == "priya.sharma@example.com"
        assert profile.city == "Ahmedabad"
        assert "Kubernetes" in profile.skills.splitlines()
        assert "Priya Sharma" in profile.raw_text


def test_upload_endpoint_scanned_pdf_is_422(client):
    res = client.post("/api/profile/upload", files={"file": ("scan.pdf", make_pdf([[]]), "application/pdf")})
    assert res.status_code == 422
    assert "scanned" in res.json()["detail"]


def test_manual_endpoint_accepts_form_and_returns_same_shape(client):
    res = client.post(
        "/api/profile/manual",
        data={"name": "Priya Sharma", "email": "priya@example.com", "skills": "k8s, sklearn", "city": "Pune"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == {"name", "email", "city", "education", "companies", "skills", "interests", "projects"}
    assert [s["name"] for s in body["skills"]] == ["Kubernetes", "scikit-learn"]
    assert body["city"]["source"] == "manual"
