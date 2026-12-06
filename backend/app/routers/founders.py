from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Founder
from ..schemas import FounderDetail

router = APIRouter(prefix="/founders", tags=["founders"])


@router.get("/{founder_id}", response_model=FounderDetail)
def get_founder(founder_id: int, db: Session = Depends(get_db)) -> FounderDetail:
    founder = db.get(Founder, founder_id)
    if founder is None:
        raise HTTPException(status_code=404, detail="Founder not found")
    return FounderDetail.model_validate(founder)
