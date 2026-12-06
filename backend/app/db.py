import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Request
from sqlalchemy import DateTime, Engine, MetaData, TypeDecorator, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.errors import not_found

# 固定命名規則讓 Alembic 在 SQLite batch 模式下能以名稱找到並重建約束。
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


# SQLite 不保存時區，讀回會變成 naive；此型別寫入前轉成 UTC、讀出時補回 UTC，讓程式內一律是 aware datetime。
class UTCDateTime(TypeDecorator[datetime]):
    impl = DateTime
    cache_ok = True

    # 寫入前統一轉為不帶時區的 UTC 值。
    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        return value.astimezone(UTC).replace(tzinfo=None)

    # 讀出後補上 UTC 時區。
    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


# 所有 ORM 模型的共同基底；metadata 也供匯出功能列舉業務資料表。
class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# 建立 SQLite 引擎並在每條連線開啟外鍵與 WAL；SQLite 預設不檢查外鍵，RESTRICT／CASCADE 全靠這個 pragma。
# 先確認資料目錄可寫：容器以非 root 執行，bind mount 的主機資料夾常屬於別的使用者，
# 否則 SQLite 只會在遷移時丟出看不出原因的「unable to open database file」。
# WAL 需要在同目錄建立 -wal／-shm 檔，所以檢查目錄而不只是資料檔。
def make_engine(database_path: Path) -> Engine:
    data_dir = database_path.parent
    data_dir.mkdir(parents=True, exist_ok=True)
    if not os.access(data_dir, os.W_OK) or (
        database_path.exists() and not os.access(database_path, os.W_OK)
    ):
        raise RuntimeError(
            f"資料目錄 {data_dir} 無法寫入：目前以 uid {os.getuid()} 執行。"
            f"若以 bind mount 掛載主機資料夾，請在主機執行 sudo chown -R {os.getuid()}:{os.getuid()} <主機資料夾>，"
            "或改用 docker-compose.yml 的具名 volume。"
        )
    engine = create_engine(f"sqlite:///{database_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


# FastAPI dependency：每個請求一個 Session，由路由自行 commit；例外時自動 rollback。
def get_db(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] = request.app.state.session_factory
    with factory() as session:
        yield session


# 依主鍵取得資料，不存在時拋出 404；各路由共用以統一訊息。
def get_or_404[T](db: Session, model: type[T], ident: int, entity: str) -> T:
    obj = db.get(model, ident)
    if obj is None:
        raise not_found(entity)
    return obj
