from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import Session

from app.db import get_db
from app.services.search import SearchGroup, search

router = APIRouter(tags=["search"])


class SearchIn(BaseModel):
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class SearchOut(BaseModel):
    groups: list[SearchGroup]


# 搜尋可能帶有設備序號，將關鍵字留在請求本文以免出現在網址紀錄。
@router.post("/search")
def global_search(body: SearchIn, db: Annotated[Session, Depends(get_db)]) -> SearchOut:
    return SearchOut(groups=search(db, body.q))
