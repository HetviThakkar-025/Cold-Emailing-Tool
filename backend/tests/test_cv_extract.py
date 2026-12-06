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
    assert (first.start_year, first.end_year) == (2020, 2024)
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
        # The explicit "Tech:" line wins over "React Native" in the header.
        ("Expense Tracker", ["React", "Node.js", "MongoDB"]),
    ]


def test_normal_cv_skills_and_interests(sample):
    _, facts = sample
    skills = [s.name for s in facts.skills]
    for expected in ("Python", "JavaScript", "C++", "Kubernetes", "scikit-learn", "PostgreSQL", "Redis"):
        assert expected in skills
    assert "REST APIs" not in skills  # generic phrase in a bullet is not inferred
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


# =========================================================================
# Regression tests. All names, emails and phone numbers below are synthetic.
# =========================================================================
GLYPH = "♂¶"  # how icon-font glyphs commonly come out of PDF text extraction

SYNTHETIC_CV = f"""Aarav Mehta
{GLYPH} +91 90000 00000 | aarav.mehta@example.com | {GLYPH} LinkedIn | {GLYPH} GitHub
Pune, Maharashtra
Education
Example Institute of Technology, Pune
B.Tech in Artificial Intelligence and Data Science Sept 2023 – Present
CGPA: 8.9/10
Sample Junior College, Pune | HSC | 2021 – 2023
Experience
Example Labs | AI Engineering Intern | Jun 2025 – Aug 2025
• Built an agentic research assistant with LangGraph and Tavily that cut literature
review time by 60% for the analytics team
• Tracked prompt experiments for AI agents in LangSmith
Projects
DocQA Assistant {GLYPH} Source Code | {GLYPH} Live Link
• Retrieval pipeline over 2,000 PDFs using FAISS embeddings and a Groq-hosted
model, deployed on HuggingFace Spaces
• Tech: Python, LangChain, FAISS, Groq, Streamlit, Custom Rerankers
Trip Planner Agent | GitHub | Demo
• Multi-step planner that calls weather and maps tools, built on top of an
in-house orchestration layer with FastAPI and machine learning ranking
Technical Skills
Languages: Python, SQL, JavaScript
AI/ML: LangGraph, LangSmith, Prompt Engineering, Agentic Workflows, Tool Calling, AI Agents
Vector DBs: FAISS, ChromaDB
Tools: Git, Docker, Postman, Weights & Biases, Excalidraw
"""


@pytest.fixture(scope="module")
def synthetic():
    return parse_profile(SYNTHETIC_CV)


# ---- 1. Education dates -------------------------------------------------
@pytest.mark.parametrize(
    ("line", "field", "start", "end", "year"),
    [
        ("B.Tech in Computer Science Sept 2023 – Present", "Computer Science", 2023, None, 2023),
        ("B.Tech in Computer Science (Aug 2021 - May 2025)", "Computer Science", 2021, 2025, 2025),
        ("M.Sc in Data Science, 2019 - 2021", "Data Science", 2019, 2021, 2021),
        ("B.E. Mechanical Engineering | July 2020 to June 2024", "Mechanical Engineering", 2020, 2024, 2024),
        ("BCA in Applications Development | 2022", "Applications Development", None, 2022, 2022),
        ("Bachelor of Science in Physics Sep. 2024 - Current", "Physics", 2024, None, 2024),
    ],
)
def test_education_dates_are_split_from_field(line, field, start, end, year):
    edu = parse_profile(f"Education\nExample University\n{line}").education[0]
    assert edu.field == field
    assert (edu.start_year, edu.end_year, edu.year) == (start, end, year)
    assert "Sept" not in (edu.institution or "") and "Present" not in (edu.field or "")


def test_synthetic_education(synthetic):
    first, second = synthetic.education
    assert first.field == "Artificial Intelligence and Data Science"
    assert (first.start_year, first.end_year, first.year) == (2023, None, 2023)
    assert (second.degree, second.start_year, second.end_year) == ("HSC", 2021, 2023)


# ---- 2. Header / contact line and snippet cleaning ----------------------
def test_no_skills_from_header_or_contact_line():
    facts = parse_profile(
        "Riya Kapoor\nPython Developer | React | riya@example.com | github.com/riya-example/docker-tools\n"
        "Skills\nGit"
    )
    assert [s.name for s in facts.skills] == ["Git"]


def test_glyphs_and_link_labels_removed_from_snippets(synthetic):
    assert synthetic.email.source_snippet == "+91 90000 00000 | aarav.mehta@example.com"
    for snippet in _all_snippets(synthetic):
        assert GLYPH not in snippet and "♂" not in snippet
        for label in ("Source Code", "Live Link", "LinkedIn"):
            assert label not in snippet


@pytest.mark.parametrize(
    ("line", "expected_skills"),
    [
        ("Tools: Git, GitHub, Docker", ["Git", "GitHub", "Docker"]),  # GitHub as a skill survives
        ("Tools: Docker, GitHub", ["Docker", "GitHub"]),
    ],
)
def test_github_kept_when_it_is_a_skill(line, expected_skills):
    facts = parse_profile(f"Skills\n{line}")
    assert [s.name for s in facts.skills] == expected_skills
    assert facts.skills[0].source_snippet == line


def test_github_kept_in_prose():
    facts = parse_profile("Experience\nExample Labs | Intern\n• Published the CLI on GitHub")
    assert facts.skills[0].source_snippet == "• Published the CLI on GitHub"


# ---- 3. Project names ----------------------------------------------------
@pytest.mark.parametrize(
    "header",
    [
        "Resume Matcher | Source Code | Live Link",
        f"Resume Matcher {GLYPH} Source Code {GLYPH} Live Link",
        "Resume Matcher Source Code Live Link",
        "Resume Matcher | GitHub | Demo",
        "Resume Matcher GitHub",
        "Resume Matcher – Live Demo |",
        "Resume Matcher | ",
    ],
)
def test_project_name_strips_link_labels(header):
    facts = parse_profile(f"Projects\n{header}\n• Ranked CVs with Python")
    assert [p.name for p in facts.projects] == ["Resume Matcher"]


def test_synthetic_project_names(synthetic):
    assert [p.name for p in synthetic.projects] == ["DocQA Assistant", "Trip Planner Agent"]


# ---- 4. Wrapped lines ----------------------------------------------------
def test_wrapped_bullet_is_joined(synthetic):
    groq = next(s for s in synthetic.skills if s.name == "Groq")
    assert groq.source_snippet == (
        "• Retrieval pipeline over 2,000 PDFs using FAISS embeddings and a Groq-hosted "
        "model, deployed on HuggingFace Spaces"
    )


def test_wrapped_line_joined_but_next_entry_header_is_not():
    facts = parse_profile(
        "Experience\n"
        "Example Labs | Backend Intern | 2024\n"
        "• Migrated billing jobs to Celery and\n"
        "Redis queues for the payments team\n"
        "Sample Systems | Data Intern | 2023\n"
        "• Wrote dbt models\n"
    )
    assert [c.name for c in facts.companies] == ["Example Labs", "Sample Systems"]
    redis = next(s for s in facts.skills if s.name == "Redis")
    assert redis.source_snippet == "• Migrated billing jobs to Celery and Redis queues for the payments team"


def test_wrapped_label_line_is_joined():
    facts = parse_profile("Skills\nFrameworks: React, Django,\nFlask, FastAPI")
    assert [s.name for s in facts.skills] == ["React", "Django", "Flask", "FastAPI"]
    assert facts.skills[-1].source_snippet == "Frameworks: React, Django, Flask, FastAPI"


# ---- 5. Tech line is authoritative --------------------------------------
def test_tech_line_overrides_bullet_inference(synthetic):
    docqa = synthetic.projects[0]
    assert docqa.tech == ["Python", "LangChain", "FAISS", "Groq", "Streamlit", "Custom Rerankers"]
    assert "HuggingFace Spaces" not in docqa.tech  # only mentioned in a bullet
    assert docqa.source_snippet == "DocQA Assistant\n• Tech: Python, LangChain, FAISS, Groq, Streamlit, Custom Rerankers"


def test_bullet_inference_is_the_fallback(synthetic):
    planner = synthetic.projects[1]
    assert planner.tech == ["FastAPI"]  # "machine learning" is a generic phrase -> not inferred


def test_tech_line_variants():
    facts = parse_profile(
        "Projects\nChat Bot\n• Uses Django under the hood\nTech Stack: ReactJS; Postgres; In-house DSL\n"
    )
    assert facts.projects[0].tech == ["React", "PostgreSQL", "In-house DSL"]


# ---- 6. Skills section keeps every item ---------------------------------
def test_skills_category_lines_keep_unknown_items(synthetic):
    by_name = {s.name: s for s in synthetic.skills}
    for name in ("LangGraph", "LangSmith", "FAISS", "ChromaDB", "Prompt Engineering", "Agentic Workflows",
                 "Tool Calling", "AI Agents"):
        assert by_name[name].category == "ml"
    assert by_name["Excalidraw"].category == "other"
    assert by_name["Excalidraw"].source_snippet == "Tools: Git, Docker, Postman, Weights & Biases, Excalidraw"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("hugging face spaces, groq, tavily, chroma db", ["HuggingFace Spaces", "Groq", "Tavily", "ChromaDB"]),
        ("function calling, LLM agents, agentic workflow", ["Tool Calling", "AI Agents", "Agentic Workflows"]),
    ],
)
def test_new_taxonomy_aliases(text, expected):
    assert match_skills(text) == expected


def test_skills_items_inside_parentheses():
    facts = parse_profile("Skills\nCloud: AWS (Lambda, S3), Render")
    assert [s.name for s in facts.skills] == ["AWS", "Amazon S3", "Render"]


# ---- 7. No loose inference ----------------------------------------------
def test_ai_is_not_inferred_from_loose_text():
    facts = parse_profile(
        "Education\nExample University\nB.Tech in Artificial Intelligence | 2024\n"
        "Experience\nExample Labs | AI Intern | 2024\n• Applied AI and machine learning to support tickets\n"
    )
    assert facts.skills == []


def test_bullets_only_yield_specific_tools(synthetic):
    inferred = {s.name for s in synthetic.skills if s.source_snippet.startswith("•")}
    assert inferred == {"Tavily", "Groq", "HuggingFace Spaces", "LangChain", "Streamlit", "FastAPI"}
    assert "Artificial Intelligence" not in {s.name for s in synthetic.skills}
    assert "Machine Learning" not in {s.name for s in synthetic.skills}
