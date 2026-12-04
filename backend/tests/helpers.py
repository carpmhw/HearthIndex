"""測試共用的小工具：以名稱查類型 id、快速建立設備與網卡。"""


def type_id(client, name: str) -> int:
    return next(t["id"] for t in client.get("/api/device-types").json() if t["name"] == name)


def make_device(client, name: str, type_name: str = "IoT", **fields) -> dict:
    body = {"name": name, "type_id": type_id(client, type_name), **fields}
    response = client.post("/api/devices", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def make_interface(client, device_id: int, **fields) -> dict:
    response = client.post(f"/api/devices/{device_id}/interfaces", json=fields)
    assert response.status_code == 201, response.text
    return response.json()
