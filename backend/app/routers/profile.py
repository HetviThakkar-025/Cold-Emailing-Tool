from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import UserProfile
from ..schemas import EducationFact, ProfileFacts
from ..services import cv_extract

router = APIRouter(prefix="/profile", tags=["profile"])

MAX_PDF_BYTES = 10 * 1024 * 1024
PDF_TYPES = {"application/pdf", "application/x-pdf"}


def _current_profile(db: Session) -> UserProfile:
    profile = db.scalars(select(UserProfile).order_by(UserProfile.id).limit(1)).first()
    if profile is None:
        profile = UserProfile()
        db.add(profile)
    return profile


def _education_line(e: EducationFact) -> str:
    degree = " in ".join(p for p in (e.degree, e.field) if p)
    return ", ".join(p for p in (degree, e.institution, str(e.year) if e.year else None) if p)


def _persist(db: Session, facts: ProfileFacts, raw_text: str | None = None) -> None:
    profile = _current_profile(db)
    profile.facts_json = facts.model_dump_json()
    if raw_text is not None:
        profile.raw_text = raw_text
    profile.city = facts.city.value if facts.city else ""
    profile.github_url = facts.github_url.value if facts.github_url else ""
    profile.linkedin_url = facts.linkedin_url.value if facts.linkedin_url else ""
    profile.portfolio_url = facts.portfolio_url.value if facts.portfolio_url else ""
    profile.education = "\n".join(_education_line(e) for e in facts.education)
    profile.companies = "\n".join(f"{c.role} at {c.name}" if c.role else c.name for c in facts.companies)
    profile.skills = "\n".join(s.name for s in facts.skills)
    profile.interests = "\n".join(i.name for i in facts.interests)
    db.commit()


@router.post("/upload", response_model=ProfileFacts)
async def upload_cv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> ProfileFacts:
    is_pdf_name = PurePath(file.filename or "").suffix.lower() == ".pdf"
    if file.content_type not in PDF_TYPES and not is_pdf_name:
        raise HTTPException(status_code=415, detail="Upload must be a PDF")
    data = await file.read()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF too large (max 10 MB)")
    if not data.startswith(b"%PDF"):
        raise HTTPException(status_code=415, detail="File is not a valid PDF")

    try:
        raw_text, facts = cv_extract.extract_profile(data)
    except cv_extract.ScannedPdfError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except cv_extract.CvExtractError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    _persist(db, facts, raw_text=raw_text)
    return facts


@router.post("/manual", response_model=ProfileFacts)
def save_manual(
    db: Session = Depends(get_db),
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    city: Annotated[str, Form()] = "",
    education: Annotated[str, Form(description="One per line: Institution | Degree | Field | Year")] = "",
    companies: Annotated[str, Form(description="One per line: Company | Role")] = "",
    skills: Annotated[str, Form(description="Comma- or newline-separated")] = "",
    interests: Annotated[str, Form(description="Comma- or newline-separated")] = "",
    projects: Annotated[str, Form(description="One per line: Name | tech1, tech2")] = "",
    github_url: Annotated[str, Form(description="https://github.com/<user>")] = "",
    linkedin_url: Annotated[str, Form(description="https://www.linkedin.com/in/<id>")] = "",
    portfolio_url: Annotated[str, Form(description="Personal site URL")] = "",
) -> ProfileFacts:
    try:
        facts = cv_extract.facts_from_manual(
            name=name, email=email, city=city, education=education, companies=companies,
            skills=skills, interests=interests, projects=projects,
            github_url=github_url, linkedin_url=linkedin_url, portfolio_url=portfolio_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _persist(db, facts)
    return facts
