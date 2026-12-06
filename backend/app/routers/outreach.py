from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Outreach
from ..schemas import OutreachOut, OutreachPatch, OutreachStatus

router = APIRouter(prefix="/outreach", tags=["outreach"])


@router.get("", response_model=list[OutreachOut])
def list_outreach(status: OutreachStatus | None = Query(None), db: Session = Depends(get_db)) -> list[Outreach]:
    stmt = select(Outreach).order_by(Outreach.updated_at.desc())
    if status:
        stmt = stmt.where(Outreach.status == status)
    return list(db.scalars(stmt).all())


@router.patch("", response_model=OutreachOut)
def patch_outreach(body: OutreachPatch, db: Session = Depends(get_db)) -> Outreach:
    outreach = db.get(Outreach, body.id)
    if outreach is None:
        raise HTTPException(status_code=404, detail="Outreach not found")
    for field, value in body.model_dump(exclude_unset=True, exclude={"id"}).items():
        if value is not None:
            setattr(outreach, field, value)
    db.commit()
    db.refresh(outreach)
    return outreach
