import ipaddress
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Interface, IpAssignment, ScanRun
from app.services import scanning

router = APIRouter(tags=["scan"])
DbSession = Annotated[Session, Depends(get_db)]


class ScanSettingsIO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    enabled: bool
    interval_minutes: Literal[10, 30, 60]
    cidrs: list[str] = Field(min_length=1, max_length=16)
    tool: Literal["arp-scan", "nmap"]
    offline_threshold: int = Field(ge=1, le=10)

    # 每個網段都必須是合法 IPv4 CIDR（主機位元為 0），並統一成標準寫法。
    @field_validator("cidrs")
    @classmethod
    def _valid_cidrs(cls, values: list[str]) -> list[str]:
        normalized = []
        for value in values:
            try:
                normalized.append(str(ipaddress.IPv4Network(value.strip())))
            except ValueError:
                raise ValueError(f"網段格式不正確：{value}") from None
        return list(dict.fromkeys(normalized))


class ScanRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    started_at: datetime
    duration_ms: int
    trigger: str
    found_count: int
    new_count: int
    error: str | None


class IpAnomaly(BaseModel):
    assignment_id: int
    device_id: int
    device_name: str
    ip: str
    observed_ip: str


@router.get("/scan/settings", response_model=ScanSettingsIO)
def get_settings(db: DbSession) -> ScanSettingsIO:
    return ScanSettingsIO.model_validate(scanning.get_settings(db))


# 更新掃描設定並立即套用到排程（頻率、暫停或恢復），不需重啟。
@router.put("/scan/settings", response_model=ScanSettingsIO)
def update_settings(body: ScanSettingsIO, request: Request, db: DbSession) -> ScanSettingsIO:
    settings = scanning.get_settings(db)
    for key, value in body.model_dump().items():
        setattr(settings, key, value)
    db.commit()
    request.app.state.runtime.apply_scan_settings(body.enabled, body.interval_minutes)
    return ScanSettingsIO.model_validate(settings)


# 立即掃描：不受開關影響；已有掃描進行中時回 409。同步執行，完成後回傳本次紀錄。
@router.post("/scan/run", response_model=ScanRunOut)
def run_now(request: Request) -> ScanRunOut:
    return ScanRunOut.model_validate(request.app.state.runtime.scan("manual"))


@router.get("/scan/runs", response_model=list[ScanRunOut])
def list_runs(db: DbSession, limit: int = 50) -> list[ScanRunOut]:
    runs = db.scalars(select(ScanRun).order_by(ScanRun.started_at.desc()).limit(limit))
    return [ScanRunOut.model_validate(r) for r in runs]


# 觀測 IP 與保留 IP 不符的配置；首頁「IP 異常」區塊使用。
@router.get("/ip-anomalies", response_model=list[IpAnomaly])
def ip_anomalies(db: DbSession) -> list[IpAnomaly]:
    rows = db.scalars(
        select(IpAssignment)
        .where(IpAssignment.observed_ip.is_not(None), IpAssignment.observed_ip != IpAssignment.ip)
        .options(selectinload(IpAssignment.interface).selectinload(Interface.device))
        .order_by(IpAssignment.ip_int)
    )
    return [
        IpAnomaly(
            assignment_id=a.id,
            device_id=a.interface.device_id,
            device_name=a.interface.device.name,
            ip=a.ip,
            observed_ip=a.observed_ip,
        )
        for a in rows
    ]
