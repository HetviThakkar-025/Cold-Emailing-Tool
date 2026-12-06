import io

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import UserProfile
from ..schemas import ProfileIn, ProfileOut, join_lines, split_lines

router = APIRouter(prefix="/profile", tags=["profile"])

MAX_PDF_BYTES = 10 * 1024 * 1024


def _current_profile(db: Session) -> UserProfile:
    profile = db.scalars(select(UserProfile).order_by(UserProfile.id).limit(1)).first()
    if profile is None:
        profile = UserProfile()
        db.add(profile)
    return profile


def _to_out(p: UserProfile) -> ProfileOut:
    return ProfileOut(
        id=p.id,
        education=split_lines(p.education),
        companies=split_lines(p.companies),
        skills=split_lines(p.skills),
        interests=split_lines(p.interests),
        city=p.city,
        raw_text=p.raw_text,
    )


@router.post("/upload", response_model=ProfileOut)
async def upload_cv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> ProfileOut:
    if file.content_type not in ("application/pdf", "application/x-pdf"):
        raise HTTPException(status_code=415, detail="Upload must be a PDF")
    data = await file.read()
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF too large (max 10 MB)")
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as exc:  # pypdf raises several error types
        raise HTTPException(status_code=400, detail=f"Could not read PDF: {exc}") from exc

    profile = _current_profile(db)
    profile.raw_text = text.strip()
    # TODO: rule-based extraction of education/companies/skills/interests/city from raw_text.
    db.commit()
    db.refresh(profile)
    return _to_out(profile)


@router.post("/manual", response_model=ProfileOut)
def save_manual(body: ProfileIn, db: Session = Depends(get_db)) -> ProfileOut:
    profile = _current_profile(db)
    profile.education = join_lines(body.education)
    profile.companies = join_lines(body.companies)
    profile.skills = join_lines(body.skills)
    profile.interests = join_lines(body.interests)
    profile.city = body.city.strip()
    db.commit()
    db.refresh(profile)
    return _to_out(profile)
