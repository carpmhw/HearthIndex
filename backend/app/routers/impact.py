from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import impact as impact_service
from app.services.impact import ImpactOut, SourceKind

router = APIRouter(prefix="/impact", tags=["impact"])


# 單一來源停機的影響估算；只讀登記的關係，不探測外部系統。
@router.get("/{kind}/{source_id}", response_model=ImpactOut)
def impact(kind: SourceKind, source_id: int, db: Annotated[Session, Depends(get_db)]) -> ImpactOut:
    return impact_service.analyze(db, kind, source_id)
