from fastapi.testclient import TestClient

from app.main import create_app
from app.runtime import NOTIFIER_JOB, REMINDER_JOB, SCAN_JOB
from tests.conftest import ADMIN


def test_scheduler_jobs_follow_settings(app_settings, clock):
    app_settings.scheduler_enabled = True
    with TestClient(create_app(app_settings, clock)) as client:
        scheduler = client.app.state.runtime.scheduler
        assert {j.id for j in scheduler.get_jobs()} >= {SCAN_JOB, REMINDER_JOB, NOTIFIER_JOB}
        assert scheduler.get_job(SCAN_JOB).next_run_time is None  # 預設關閉 → 暫停

        client.post("/api/auth/setup", json=ADMIN)
        settings = client.get("/api/scan/settings").json()
        client.put("/api/scan/settings", json={**settings, "enabled": True, "interval_minutes": 10})
        job = scheduler.get_job(SCAN_JOB)
        assert job.next_run_time is not None
        assert job.trigger.interval.total_seconds() == 600

        client.put("/api/scan/settings", json={**settings, "enabled": False})
        assert scheduler.get_job(SCAN_JOB).next_run_time is None

        reminder = client.get("/api/reminders/settings").json()
        client.put("/api/reminders/settings", json={**reminder, "daily_check_time": "07:30"})
        trigger = str(scheduler.get_job(REMINDER_JOB).trigger)
        assert "hour='7'" in trigger and "minute='30'" in trigger
