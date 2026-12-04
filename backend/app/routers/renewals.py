from datetime import date
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import Device, Renewal
from app.schemas import OptionalLongText, Ref
from app.services import reminders

router = APIRouter(prefix="/renewals", tags=["renewals"])
DbSession = Annotated[Session, Depends(get_db)]

RenewalKind = Literal["domain", "vps", "certificate", "subscription"]


class RenewalIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    kind: RenewalKind
    device_id: int | None = None
    due_date: date
    cost: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=8)
    # 未指定時依類型帶入預設提醒天數。
    reminder_days: list[Annotated[int, Field(ge=1, le=365)]] | None = None
    auto_renew: bool = False
    notes: OptionalLongText = None

    # 提醒天數不可重複。
    @model_validator(mode="after")
    def _unique_days(self) -> Self:
        if self.reminder_days is not None and len(set(self.reminder_days)) != len(
            self.reminder_days
        ):
            raise ValueError("提醒天數不可重複")
        return self


class RenewalOut(BaseModel):
    id: int
    name: str
    kind: RenewalKind
    kind_label: str
    device: Ref | None
    due_date: date
    days_left: int
    cost: float | None
    currency: str | None
    reminder_days: list[int]
    auto_renew: bool
    notes: str | None


# 輸出時以系統時區的今天計算剩餘天數（過期為負數）。
def _out(db: Session, renewal: Renewal, request: Request) -> RenewalOut:
    runtime = request.app.state.runtime
    today = runtime.clock.now().astimezone(runtime.tz).date()
    device = db.get(Device, renewal.device_id) if renewal.device_id else None
    return RenewalOut(
        id=renewal.id,
        name=renewal.name,
        kind=renewal.kind,
        kind_label=reminders.RENEWAL_KINDS[renewal.kind],
        device=Ref(id=device.id, name=device.name) if device else None,
        due_date=renewal.due_date,
        days_left=(renewal.due_date - today).days,
        cost=renewal.cost,
        currency=renewal.currency,
        reminder_days=sorted(renewal.reminder_days, reverse=True),
        auto_renew=renewal.auto_renew,
        notes=renewal.notes,
    )


# 寫入欄位；關聯設備必須存在，提醒天數未指定時依類型帶預設值。
def _apply(db: Session, renewal: Renewal, body: RenewalIn) -> None:
    if body.device_id is not None and db.get(Device, body.device_id) is None:
        raise AppError(422, "invalid_reference", "指定的設備不存在", field="device_id")
    data = body.model_dump()
    if body.reminder_days is None:
        data["reminder_days"] = list(reminders.DEFAULT_REMINDER_DAYS[body.kind])
    for key, value in data.items():
        setattr(renewal, key, value)


# 依到期日由近到遠排序，可依類型篩選。
@router.get("", response_model=list[RenewalOut])
def list_renewals(
    request: Request, db: DbSession, kind: RenewalKind | None = None
) -> list[RenewalOut]:
    query = select(Renewal).order_by(Renewal.due_date, Renewal.name)
    if kind:
        query = query.where(Renewal.kind == kind)
    return [_out(db, r, request) for r in db.scalars(query)]


@router.post("", response_model=RenewalOut, status_code=201)
def create_renewal(body: RenewalIn, request: Request, db: DbSession) -> RenewalOut:
    renewal = Renewal()
    _apply(db, renewal, body)
    db.add(renewal)
    db.commit()
    return _out(db, renewal, request)


@router.put("/{renewal_id}", response_model=RenewalOut)
def update_renewal(renewal_id: int, body: RenewalIn, request: Request, db: DbSession) -> RenewalOut:
    renewal = get_or_404(db, Renewal, renewal_id, "到期項目")
    _apply(db, renewal, body)
    db.commit()
    return _out(db, renewal, request)


@router.delete("/{renewal_id}", status_code=204)
def delete_renewal(renewal_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, Renewal, renewal_id, "到期項目"))
    db.commit()
