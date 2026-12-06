import os

import pytest

from app.main import create_app


def test_health_returns_ok_without_business_data(anon_client):
    response = anon_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_deep_frontend_path_serves_index(anon_client):
    response = anon_client.get("/devices/12")
    assert response.status_code == 200
    assert "HearthIndex" in response.text


def test_unknown_api_path_is_json_404(anon_client):
    response = anon_client.get("/api/unknown")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_static_path_traversal_is_not_served(anon_client):
    response = anon_client.get("/..%2F..%2Fetc%2Fpasswd")
    assert "root:" not in response.text


def test_static_manifest_has_manifest_content_type(anon_client, app_settings):
    (app_settings.static_dir / "manifest.webmanifest").write_text('{"name":"HearthIndex"}')
    (app_settings.static_dir / "apple-touch-icon.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    manifest = anon_client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    icon = anon_client.get("/apple-touch-icon.png")
    assert icon.headers["content-type"] == "image/png"


@pytest.mark.skipif(os.geteuid() == 0, reason="root 不受檔案權限限制")
def test_unwritable_data_dir_fails_with_actionable_message(app_settings, tmp_path):
    data_dir = tmp_path / "readonly-data"
    data_dir.mkdir()
    data_dir.chmod(0o555)
    settings = app_settings.model_copy(update={"database_path": data_dir / "hearthindex.db"})
    try:
        with pytest.raises(RuntimeError) as excinfo:
            create_app(settings)
    finally:
        data_dir.chmod(0o755)
    message = str(excinfo.value)
    assert str(data_dir) in message
    assert f"uid {os.getuid()}" in message
    assert "chown" in message
