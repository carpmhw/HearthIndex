import csv
import io
import json
import zipfile

from app.db import Base
from app.models import NON_BUSINESS_TABLES
from tests.helpers import make_device, make_interface

BUSINESS = {t.name for t in Base.metadata.sorted_tables} - NON_BUSINESS_TABLES


def test_json_export_contains_all_business_tables(client):
    nas = make_device(client, "NAS-1", "NAS", attributes={"bay_count": 4})
    make_interface(client, nas["id"], mac="00:11:32:00:00:06")
    response = client.get("/api/export/json")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    data = response.json()
    assert set(data["tables"]) == BUSINESS
    assert {"devices", "device_types", "interfaces", "networks", "ip_assignments"} <= BUSINESS
    assert data["schema_version"]
    assert data["tables"]["devices"][0]["attributes"] == {"bay_count": 4}


def test_json_export_excludes_credentials(client):
    body = client.get("/api/export/json").text
    assert "argon2" not in body
    assert "users" not in json.loads(body)["tables"]
    assert "sessions" not in json.loads(body)["tables"]


def test_csv_export_zip(client):
    make_device(client, "客廳電視", "娛樂", attributes={})
    response = client.get("/api/export/csv")
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert set(archive.namelist()) == {f"{name}.csv" for name in BUSINESS}
    raw = archive.read("devices.csv")
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0]["name"] == "客廳電視"
    assert rows[0]["attributes"] == "{}"
    types = list(csv.DictReader(io.StringIO(archive.read("device_types.csv").decode("utf-8-sig"))))
    ups = next(r for r in types if r["name"] == "UPS")
    assert json.loads(ups["field_definitions"])[1]["key"] == "battery_replaced_on"


def test_unavailable_export(client):
    make_device(client, "舊設備", serial_number_reason="none", purchase_date_unavailable=True)
    device = client.get("/api/export/json").json()["tables"]["devices"][0]
    assert device["serial_number_reason"] == "none"
    assert device["purchase_date_unavailable"] is True
    assert device["serial_number"] is device["purchase_date"] is None
    with zipfile.ZipFile(io.BytesIO(client.get("/api/export/csv").content)) as archive:
        row = next(csv.DictReader(io.StringIO(archive.read("devices.csv").decode("utf-8-sig"))))
    assert row["serial_number_reason"] == "none"
    assert row["purchase_date_unavailable"].lower() == "true"
    assert row["serial_number"] == row["purchase_date"] == ""


def test_export_requires_login(anon_client):
    assert anon_client.get("/api/export/json").status_code == 401
    assert anon_client.get("/api/export/csv").status_code == 401


def test_json_export_includes_icons(client):
    make_device(client, "門鈴", "IoT", icon_override="doorbell")
    tables = client.get("/api/export/json").json()["tables"]
    assert tables["devices"][0]["icon"] == "doorbell"
    assert {t["name"]: t["icon"] for t in tables["device_types"]}["路由器"] == "router"
