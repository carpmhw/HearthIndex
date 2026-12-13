"""服務多筆連接埠：讀寫、去重、穩定 id、舊欄位拒絕與匯出。"""

import pytest

from tests.helpers import make_device

ADGUARD_PORTS = [
    {
        "purpose": "管理介面",
        "host_port": 3300,
        "container_port": 3000,
        "transport": "tcp",
        "app_protocol": "http",
    },
    {"purpose": "DNS", "host_port": 53, "transport": "tcp", "app_protocol": "dns"},
    {"purpose": "DNS", "host_port": 53, "transport": "udp", "app_protocol": "dns"},
]


@pytest.fixture
def host(client):
    return make_device(client, "VM-1", "虛擬機")


def _create(client, host, **fields):
    body = {"name": "AdGuard Home", "host_device_id": host["id"], **fields}
    return client.post("/api/services", json=body)


def test_same_number_tcp_and_udp_saved_separately(client, host):
    response = _create(client, host, ports=ADGUARD_PORTS)
    assert response.status_code == 201, response.text
    ports = response.json()["ports"]
    assert [
        (p["purpose"], p["host_port"], p["container_port"], p["transport"], p["app_protocol"])
        for p in ports
    ] == [
        ("管理介面", 3300, 3000, "tcp", "http"),
        ("DNS", 53, None, "tcp", "dns"),
        ("DNS", 53, None, "udp", "dns"),
    ]
    assert all(isinstance(p["id"], int) for p in ports)
    # 重新讀取仍是同樣三筆
    again = client.get(f"/api/services/{response.json()['id']}").json()["ports"]
    assert again == ports


def test_defaults_are_unspecified(client, host):
    port = _create(client, host, ports=[{"host_port": 9000}]).json()["ports"][0]
    assert (port["transport"], port["app_protocol"], port["purpose"]) == (
        "unspecified",
        "unspecified",
        None,
    )


def test_container_only_port(client, host):
    response = _create(client, host, ports=[{"container_port": 8080, "transport": "tcp"}])
    assert response.status_code == 201, response.text
    assert response.json()["ports"][0]["host_port"] is None


def test_duplicate_host_port_same_transport_conflicts(client, host):
    ports = [*ADGUARD_PORTS, {"host_port": 53, "transport": "udp"}]
    response = _create(client, host, ports=ports)
    assert response.status_code == 409
    assert response.json()["detail"]["field"] == "ports.3.host_port"


def test_duplicate_container_only_port_conflicts(client, host):
    ports = [{"container_port": 80, "transport": "tcp"}, {"container_port": 80, "transport": "tcp"}]
    response = _create(client, host, ports=ports)
    assert response.status_code == 409
    assert response.json()["detail"]["field"] == "ports.1.container_port"


def test_same_host_port_on_other_service_allowed(client, host):
    assert _create(client, host, ports=[{"host_port": 80, "transport": "tcp"}]).status_code == 201
    other = {"name": "Other", "host_device_id": host["id"], "ports": [{"host_port": 80}]}
    assert client.post("/api/services", json=other).status_code == 201


@pytest.mark.parametrize(
    "port",
    [
        {"host_port": 70000},
        {"container_port": 0},
        {"host_port": 80, "transport": "sctp"},
        {"host_port": 80, "app_protocol": "ftp"},
    ],
)
def test_out_of_range_or_unknown_values_rejected(client, host, port):
    assert _create(client, host, ports=[port]).status_code == 422


def test_port_requires_a_number(client, host):
    response = _create(client, host, ports=[{"purpose": "管理"}])
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "ports.0.host_port"


def test_system_service_has_no_container_port(client, host):
    response = _create(
        client, host, deploy_method="system", ports=[{"host_port": 22, "container_port": 22}]
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "ports.0.container_port"


def test_legacy_single_port_write_rejected(client, host):
    response = _create(client, host, port=3000)
    assert response.status_code == 422
    assert "port" not in _create(client, host).json()


def test_update_keeps_ids_and_diffs(client, host):
    service = _create(client, host, ports=ADGUARD_PORTS).json()
    web, dns_tcp, dns_udp = service["ports"]
    body = {
        "name": service["name"],
        "host_device_id": host["id"],
        "ports": [
            {**web, "host_port": 3301},
            {k: v for k, v in dns_udp.items()},
            {"host_port": 853, "transport": "tcp", "app_protocol": "dns"},
        ],
    }
    response = client.put(f"/api/services/{service['id']}", json=body)
    assert response.status_code == 200, response.text
    ports = response.json()["ports"]
    assert [p["id"] for p in ports[:2]] == [web["id"], dns_udp["id"]]
    assert ports[0]["host_port"] == 3301
    assert ports[2]["id"] not in {web["id"], dns_tcp["id"], dns_udp["id"]}
    assert len(ports) == 3


def test_update_with_port_of_other_service_rejected(client, host):
    first = _create(client, host, ports=[{"host_port": 80}]).json()
    second = client.post(
        "/api/services", json={"name": "B", "host_device_id": host["id"], "ports": []}
    ).json()
    body = {
        "name": "B",
        "host_device_id": host["id"],
        "ports": [{"id": first["ports"][0]["id"], "host_port": 81}],
    }
    response = client.put(f"/api/services/{second['id']}", json=body)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "ports.0.id"
    # 原服務的埠不受影響
    assert client.get(f"/api/services/{first['id']}").json()["ports"][0]["host_port"] == 80


def test_service_delete_removes_unreferenced_ports(client, host):
    service = _create(client, host, ports=ADGUARD_PORTS).json()
    assert client.delete(f"/api/services/{service['id']}").status_code == 204
    assert client.get("/api/export/json").json()["tables"]["service_ports"] == []


def test_export_keeps_all_mappings(client, host):
    service = _create(client, host, ports=ADGUARD_PORTS).json()
    rows = client.get("/api/export/json").json()["tables"]["service_ports"]
    assert [
        (r["service_id"], r["host_port"], r["container_port"], r["transport"]) for r in rows
    ] == [
        (service["id"], 3300, 3000, "tcp"),
        (service["id"], 53, None, "tcp"),
        (service["id"], 53, None, "udp"),
    ]
    assert "port" not in client.get("/api/export/json").json()["tables"]["services"][0]
