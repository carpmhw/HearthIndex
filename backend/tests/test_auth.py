from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import cli
from app.models import User, UserSession, utcnow
from tests.conftest import ADMIN


def test_status_requires_setup_on_fresh_database(anon_client):
    assert anon_client.get("/api/auth/status").json() == {
        "setup_required": True,
        "authenticated": False,
        "username": None,
    }


def test_setup_creates_admin_and_logs_in(anon_client):
    response = anon_client.post("/api/auth/setup", json=ADMIN)
    assert response.status_code == 201
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    status = anon_client.get("/api/auth/status").json()
    assert status["authenticated"] is True
    assert status["setup_required"] is False


def test_setup_rejected_when_admin_exists(client):
    response = client.post("/api/auth/setup", json={"username": "other", "password": "x" * 20})
    assert response.status_code == 409
    with Session(client.app.state.engine) as db:
        assert [u.username for u in db.scalars(select(User))] == ["admin"]


def test_setup_rejects_short_password(anon_client):
    response = anon_client.post("/api/auth/setup", json={"username": "a", "password": "short"})
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "password"


def test_password_is_not_stored_in_plain_text(client):
    with Session(client.app.state.engine) as db:
        user = db.scalar(select(User))
        assert ADMIN["password"] not in user.password_hash
        assert user.password_hash.startswith("$argon2id$")


def test_login_failure_does_not_reveal_which_field(client):
    client.post("/api/auth/logout")
    wrong_user = client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    wrong_pass = client.post("/api/auth/login", json={"username": "admin", "password": "x"})
    assert wrong_user.status_code == wrong_pass.status_code == 401
    assert wrong_user.json() == wrong_pass.json()


def test_logout_invalidates_session(client):
    token = client.cookies.get("hearthindex_session")
    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set("hearthindex_session", token)
    assert client.get("/api/auth/status").json()["authenticated"] is False


def test_login_after_logout(client):
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json=ADMIN).status_code == 200
    assert client.get("/api/auth/status").json()["authenticated"] is True


def test_session_expires_after_seven_idle_days(client):
    with Session(client.app.state.engine) as db:
        db.execute(update(UserSession).values(last_used_at=utcnow() - timedelta(days=8)))
        db.commit()
    assert client.get("/api/auth/status").json()["authenticated"] is False


def test_cli_reset_password_revokes_sessions(client, app_settings, monkeypatch):
    monkeypatch.setenv("HEARTHINDEX_DATABASE_PATH", str(app_settings.database_path))
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("brand new password\n"))
    assert cli.main(["reset-password", "--password-stdin"]) == 0
    assert client.get("/api/auth/status").json()["authenticated"] is False
    client.cookies.clear()
    assert client.post("/api/auth/login", json=ADMIN).status_code == 401
    new = {"username": "admin", "password": "brand new password"}
    assert client.post("/api/auth/login", json=new).status_code == 200
