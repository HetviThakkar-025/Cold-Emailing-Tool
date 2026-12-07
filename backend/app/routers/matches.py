from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..database import get_db
from ..models import Founder, UserProfile
from ..schemas import EmailStatus, FounderOut, MatchOut, ProfileFacts, ReasonOut, StartupOut
from ..services import matching
from ..session import session_id

router = APIRouter(tags=["matches"])

NO_PROFILE = "No profile yet: upload a CV or enter your details on the Profile page first."


def load_facts(db: Session, sid: str) -> ProfileFacts | None:
    profile = db.scalars(select(UserProfile).where(UserProfile.session_id == sid).order_by(UserProfile.id)).first()
    if profile is None or not profile.facts_json:
        return None
    return ProfileFacts.model_validate_json(profile.facts_json)


def require_facts(db: Session, sid: str) -> ProfileFacts:
    facts = load_facts(db, sid)
    if facts is None:
        raise HTTPException(status_code=409, detail=NO_PROFILE)
    return facts


def all_founders(db: Session) -> list[Founder]:
    return list(db.scalars(select(Founder).options(joinedload(Founder.startup)).order_by(Founder.id)).unique())


def to_out(m: matching.Match) -> MatchOut:
    return MatchOut(
        rank=m.rank,
        score=m.score,
        connection=m.connection,
        reasons=[ReasonOut(**vars(r)) for r in m.reasons],
        founder=FounderOut.model_validate(m.founder),
        startup=StartupOut.model_validate(m.startup),
    )


@router.get("/matches", response_model=list[MatchOut])
def list_matches(
    sector: str | None = Query(None, description="Exact startup sector, case-insensitive"),
    city: str | None = Query(None, description="Startup or founder city; aliases like Bangalore work"),
    status: EmailStatus | None = Query(None, description="Founder email status"),
    q: str | None = Query(None, description="Search founder or startup name"),
    limit: int = Query(500, ge=1, le=500),
    db: Session = Depends(get_db),
    sid: str = Depends(session_id),
) -> list[MatchOut]:
    facts = require_facts(db, sid)
    ranked = matching.rank_founders(facts, all_founders(db))  # ranks are global, filters keep them
    shown = matching.filter_matches(ranked, sector=sector, city=city, status=status, q=q)
    return [to_out(m) for m in shown[:limit]]
