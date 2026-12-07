from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Outreach, UserProfile
from ..session import session_id

router = APIRouter(tags=["me"])


class DeletedOut(BaseModel):
    profiles: int
    outreach: int


@router.delete("/me", response_model=DeletedOut)
def delete_my_data(db: Session = Depends(get_db), sid: str = Depends(session_id)) -> DeletedOut:
    """Delete this session's profile and outreach. Founders and startups are shared and stay."""
    outreach = db.execute(delete(Outreach).where(Outreach.session_id == sid)).rowcount
    profiles = db.execute(delete(UserProfile).where(UserProfile.session_id == sid)).rowcount
    db.commit()
    return DeletedOut(profiles=profiles, outreach=outreach)
