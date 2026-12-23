"""首頁近期活動：把設備建立與設定版本合成一條時間軸。

只收使用者主動建立的紀錄；掃描會更新設備的 updated_at 與在線狀態，因此不以「最近更新」當作活動。
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConfigSnapshot, Device, NginxSite, Tunnel

ACTIVITY_LIMIT = 5


@dataclass
class Activity:
    kind: Literal["device", "nginx", "tunnel"]
    # 設備或設定版本本身的 id，與 kind 合起來才唯一
    id: int
    name: str
    created_at: datetime
    link: str


# 最近五筆活動：時間新到舊，同時刻依種類、再依較新的 id，每次讀取順序都相同。
# 各來源先各取五筆再合併。設定版本以 join 排除擁有者已刪除的紀錄，且只查名稱與時間，不讀出設定內容。
def recent_activity(db: Session) -> list[Activity]:
    devices = db.execute(
        select(Device.id, Device.name, Device.created_at)
        .order_by(Device.created_at.desc(), Device.id.desc())
        .limit(ACTIVITY_LIMIT)
    )
    items = [Activity("device", i, name, at, f"/devices/{i}") for i, name, at in devices]
    for kind, owner_type, owner_id, owner_name, path in (
        ("nginx", "nginx_site", NginxSite.id, NginxSite.server_name, "/nginx-sites"),
        ("tunnel", "tunnel", Tunnel.id, Tunnel.name, "/tunnels"),
    ):
        versions = db.execute(
            select(ConfigSnapshot.id, owner_name, ConfigSnapshot.created_at, owner_id)
            .join_from(ConfigSnapshot, owner_id.class_, ConfigSnapshot.owner_id == owner_id)
            .where(ConfigSnapshot.owner_type == owner_type)
            .order_by(ConfigSnapshot.created_at.desc(), ConfigSnapshot.id.desc())
            .limit(ACTIVITY_LIMIT)
        )
        items += [Activity(kind, i, name, at, f"{path}/{owner}") for i, name, at, owner in versions]
    items.sort(key=lambda a: (a.kind, -a.id))
    items.sort(key=lambda a: a.created_at, reverse=True)
    return items[:ACTIVITY_LIMIT]
