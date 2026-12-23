"""設備批次操作：預覽只讀不寫；套用時任何一筆失效都不得留下部分變更。"""

import sqlite3

import pytest

from tests.helpers import make_device

PREVIEW = "/api/devices/batch/preview"
APPLY = "/api/devices/batch/apply"


# 清單畫面送出的設備識別：ID 加建立時間。
def target(device: dict) -> dict:
    return {"id": device["id"], "created_at": device["created_at"]}


# 送出預覽並回傳逐台結果。
def preview(client, devices: list[dict], operation: str, value) -> list[dict]:
    body = {"targets": [target(d) for d in devices], "operation": operation, "value": value}
    response = client.post(PREVIEW, json=body)
    assert response.status_code == 200, response.text
    return response.json()


# 以預覽結果組出套用內容，與畫面流程相同。
def apply_body(client, devices: list[dict], operation: str, value) -> dict:
    rows = preview(client, devices, operation, value)
    targets = [{**target(d), "before": r["before"]} for d, r in zip(devices, rows, strict=True)]
    return {"targets": targets, "operation": operation, "value": value}


# 直接讀資料庫檔案的設備資料，確認內容（含 updated_at）沒有任何變動。
def stored(client) -> list[tuple]:
    with sqlite3.connect(client.app.state.settings.database_path) as db:
        return db.execute("SELECT * FROM devices ORDER BY id").fetchall()


def test_preview_requires_login(anon_client):
    body = {"targets": [], "operation": "location", "value": None}
    assert anon_client.post(PREVIEW, json=body).status_code == 401
    assert anon_client.post(APPLY, json=body).status_code == 401


def test_preview_location_lists_each_device_in_order(client):
    a = make_device(client, "A", location="書房")
    b = make_device(client, "B", location="機櫃")
    before = stored(client)
    assert preview(client, [b, a], "location", " 機櫃 ") == [
        {
            "id": b["id"],
            "name": "B",
            "before": "機櫃",
            "after": "機櫃",
            "changed": False,
            "errors": [],
        },
        {
            "id": a["id"],
            "name": "A",
            "before": "書房",
            "after": "機櫃",
            "changed": True,
            "errors": [],
        },
    ]
    assert stored(client) == before


@pytest.mark.parametrize("value", [None, "", "  "])
def test_preview_clears_location(client, value):
    a = make_device(client, "A", location="書房")
    b = make_device(client, "B")
    rows = preview(client, [a, b], "location", value)
    assert [(r["after"], r["changed"]) for r in rows] == [(None, True), (None, False)]


@pytest.mark.parametrize("status", ["active", "idle", "retired", "transferred"])
def test_preview_status(client, status):
    a = make_device(client, "A", status="idle")
    [row] = preview(client, [a], "status", status)
    assert (row["before"], row["after"], row["changed"]) == ("idle", status, status != "idle")


def test_preview_ups_shows_supply_and_source(client):
    old = make_device(client, "舊 UPS", "UPS")
    new = make_device(client, "新 UPS", "UPS")
    a = make_device(client, "A", power_supply="ups", power_source_id=old["id"])
    b = make_device(client, "B", power_supply="mains")
    c = make_device(client, "C", power_supply="ups", power_source_id=new["id"])
    rows = preview(client, [a, b, c], "ups", new["id"])
    after = {
        "power_supply": "ups",
        "power_source_id": new["id"],
        "power_source_name": "新 UPS",
    }
    assert [r["before"] for r in rows] == [
        {"power_supply": "ups", "power_source_id": old["id"], "power_source_name": "舊 UPS"},
        {"power_supply": "mains", "power_source_id": None, "power_source_name": None},
        after,
    ]
    assert [r["after"] for r in rows] == [after] * 3
    assert [r["changed"] for r in rows] == [True, True, False]


def test_preview_reports_errors_per_device(client):
    ups = make_device(client, "UPS-1", "UPS")
    nas = make_device(client, "NAS", "NAS")
    vm = make_device(client, "VM", "虛擬機")
    gone = make_device(client, "已刪除")
    client.delete(f"/api/devices/{gone['id']}")
    replaced = {**nas, "created_at": "2020-01-01T00:00:00Z"}
    before = stored(client)
    rows = preview(client, [nas, vm, ups, gone], "ups", ups["id"])
    assert [[e["code"] for e in r["errors"]] for r in rows] == [
        [],
        ["virtual_device_power"],
        ["self_reference"],
        ["device_missing"],
    ]
    assert rows[3]["name"] is None
    [row] = preview(client, [replaced], "ups", ups["id"])
    # 同 ID 的另一台設備不洩漏成「原值」，避免使用者誤以為是勾選的那台
    assert (row["name"], row["before"]) == (None, None)
    assert [e["code"] for e in row["errors"]] == ["device_replaced"]
    [row] = preview(client, [nas], "ups", 99999)
    assert [e["code"] for e in row["errors"]] == ["invalid_reference"]
    assert stored(client) == before


@pytest.mark.parametrize(
    ("operation", "value"),
    [
        ("status", "broken"),
        ("status", None),
        ("ups", None),
        ("location", "長" * 129),
        ("name", "改名"),
    ],
)
def test_invalid_operation_or_value_is_rejected(client, operation, value):
    a = make_device(client, "A")
    before = stored(client)
    body = {"targets": [{**target(a), "before": None}], "operation": operation, "value": value}
    assert client.post(PREVIEW, json=body).status_code == 422
    assert client.post(APPLY, json=body).status_code == 422
    assert stored(client) == before


def test_empty_and_duplicate_targets_are_rejected(client):
    a = make_device(client, "A")
    row = {**target(a), "before": None}
    for targets in ([], [row, row]):
        body = {"targets": targets, "operation": "location", "value": "機櫃"}
        assert client.post(PREVIEW, json=body).status_code == 422
        assert client.post(APPLY, json=body).status_code == 422


def test_apply_changes_only_the_target_field(client):
    ups = make_device(client, "UPS-1", "UPS")
    fields = {"model": "M", "notes": "備註", "serial_number": "S-1", "location": "書房"}
    a = make_device(client, "A", "NAS", **fields, power_supply="mains")
    b = make_device(client, "B", "NAS", status="idle")
    for operation, value, changed in (
        ("location", "機櫃", {"location": "機櫃"}),
        ("ups", ups["id"], {"power_supply": "ups"}),
        ("status", "retired", {"status": "retired"}),
        ("location", None, {"location": None}),
    ):
        before = [client.get(f"/api/devices/{d['id']}").json() for d in (a, b)]
        response = client.post(APPLY, json=apply_body(client, [a, b], operation, value))
        assert response.status_code == 200, response.text
        assert response.json() == {"updated": 2}
        after = [client.get(f"/api/devices/{d['id']}").json() for d in (a, b)]
        for old, new in zip(before, after, strict=True):
            derived = {"updated_at": new["updated_at"], "missing": new["missing"]}
            if operation == "ups":
                derived["power_source"] = {"id": ups["id"], "name": "UPS-1"}
            assert new == {**old, **changed, **derived}


def test_apply_leaves_unchanged_devices_untouched(client):
    a = make_device(client, "A", location="機櫃")
    b = make_device(client, "B")
    response = client.post(APPLY, json=apply_body(client, [a, b], "location", "機櫃"))
    assert response.json() == {"updated": 1}
    assert client.get(f"/api/devices/{a['id']}").json()["updated_at"] == a["updated_at"]


# 預覽後改到其他欄位不算衝突，且批次更新不會把它蓋回舊值。
def test_apply_keeps_unrelated_edit_made_after_preview(client):
    a = make_device(client, "A", location="書房")
    body = apply_body(client, [a], "location", "機櫃")
    edit = {"name": "A 改名", "type_id": a["type_id"], "location": "書房"}
    assert client.put(f"/api/devices/{a['id']}", json=edit).status_code == 200
    assert client.post(APPLY, json=body).status_code == 200
    saved = client.get(f"/api/devices/{a['id']}").json()
    assert (saved["name"], saved["location"]) == ("A 改名", "機櫃")


# 失敗時整批都不寫入，並指出是哪幾台。
def assert_rejected(client, body: dict, status: int, code: str, ids: list[int]) -> dict:
    before = stored(client)
    response = client.post(APPLY, json=body)
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail["code"] == code
    assert [c["id"] for c in detail["conflicts"]] == ids
    assert stored(client) == before
    return detail


def test_apply_deleted_device_is_404(client):
    a = make_device(client, "A")
    b = make_device(client, "B")
    body = apply_body(client, [a, b], "location", "機櫃")
    client.delete(f"/api/devices/{b['id']}")
    detail = assert_rejected(client, body, 404, "device_missing", [b["id"]])
    assert f"#{b['id']}" in detail["message"]


def test_apply_reused_id_is_409(client):
    a = make_device(client, "A")
    b = make_device(client, "B")
    body = apply_body(client, [a, b], "location", "機櫃")
    client.delete(f"/api/devices/{b['id']}")
    other = make_device(client, "另一台")
    assert other["id"] == b["id"]
    assert_rejected(client, body, 409, "device_conflict", [b["id"]])


@pytest.mark.parametrize(
    ("operation", "value", "edit"),
    [
        ("location", "機櫃", {"location": "客廳"}),
        ("status", "retired", {"status": "idle"}),
        ("ups", "目標", {"power_supply": "battery"}),
        ("ups", "目標", {"power_supply": "ups", "power_source_id": "其他"}),
    ],
)
def test_apply_changed_original_value_is_409(client, operation, value, edit):
    ids = {
        "目標": make_device(client, "UPS-1", "UPS")["id"],
        "其他": make_device(client, "UPS-2", "UPS")["id"],
    }
    a = make_device(client, "A", "NAS")
    b = make_device(client, "B", "NAS", power_supply="ups")
    body = apply_body(client, [a, b], operation, ids.get(value, value))
    edit = {k: ids.get(v, v) for k, v in edit.items()}
    put = client.put(f"/api/devices/{b['id']}", json={"name": "B", "type_id": b["type_id"], **edit})
    assert put.status_code == 200, put.text
    detail = assert_rejected(client, body, 409, "device_conflict", [b["id"]])
    assert "B" in detail["message"]


def test_apply_invalid_power_is_422(client):
    ups = make_device(client, "UPS-1", "UPS")
    nas = make_device(client, "NAS", "NAS")
    vm = make_device(client, "VM", "虛擬機")
    body = apply_body(client, [nas, vm], "ups", ups["id"])
    detail = assert_rejected(client, body, 422, "batch_invalid", [vm["id"]])
    assert "VM" in detail["message"] and "跟隨宿主" in detail["message"]
    assert_rejected(
        client, apply_body(client, [nas, ups], "ups", ups["id"]), 422, "batch_invalid", [ups["id"]]
    )
    client.delete(f"/api/devices/{ups['id']}")
    body = apply_body(client, [nas], "ups", ups["id"])
    assert_rejected(client, body, 422, "batch_invalid", [nas["id"]])


# 原因不同時全部列出，不能把第一台的原因套到其他設備。
def test_apply_reports_every_distinct_reason(client):
    ups = make_device(client, "UPS-1", "UPS")
    vm = make_device(client, "VM", "虛擬機")
    body = apply_body(client, [vm, ups], "ups", ups["id"])
    detail = assert_rejected(client, body, 422, "batch_invalid", [vm["id"], ups["id"]])
    assert "跟隨宿主" in detail["message"] and "不能指向設備本身" in detail["message"]


# 重讀到提交之間必須持有寫入鎖：別的連線此時寫入會被擋下，不會被這批覆蓋。
def test_apply_holds_write_lock_while_checking(client, monkeypatch):
    from app.services import device_batch

    a = make_device(client, "A", location="書房")
    body = apply_body(client, [a], "location", "機櫃")
    original = device_batch.evaluate
    blocked = []

    def evaluate_with_rival(*args):
        rows = original(*args)
        rival = sqlite3.connect(client.app.state.settings.database_path, timeout=0)
        try:
            rival.execute("UPDATE devices SET location = '客廳'")
        except sqlite3.OperationalError as e:
            blocked.append(str(e))
        finally:
            rival.close()
        return rows

    monkeypatch.setattr(device_batch, "evaluate", evaluate_with_rival)
    assert client.post(APPLY, json=body).status_code == 200
    assert blocked == ["database is locked"]
