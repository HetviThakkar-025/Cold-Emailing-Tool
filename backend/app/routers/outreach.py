from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Outreach
from ..schemas import OutreachOut, OutreachPatch, OutreachStatus
from ..session import session_id
from .emails import own_outreach

router = APIRouter(prefix="/outreach", tags=["outreach"])


@router.get("", response_model=list[OutreachOut])
def list_outreach(
    status: OutreachStatus | None = Query(None),
    db: Session = Depends(get_db),
    sid: str = Depends(session_id),
) -> list[Outreach]:
    stmt = select(Outreach).where(Outreach.session_id == sid).order_by(Outreach.updated_at.desc())
    if status:
        stmt = stmt.where(Outreach.status == status)
    return list(db.scalars(stmt).all())


@router.patch("", response_model=OutreachOut)
def patch_outreach(body: OutreachPatch, db: Session = Depends(get_db), sid: str = Depends(session_id)) -> Outreach:
    outreach = own_outreach(db, body.id, sid)
    for field, value in body.model_dump(exclude_unset=True, exclude={"id"}).items():
        if value is not None:
            setattr(outreach, field, value)
    if body.status == "contacted":
        outreach.mark_sent()
    db.commit()
    db.refresh(outreach)
    return outreach
