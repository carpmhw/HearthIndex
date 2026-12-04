from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


# 以環境變數（前綴 HEARTHINDEX_）設定；資料檔與前端產物位置都可覆寫，方便容器掛載 volume 與測試使用暫存目錄。
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEARTHINDEX_")

    database_path: Path = Path("data/hearthindex.db")
    static_dir: Path = Path(__file__).resolve().parent / "static"
    session_max_idle_days: int = 7
