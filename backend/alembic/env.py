from alembic import context
from app import models  # noqa: F401  註冊所有模型到 metadata，供 autogenerate 比對
from app.config import Settings
from app.db import Base, make_engine

config = context.config
target_metadata = Base.metadata


# 優先使用呼叫端傳入的連線（應用啟動與測試），否則依環境設定自行建立引擎（命令列 autogenerate 用）。
def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    engine = make_engine(Settings().database_path)
    with engine.begin() as conn:
        _run(conn)


# SQLite 需 render_as_batch 才能在遷移中修改欄位與約束。
def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations_online()
