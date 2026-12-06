from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..database import get_db
from ..models import Founder
from ..schemas import FounderOut, MatchOut, StartupOut

router = APIRouter(tags=["matches"])


@router.get("/matches", response_model=list[MatchOut])
def list_matches(limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)) -> list[MatchOut]:
    # Stub: returns founders unscored. Real scoring against users_profile comes later.
    founders = db.scalars(select(Founder).options(joinedload(Founder.startup)).limit(limit)).all()
    return [
        MatchOut(
            founder=FounderOut.model_validate(f),
            startup=StartupOut.model_validate(f.startup),
            score=0.0,
            reasons=[],
        )
        for f in founders
    ]
