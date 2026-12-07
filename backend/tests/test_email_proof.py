"""Proof sentence, wording rules, description phrase, length and "Facts used" chips.

Every person, project and startup here is made up.
"""

import csv
import re
from pathlib import Path

import pytest

from app.models import Founder, Startup
from app.services import email_gen, matching
from app.services.cv_extract import facts_from_manual

_ids = iter(range(50_000, 60_000))

CONVERSATION = "Builds an AI conversation intelligence platform that analyses sales calls for coaching and QA."

BASE = dict(
    name="Rhea Sample",
    city="Pune",
    education="Example Institute of Technology | B.Tech | Computer Science | 2023 - Present",
    skills="Python, Machine Learning, NLP, FastAPI",
    github_url="https://github.com/rhea-example",
)


def profile(**kw):
    return facts_from_manual(**{**BASE, **kw})


def make_founder(description=CONVERSATION, *, fid=None, sector="AI/ML", startup_name="Talkwise", city="Delhi"):
    s = Startup(id=next(_ids), name=startup_name, domain="talkwise.example", sector=sector, city=city,
                description=description, stage="Seed", source_url="https://talkwise.example/about")
    return Founder(id=fid or next(_ids), name="Neel Founder", startup=s, role="Co-Founder & CEO", city=city,
                   source_url="https://talkwise.example/team", email_status="unknown", email_confidence=0.0)


def draft_for(founder, facts):
    reasons = matching.rank_founders(facts, [founder])[0].reasons
    return email_gen.generate(facts, founder, reasons)


def proof_paragraph(draft):
    return draft.body.split("\n\n")[2]


# ---------------------------------------------------------------- 1. proof sentence
NLP_VS_ML = profile(
    companies="Gridline Example | ML Intern | Built machine learning models in Python to forecast sales",
    projects="Price Predictor | Python, Machine Learning | Trained a regression model to predict flat prices\n"
             "Fix My City | Python, NLP | Trained NLP models to summarise citizen reports and detect spam",
)


def test_proof_picks_nlp_project_for_conversation_intelligence_startup():
    founder = make_founder()
    choice = email_gen.pick_proof(NLP_VS_ML, founder.startup)
    assert choice is not None and choice.fact.name == "Fix My City"
    assert "NLP" in choice.terms

    draft = draft_for(founder, NLP_VS_ML)
    proof = proof_paragraph(draft)
    assert "Fix My City" in proof
    assert "trained NLP models to summarise citizen reports and detect spam" in proof
    assert "Price Predictor" not in proof and "Gridline" not in proof


@pytest.mark.parametrize("fid", range(9000, 9006))
def test_proof_sentence_is_written_from_the_fact_source_line(fid):
    draft = draft_for(make_founder(fid=fid), NLP_VS_ML)
    claim = next(c for c in draft.claims if c.fact_type == "profile.project")
    assert claim.fact_ref == "Fix My City"
    assert claim.source == "Trained NLP models to summarise citizen reports and detect spam"
    # one of the three action phrasings, never a bare tech list
    assert any(re.fullmatch(re.escape(t).replace(r"\{project\}", ".+").replace(r"\{action\}", ".+"), claim.sentence)
               for t in email_gen.PROOF_PROJECT_ACTION), claim.sentence
    assert " with Python and NLP" not in draft.body


def test_specific_terms_outweigh_generic_ones():
    assert email_gen.term_weight("NLP") > email_gen.term_weight("Machine Learning")
    assert email_gen.term_weight("RAG") > email_gen.term_weight("Python")
    assert email_gen.term_weight("FastAPI") > email_gen.term_weight("Python")
    # Two generic hits (Python, Machine Learning) lose to one specific hit (NLP).
    facts = profile(projects="Sales Forecaster | Python, Machine Learning | Built a machine learning model in "
                             "Python for AI sales forecasting\n"
                             "Call Notes | NLP | Built an NLP pipeline that tags call transcripts")
    startup = make_founder("Builds an AI machine learning platform in Python for conversation analytics.").startup
    assert email_gen.pick_proof(facts, startup).fact.name == "Call Notes"


def test_proof_can_come_from_an_internship_line():
    facts = profile(
        companies="Voicebox Example | NLP Intern | Built a RAG chatbot over support tickets with FastAPI",
        projects="Weather App | React | Built a weather dashboard in React",
    )
    founder = make_founder("Builds RAG chatbots and conversation analytics for support teams.")
    choice = email_gen.pick_proof(facts, founder.startup)
    assert choice.fact.name == "Voicebox Example"
    proof = proof_paragraph(draft_for(founder, facts))
    assert "Voicebox Example" in proof and "built a RAG chatbot over support tickets with FastAPI" in proof


@pytest.mark.parametrize(("line", "action"), [
    ("Trained NLP models to summarise citizen reports and detect spam",
     "trained NLP models to summarise citizen reports and detect spam"),
    ("Build a REST API in FastAPI", "built a REST API in FastAPI"),
    ("Designing dashboards for 3 teams.", "designed dashboards for 3 teams"),
    ("- Ship a mobile app to the Play Store", "shipped a mobile app to the Play Store"),
])
def test_action_clause_paraphrases_lightly(line, action):
    assert email_gen.action_clause(line) == action


@pytest.mark.parametrize("line", [
    "Python, NLP, FastAPI",  # a tech list, not an action
    "Team player",  # too short
    "Recently built a chatbot for the college fest",  # carries a time word
])
def test_action_clause_rejects_lines_it_cannot_paraphrase_faithfully(line):
    assert email_gen.action_clause(line) is None


def test_proof_falls_back_to_tech_when_no_detail_line():
    facts = profile(projects="Fix My City | Python, NLP")
    proof = proof_paragraph(draft_for(make_founder(), facts))
    assert "Fix My City" in proof and "NLP" in proof


# ---------------------------------------------------------------- 2. no unsupported wording
_ALL_TEMPLATES = [
    *email_gen.SUBJECTS, *email_gen.GREETINGS, *email_gen.DESCRIPTION, *email_gen.PROOF_PROJECT_ACTION,
    *email_gen.PROOF_COMPANY_ACTION, *email_gen.PROOF_EXTRA, *email_gen.PROOF_PROJECT, *email_gen.PROOF_PROJECT_NO_TECH,
    *email_gen.PROOF_COMPANY, *email_gen.PROOF_SKILLS, *email_gen.SKILLS_LINE, *email_gen.MOTIVATION, *email_gen.ASKS,
    *email_gen.CLOSINGS, *email_gen.OFFERS, *email_gen.SIGNOFFS, *email_gen.FOLLOWUP_OPENERS, *email_gen.FOLLOWUP_ASKS,
    *email_gen.SECOND_REASON.values(),
    *(t for group in email_gen.INTROS.values() for t in group),
    *(t for group in email_gen.HOOKS.values() for t in group),
]
MOTIVATION_CLAIMS = re.compile(r"stood out|which is why|that's why|excited|passionate|caught my (eye|attention)|"
                               r"inspired|drew me|really admire|love what", re.I)


def test_no_template_has_a_time_word_or_motivation_claim():
    for t in _ALL_TEMPLATES:
        assert not email_gen.TIME_RE.search(t), t
        assert not email_gen.PRESENT_TIME_RE.search(t), t
        assert not MOTIVATION_CLAIMS.search(t), t


def test_no_generated_variant_has_a_time_word_or_motivation_claim():
    for i in range(40):
        draft = draft_for(make_founder(fid=11_000 + i), NLP_VS_ML)
        text = f"{draft.subject}\n{draft.body}"
        assert not email_gen.TIME_RE.search(text), text
        assert not email_gen.PRESENT_TIME_RE.search(text), text
        assert not MOTIVATION_CLAIMS.search(text), text
        assert draft.verification.faithful, draft.verification.unsupported


def check(text, facts=NLP_VS_ML):
    return email_gen.check(text, facts, make_founder())


@pytest.mark.parametrize("phrase", ["Recently", "last month", "a few days ago", "this summer", "Lately",
                                    "over the past year"])
def test_verifier_flags_time_words(phrase):
    result = check(f"{phrase} I built Fix My City.")
    assert not result.faithful
    assert any(u.kind == "time" for u in result.unsupported), result.unsupported


def test_verifier_allows_currently_only_with_an_ongoing_dated_education():
    ongoing = check("I'm currently doing my B.Tech in Computer Science.")
    assert not any(u.kind == "time" for u in ongoing.unsupported)

    finished = profile(education="Example Institute of Technology | B.Tech | Computer Science | 2019 - 2023")
    flagged = check("I'm currently doing my B.Tech in Computer Science.", finished)
    assert any(u.kind == "time" and "currently" in u.text.lower() for u in flagged.unsupported)

    undated = profile(education="Example Institute of Technology | B.Tech | Computer Science")
    assert any(u.kind == "time" for u in check("Right now I study Computer Science.", undated).unsupported)


def test_verifier_does_not_flag_plain_words_containing_time_words():
    result = check("I built Fix My City. I know how to build APIs.")
    assert not any(u.kind == "time" for u in result.unsupported)


# ---------------------------------------------------------------- 3. description phrase
def _seed_startups():
    data = Path(__file__).resolve().parents[2] / "data" / "startups.csv"
    with data.open(encoding="utf-8", newline="") as fh:
        return [row["description"] for row in csv.DictReader(fh) if (row.get("description") or "").strip()]


def _words(text):
    return [w.strip(".") for w in re.findall(r"[\w'/+.-]+", text)]


def test_description_phrase_is_short_and_taken_from_the_description():
    startups = _seed_startups()
    assert startups
    for description in startups:
        found = email_gen.description_phrase(description)
        assert found is not None, description
        verb, phrase = found
        assert 2 <= len(phrase.split()) <= email_gen.PHRASE_MAX_WORDS, phrase
        assert {w.lower() for w in _words(phrase)} <= {w.lower() for w in _words(description)}, (phrase, description)


def test_description_sentence_is_one_short_sentence_not_the_whole_description():
    description = ("Builds an AI conversation intelligence platform that analyses sales calls, scores agents, "
                   "and recommends coaching for contact centres across India and Southeast Asia.")
    founder = make_founder(description)
    draft = draft_for(founder, NLP_VS_ML)
    claim = next(c for c in draft.claims if c.fact_type == "startup.description" and c.fact_ref in c.sentence)
    assert len(claim.fact_ref.split()) <= 12
    assert len(claim.sentence.split()) <= 12 + 6  # the phrase plus a short lead such as "As I understand it, X"
    assert "scores agents" not in draft.body and "Southeast Asia" not in draft.body


# ---------------------------------------------------------------- 4. length and phrasings
@pytest.mark.parametrize("facts", [
    NLP_VS_ML,
    profile(),  # sparse: no projects, no companies
    profile(projects="Fix My City | Python, NLP"),  # a project without a detail line
])
def test_word_count_stays_between_90_and_130(facts):
    for i in range(25):
        draft = draft_for(make_founder(fid=12_000 + i, city="Pune" if i % 2 else "Delhi"), facts)
        assert email_gen.WORD_MIN == 90 and email_gen.WORD_MAX == 130
        assert 90 <= draft.word_count <= 130, (draft.word_count, draft.body)


def test_every_slot_has_three_phrasings():
    slots = [email_gen.SUBJECTS, email_gen.GREETINGS, email_gen.DESCRIPTION, email_gen.PROOF_PROJECT_ACTION,
             email_gen.PROOF_COMPANY_ACTION, email_gen.PROOF_EXTRA, email_gen.PROOF_PROJECT,
             email_gen.PROOF_PROJECT_NO_TECH, email_gen.PROOF_COMPANY, email_gen.PROOF_SKILLS, email_gen.SKILLS_LINE,
             email_gen.MOTIVATION, email_gen.ASKS, email_gen.CLOSINGS, email_gen.OFFERS, email_gen.SIGNOFFS,
             email_gen.FOLLOWUP_OPENERS, email_gen.FOLLOWUP_ASKS, *email_gen.INTROS.values(),
             *email_gen.HOOKS.values()]
    for group in slots:
        assert len(group) == 3 and len(set(group)) == 3, group


def test_proof_phrasings_actually_vary_across_founders():
    sentences = set()
    for i in range(30):
        draft = draft_for(make_founder(fid=13_000 + i), NLP_VS_ML)
        sentences.add(next(c.sentence for c in draft.claims if c.fact_type == "profile.project"))
    assert len(sentences) == 3


# ---------------------------------------------------------------- 5. facts used chips
def test_facts_used_are_deduplicated_labelled_and_have_no_name_chips():
    founder = make_founder()
    draft = draft_for(founder, NLP_VS_ML)
    chips = draft.facts_used
    assert chips
    labels = [c.label for c in chips]
    assert "Your project" in labels and "Startup sector" in labels
    assert not any(c.value in {"Rhea Sample", "Neel Founder", "Talkwise"} for c in chips)
    keys = [(c.label, c.value.lower()) for c in chips]
    assert len(keys) == len(set(keys))
    # the description phrase folds into the single full-description chip
    assert labels.count("Startup description") <= 1
    assert all(not c.label.startswith(("profile.", "founder.", "startup.")) for c in chips)


def test_facts_used_labels_for_role_and_skill():
    claims = [
        email_gen.Claim("s", "founder.role", "Co-Founder & CEO", "founder.role: Co-Founder & CEO"),
        email_gen.Claim("s", "profile.skill", "NLP", "Skills: NLP"),
        email_gen.Claim("s", "profile.skill", "nlp", "Skills: NLP"),
        email_gen.Claim("s", "founder.name", "Neel Founder", "founder.name: Neel Founder"),
        email_gen.Claim("s", "startup.sector", "AI/ML", "startup.sector: AI/ML"),
    ]
    chips = email_gen.facts_used(claims)
    assert [(c.label, c.value) for c in chips] == [
        ("Founder role", "Co-Founder & CEO"), ("Your skill", "NLP"), ("Startup sector", "AI/ML")]
