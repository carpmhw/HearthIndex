from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import Ref
from app.services import address_review
from app.services.address_review import AddressIssue, replace_ip

router = APIRouter(prefix="/address-reviews", tags=["access"])
DbSession = Annotated[Session, Depends(get_db)]

Kind = Literal["route", "location"]
Field = Literal["url", "internal_address", "upstream"]


class Candidate(BaseModel):
    ip: str
    # 換成此 IP 後的完整位址，供確認前預覽
    value: str


class IssueOut(BaseModel):
    kind: Kind
    record_id: int
    field: Field
    value: str
    ip: str
    device: Ref
    candidates: list[Candidate]
    held: bool
    # 紀錄所在：存取網址，或「站台:Port Location 路徑」
    context: str
    scope: Literal["internal", "external"] | None


class IssueRef(BaseModel):
    kind: Kind
    record_id: int
    field: Field


class ApplyIn(IssueRef):
    ip: str


# 差異輸出；網址欄位的預覽以 IP 換成候選後的完整網址呈現
def issue_out(issue: AddressIssue) -> IssueOut:
    return IssueOut(
        kind=issue.kind,
        record_id=issue.record_id,
        field=issue.field,
        value=issue.value,
        ip=issue.ip,
        device=Ref(id=issue.device.id, name=issue.device.name),
        candidates=[Candidate(ip=ip, value=replace_ip(issue.value, ip)) for ip in issue.candidates],
        held=issue.held,
        context=issue.context,
        scope=issue.scope,
    )


# 目前的 IP 差異；預設不列已保留原值的，include_held 時一併列出（可手動更新）
@router.get("", response_model=list[IssueOut])
def list_issues(db: DbSession, include_held: bool = False) -> list[IssueOut]:
    return [issue_out(i) for i in address_review.find_issues(db, include_held)]


# 保留原值：同一差異不再提示，位址不變
@router.post("/hold", response_model=IssueOut)
def hold_issue(body: IssueRef, db: DbSession) -> IssueOut:
    issue = address_review.current_issue(db, body.kind, body.record_id, body.field)
    address_review.hold(db, issue)
    issue.held = True
    return issue_out(issue)


# 確認以候選 IP 更新本機紀錄（只換主機 IP）；不會改動外部系統
@router.post("/apply", status_code=200)
def apply_issue(body: ApplyIn, db: DbSession) -> dict:
    issue = address_review.current_issue(db, body.kind, body.record_id, body.field)
    address_review.apply(db, issue, body.ip)
    return {"ok": True}
