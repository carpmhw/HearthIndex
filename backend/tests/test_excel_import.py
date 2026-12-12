from pathlib import Path

from app.services.excel_import import parse_purchase_date
from tests.helpers import make_device, make_interface, type_id

SAMPLE = Path(__file__).parent / "fixtures" / "sample.xlsx"


def _parse(client):
    with SAMPLE.open("rb") as fh:
        response = client.post("/api/import/excel/parse", files={"file": ("sample.xlsx", fh)})
    assert response.status_code == 200, response.text
    return {s["name"]: s for s in response.json()}


def _rows(sheets, device_sheet_type=None):
    rows = []
    for sheet in sheets.values():
        for number, cells in zip(sheet["row_numbers"], sheet["rows"], strict=True):
            row = {
                "sheet": sheet["name"],
                "row_number": number,
                "type_id": sheet["default_type_id"] or device_sheet_type,
            }
            for field, value in zip(sheet["mapping"], cells, strict=True):
                if field:
                    row[field] = value
            rows.append(row)
    return rows


def _by_name(rows, results):
    return {row["name"]: result for row, result in zip(rows, results, strict=True)}


def test_parse_maps_headers_and_sheet_types(client):
    sheets = _parse(client)
    assert list(sheets) == ["行動裝置", "IoT", "娛樂", "設備"]
    assert sheets["IoT"]["mapping"] == [
        "name",
        "mac",
        "ip",
        "notes",
        "purchase_date",
        "purchase_source",
    ]
    assert sheets["行動裝置"]["default_type_id"] == type_id(client, "行動裝置")
    assert sheets["設備"]["default_type_id"] is None
    assert len(sheets["娛樂"]["rows"]) == 1  # 空白列被略過
    assert sheets["行動裝置"]["rows"][0][4] == "2023-03-05"


def test_rejects_non_xlsx(client):
    response = client.post("/api/import/excel/parse", files={"file": ("a.csv", b"a,b")})
    assert response.status_code == 422


def test_rejects_corrupt_xlsx(client):
    response = client.post("/api/import/excel/parse", files={"file": ("a.xlsx", b"garbage")})
    assert response.status_code == 422


def test_preview_flags_problems(client):
    rows = _rows(_parse(client))
    results = _by_name(rows, client.post("/api/import/excel/preview", json={"rows": rows}).json())
    codes = {name: [i["code"] for i in r["issues"]] for name, r in results.items()}
    assert codes["路由器"] == ["missing_type"]
    assert codes["燈泡"] == ["mac_duplicate_in_file"]
    assert codes["手機 A"] == []
    assert results["智慧插座"]["purchase_date_precision"] == "year"
    assert results["平板 B"]["purchase_date"] == "2022-08-01"
    assert results["平板 B"]["purchase_date_precision"] == "month"
    assert results["客廳電視"]["purchase_date_precision"] == "day"
    assert results["門鈴"]["purchase_date_precision"] == "unknown"
    assert results["門鈴"]["notes"].endswith("購買日原文：大概前年")


def test_preview_flags_existing_mac(client):
    existing = make_device(client, "舊插座", "IoT")
    make_interface(client, existing["id"], mac="3C:22:FB:00:00:03")
    rows = _rows(_parse(client), type_id(client, "NAS"))
    results = _by_name(rows, client.post("/api/import/excel/preview", json={"rows": rows}).json())
    assert results["智慧插座"]["issues"][0]["message"] == "MAC 已存在：舊插座"


def test_commit_imports_selected_rows(client):
    rows = [r for r in _rows(_parse(client), type_id(client, "NAS")) if r["name"] != "燈泡"]
    response = client.post("/api/import/excel/commit", json={"rows": rows})
    assert response.json() == {"imported": 7}
    devices = {d["name"]: d for d in client.get("/api/devices").json()}
    assert devices["手機 A"]["confidence"] == "estimated"
    assert devices["手機 A"]["serial_number_reason"] is None
    assert devices["手機 A"]["purchase_date_unavailable"] is False
    nic = devices["手機 A"]["interfaces"][0]
    assert nic["mac"] == "A4:83:E7:00:00:01"
    assert nic["ip_assignments"][0]["ip"] == "192.168.50.50"
    assert nic["ip_assignments"][0]["kind"] == "dhcp_reservation"
    doorbell = devices["門鈴"]["interfaces"][0]
    assert doorbell["mac"] is None
    assert doorbell["ip_assignments"][0]["ip"] == "192.168.50.101"


def test_commit_rolls_back_on_conflict(client):
    rows = [r for r in _rows(_parse(client), type_id(client, "NAS")) if r["name"] != "燈泡"]
    other = make_device(client, "搶先登記", "IoT")
    make_interface(client, other["id"], mac="A4:83:E7:00:00:01")
    response = client.post("/api/import/excel/commit", json={"rows": rows})
    assert response.status_code == 409
    names = [d["name"] for d in client.get("/api/devices").json()]
    assert names == ["搶先登記"]


def test_parse_purchase_date_formats():
    assert parse_purchase_date("2019") == (parse_purchase_date("2019")[0], "year")
    assert parse_purchase_date("2019年5月")[1] == "month"
    assert parse_purchase_date("2019.05.03")[1] == "day"
    assert parse_purchase_date("2019-13-40") == (None, "unknown")
    assert parse_purchase_date("") == (None, "unknown")
