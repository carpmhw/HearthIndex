"""待確認設備：網卡登記了某個 MAC 後，把對應的待確認紀錄結案為已綁定。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DiscoveredHost


# MAC 被登記到網卡時呼叫（手動新增網卡、從待確認登記或綁定、Excel 匯入），讓待確認紀錄自動結案。
def mark_bound(db: Session, mac: str | None, interface_id: int) -> None:
    if mac is None:
        return
    host = db.scalar(select(DiscoveredHost).where(DiscoveredHost.mac == mac))
    if host is not None:
        host.status = "bound"
        host.interface_id = interface_id
