"""設定快照：Nginx 站台與 Tunnel 共用。內容與最新一版相同時不新增，保留完整修改歷史。"""

import hashlib
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import ConfigSnapshot
from app.services.secrets_guard import ensure_no_secret


# 取得某個擁有者的快照，由新到舊。
def history(db: Session, owner_type: str, owner_id: int) -> list[ConfigSnapshot]:
    return list(
        db.scalars(
            select(ConfigSnapshot)
            .where(ConfigSnapshot.owner_type == owner_type, ConfigSnapshot.owner_id == owner_id)
            .order_by(ConfigSnapshot.created_at.desc(), ConfigSnapshot.id.desc())
        )
    )


# 最新一版快照（沒有時為 None）；其建立時間即「修改時間」。
def latest(db: Session, owner_type: str, owner_id: int) -> ConfigSnapshot | None:
    rows = history(db, owner_type, owner_id)
    return rows[0] if rows else None


# 存檔：先做機密偵測，內容與最新一版相同時不新增並回傳既有那筆。
def save(
    db: Session, owner_type: str, owner_id: int, content: str, now: datetime
) -> ConfigSnapshot:
    ensure_no_secret(content, "content")
    digest = hashlib.sha256(content.encode()).hexdigest()
    current = latest(db, owner_type, owner_id)
    if current is not None and current.content_sha256 == digest:
        return current
    snapshot = ConfigSnapshot(
        owner_type=owner_type,
        owner_id=owner_id,
        content=content,
        content_sha256=digest,
        created_at=now,
    )
    db.add(snapshot)
    db.flush()
    return snapshot


# 刪除擁有者時一併刪除其快照（多型參照沒有外鍵可串聯）。
def delete_all(db: Session, owner_type: str, owner_id: int) -> None:
    db.execute(
        delete(ConfigSnapshot).where(
            ConfigSnapshot.owner_type == owner_type, ConfigSnapshot.owner_id == owner_id
        )
    )
