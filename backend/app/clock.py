from datetime import UTC, datetime, timedelta


# 系統時鐘：排程、靜音時段與到期計算都透過它取得現在時間，測試可替換成 FakeClock。
class Clock:
    # 回傳目前的 UTC 時間（帶時區）。
    def now(self) -> datetime:
        return datetime.now(UTC)


# 測試用時鐘：時間固定，需要時手動前進。
class FakeClock(Clock):
    def __init__(self, start: datetime) -> None:
        self.current = start

    # 回傳目前設定的假時間。
    def now(self) -> datetime:
        return self.current

    # 讓時間前進指定長度。
    def advance(self, delta: timedelta) -> None:
        self.current += delta
