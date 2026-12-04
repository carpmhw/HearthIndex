from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


# 以環境變數（前綴 HEARTHINDEX_）設定；資料檔與前端產物位置都可覆寫，方便容器掛載 volume 與測試使用暫存目錄。
# Telegram 憑證只從環境變數讀取，刻意不進資料庫，符合「系統不存機密」。
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEARTHINDEX_")

    database_path: Path = Path("data/hearthindex.db")
    static_dir: Path = Path(__file__).resolve().parent / "static"
    session_max_idle_days: int = 7
    # 每日檢查時間、靜音時段與剩餘天數都以此時區計算。
    timezone: str = "Asia/Taipei"

    # 背景排程（掃描、每日到期檢查、通知發送）；測試關閉以便以假時鐘手動觸發。
    scheduler_enabled: bool = True
    # 由映像建置時從 IEEE 下載轉換的 MAC 前綴對照檔；不存在時廠牌一律顯示為未知。
    oui_path: Path = Path(__file__).resolve().parent / "data" / "oui.tsv"

    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None
    telegram_api_base: str = "https://api.telegram.org"
    # 通知內的系統連結前綴，例如 http://192.168.50.10:8470
    base_url: str = ""

    # 附件檔案放在資料檔同一目錄下，備份資料 volume 即同時備份附件。
    @property
    def attachments_dir(self) -> Path:
        return self.database_path.parent / "attachments"

    # 僅供端對端測試：以 JSON 檔取代真實掃描結果、以檔案取代 Telegram，正式部署不應設定。
    scanner_fixture: Path | None = None
    notify_fixture: Path | None = None
