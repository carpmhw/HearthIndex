import io
import zipfile

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import ADMIN
from tests.helpers import make_device

PDF = b"%PDF-1.7\n%test invoice\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 16


def _upload(client, device_id, name, content, description=None):
    data = {"description": description} if description else {}
    return client.post(
        f"/api/devices/{device_id}/attachments", files={"file": (name, content)}, data=data
    )


def test_upload_pdf_and_preview(client):
    nas = make_device(client, "NAS-1", "NAS")
    response = _upload(client, nas["id"], "發票.pdf", PDF, "購買發票")
    assert response.status_code == 201
    item = response.json()
    assert item["content_type"] == "application/pdf"
    assert item["description"] == "購買發票"
    assert item["previewable"] is True
    listed = client.get(f"/api/devices/{nas['id']}/attachments").json()
    assert [a["original_name"] for a in listed] == ["發票.pdf"]

    preview = client.get(f"/api/attachments/{item['id']}")
    assert preview.content == PDF
    assert preview.headers["content-disposition"].startswith("inline")
    assert preview.headers["x-content-type-options"] == "nosniff"
    download = client.get(f"/api/attachments/{item['id']}", params={"download": 1})
    assert download.headers["content-disposition"].startswith("attachment")
    assert "filename*=utf-8''" in download.headers["content-disposition"]


def test_heic_is_download_only(client):
    device = make_device(client, "手機", "行動裝置")
    item = _upload(client, device["id"], "保卡.heic", HEIC).json()
    assert item["content_type"] == "image/heic"
    assert item["previewable"] is False
    response = client.get(f"/api/attachments/{item['id']}")
    assert response.headers["content-disposition"].startswith("attachment")


def test_disguised_extension_rejected(client):
    device = make_device(client, "X")
    response = _upload(client, device["id"], "invoice.pdf", b"MZ\x90\x00 executable")
    assert response.status_code == 422


def test_too_large_is_413(client):
    device = make_device(client, "X")
    response = _upload(client, device["id"], "big.png", PNG + b"\x00" * (20 * 1024 * 1024))
    assert response.status_code == 413


def test_requires_login(anon_client):
    assert anon_client.get("/api/attachments/1").status_code == 401


def test_delete_attachment_removes_file(client, app_settings):
    device = make_device(client, "X")
    item = _upload(client, device["id"], "a.png", PNG).json()
    assert len(list(app_settings.attachments_dir.iterdir())) == 1
    assert client.delete(f"/api/attachments/{item['id']}").status_code == 204
    assert list(app_settings.attachments_dir.iterdir()) == []


def test_delete_device_removes_attachments(client, app_settings):
    phone = make_device(client, "手機 A", "行動裝置")
    _upload(client, phone["id"], "a.png", PNG)
    _upload(client, phone["id"], "b.pdf", PDF)
    assert client.delete(f"/api/devices/{phone['id']}").status_code == 204
    assert list(app_settings.attachments_dir.iterdir()) == []
    exported = client.get("/api/export/json").json()["tables"]["attachments"]
    assert exported == []


def test_orphans_cleaned_on_startup(client, app_settings, clock):
    device = make_device(client, "X")
    _upload(client, device["id"], "a.png", PNG)
    orphan = app_settings.attachments_dir / "orphan"
    orphan.write_bytes(b"x")
    with TestClient(create_app(app_settings, clock)) as second:
        second.post("/api/auth/login", json=ADMIN)
    assert not orphan.exists()
    assert len(list(app_settings.attachments_dir.iterdir())) == 1


def test_archive_groups_by_device_and_dedupes_names(client):
    nas = make_device(client, "NAS-1", "NAS")
    tv = make_device(client, "電視", "娛樂")
    make_device(client, "沒有附件")
    _upload(client, nas["id"], "發票.pdf", PDF)
    _upload(client, nas["id"], "發票.pdf", PDF)
    _upload(client, nas["id"], "標籤.png", PNG)
    _upload(client, tv["id"], "保卡.png", PNG)
    _upload(client, tv["id"], "發票.pdf", PDF)
    response = client.get("/api/export/attachments")
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert sorted(archive.namelist()) == [
        "NAS-1/標籤.png",
        "NAS-1/發票 (2).pdf",
        "NAS-1/發票.pdf",
        "電視/保卡.png",
        "電視/發票.pdf",
    ]
    assert archive.read("NAS-1/發票.pdf") == PDF


def test_json_export_contains_only_metadata(client):
    device = make_device(client, "X")
    _upload(client, device["id"], "a.pdf", PDF)
    body = client.get("/api/export/json")
    [row] = body.json()["tables"]["attachments"]
    assert row["original_name"] == "a.pdf"
    assert "test invoice" not in body.text
