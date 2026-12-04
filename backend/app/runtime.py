"""背景工作的執行環境：掃描、每日到期檢查、通知發送共用同一個排程器與時鐘。

排程器使用 APScheduler 的 BackgroundScheduler（執行緒）：工作內容都是同步的資料庫與子程序操作，
不需要 asyncio。排程器只能有一份，因此 uvicorn 必須單一 worker。
"""

import logging
import threading
from datetime import time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session, sessionmaker

from app.clock import Clock
from app.config import Settings
from app.errors import AppError
from app.models import ScanRun
from app.services import notifications, reminders, scanning

log = logging.getLogger(__name__)

SCAN_JOB = "scan"
REMINDER_JOB = "daily-reminders"
NOTIFIER_JOB = "notifier"
NOTIFIER_INTERVAL_SECONDS = 30


class Runtime:
    def __init__(self, settings: Settings, clock: Clock, session_factory: sessionmaker[Session]):
        self.settings = settings
        self.clock = clock
        self.session_factory = session_factory
        self.tz = ZoneInfo(settings.timezone)
        self.channel = notifications.build_channel(settings)
        self.scheduler: BackgroundScheduler | None = None
        # 同一時間只允許一個掃描；排程與手動觸發共用這把鎖。
        self._scan_lock = threading.Lock()

    # 執行一次掃描；已有掃描進行中時拋出 409（手動）或直接略過（排程）。
    def scan(self, trigger: str) -> ScanRun:
        if not self._scan_lock.acquire(blocking=False):
            raise AppError(409, "scan_in_progress", "已有掃描正在執行")
        try:
            with self.session_factory() as db:
                settings = scanning.get_settings(db)
                scanner = scanning.build_scanner(settings.tool, self.settings.scanner_fixture)
                return scanning.run_scan(db, scanner, self.clock, trigger, self.settings.oui_path)
        finally:
            self._scan_lock.release()

    # 排程掃描：開關關閉時不執行（排程本身也會暫停，這裡是雙重保險）。
    def scheduled_scan(self) -> None:
        with self.session_factory() as db:
            if not scanning.get_settings(db).enabled:
                return
        try:
            self.scan("schedule")
        except AppError:
            log.info("上一次掃描尚未結束，略過本次排程")

    # 送出到期的待發送通知。
    def deliver_notifications(self) -> None:
        with self.session_factory() as db:
            notifications.deliver_due(db, self.channel, self.clock.now(), self.tz)

    # 每日工作：到期檢查，並順帶清除超過保留期限的掃描與通知紀錄。
    def daily_check(self) -> int:
        with self.session_factory() as db:
            now = self.clock.now()
            sent = reminders.run_daily_check(db, now, self.tz)
            scanning.purge_old(db, now)
            notifications.purge_old(db, now)
            db.commit()
        self.deliver_notifications()
        return sent

    # 開機補做：今天已過檢查時間但還沒檢查過時立即執行一次。
    def catch_up(self) -> bool:
        with self.session_factory() as db:
            check_time = time.fromisoformat(reminders.get_settings(db).daily_check_time)
            now = self.clock.now()
            due = now.astimezone(self.tz).time() >= check_time
            if not due or reminders.ran_today(db, now, self.tz):
                return False
        self.daily_check()
        return True

    # 啟動排程器並依資料庫設定建立工作；啟動後立即在背景做一次開機補做。
    def start(self) -> None:
        if not self.settings.scheduler_enabled:
            return
        self.scheduler = BackgroundScheduler(timezone=self.tz)
        self.scheduler.add_job(
            self.deliver_notifications,
            IntervalTrigger(seconds=NOTIFIER_INTERVAL_SECONDS),
            id=NOTIFIER_JOB,
            max_instances=1,
            coalesce=True,
        )
        with self.session_factory() as db:
            scan_settings = scanning.get_settings(db)
            reminder_settings = reminders.get_settings(db)
            self.scheduler.add_job(
                self.scheduled_scan,
                IntervalTrigger(minutes=scan_settings.interval_minutes),
                id=SCAN_JOB,
                max_instances=1,
                coalesce=True,
            )
            if not scan_settings.enabled:
                self.scheduler.pause_job(SCAN_JOB)
            self.scheduler.add_job(
                self.daily_check,
                self._cron(reminder_settings.daily_check_time),
                id=REMINDER_JOB,
                max_instances=1,
                coalesce=True,
            )
        self.scheduler.add_job(self.catch_up, id="catch-up")
        self.scheduler.start()

    # 每日檢查時間（HH:MM）轉成以系統時區解讀的 cron 觸發器。
    def _cron(self, hhmm: str) -> CronTrigger:
        hour, minute = hhmm.split(":")
        return CronTrigger(hour=int(hour), minute=int(minute), timezone=self.tz)

    # 掃描設定變更後立即生效：調整頻率，並依開關暫停或恢復排程。
    def apply_scan_settings(self, enabled: bool, interval_minutes: int) -> None:
        if self.scheduler is None:
            return
        self.scheduler.reschedule_job(SCAN_JOB, trigger=IntervalTrigger(minutes=interval_minutes))
        if enabled:
            self.scheduler.resume_job(SCAN_JOB)
        else:
            self.scheduler.pause_job(SCAN_JOB)

    # 每日檢查時間變更後立即生效。
    def apply_reminder_time(self, hhmm: str) -> None:
        if self.scheduler is None:
            return
        self.scheduler.reschedule_job(REMINDER_JOB, trigger=self._cron(hhmm))

    # 應用程式關閉時停止排程器，不等待執行中的工作。
    def shutdown(self) -> None:
        if self.scheduler is not None:
            self.scheduler.shutdown(wait=False)
