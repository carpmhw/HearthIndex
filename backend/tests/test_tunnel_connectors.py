import pytest

from tests.helpers import make_device

UUID = "c1744f8b-faa1-48a4-9e5c-02ac921467fa"
SECRET_JSON = '{"AccountTag":"a","TunnelSecret":"c2VjcmV0LXZhbHVl","TunnelID":"b"}'


@pytest.fixture
def hosts(client):
    return {
        "mini": make_device(client, "迷你主機-1", "迷你主機"),
        "nas": make_device(client, "NAS-1", "NAS"),
    }


def _create(client, connectors, **fields):
    return client.post("/api/tunnels", json={"name": "home", "connectors": connectors, **fields})


def _put(client, tunnel_id, connectors, **fields):
    body = {"name": "home", "connectors": connectors, **fields}
    return client.put(f"/api/tunnels/{tunnel_id}", json=body)


def test_create_with_first_connector_and_defaults(client, hosts):
    response = _create(client, [{"device_id": hosts["mini"]["id"]}])
    assert response.status_code == 201, response.text
    tunnel = response.json()
    assert tunnel["config_method"] == "dashboard"
    assert [
        (c["device"], c["install_method"], c["config_path"], c["notes"])
        for c in tunnel["connectors"]
    ] == [({"id": hosts["mini"]["id"], "name": "迷你主機-1"}, "docker", None, None)]
    assert not {"host", "install_method", "credentials_location"} & tunnel.keys()


def test_tunnel_requires_a_connector(client, hosts):
    assert client.post("/api/tunnels", json={"name": "home"}).status_code == 422
    assert _create(client, []).status_code == 422
    assert client.get("/api/tunnels").json() == []


def test_uuid_format_and_uniqueness(client, hosts):
    connectors = [{"device_id": hosts["mini"]["id"]}]
    assert _create(client, connectors, tunnel_uuid="abc123").status_code == 422
    first = _create(client, connectors, tunnel_uuid=UUID.upper())
    assert first.json()["tunnel_uuid"] == UUID
    duplicate = _create(client, connectors, name="other", tunnel_uuid=UUID)
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["field"] == "tunnel_uuid"
    # 409 時新通道與其 Connector 都不留下
    assert [t["name"] for t in client.get("/api/tunnels").json()] == ["home"]


def test_config_path_only_for_local_config(client, hosts):
    local = [{"device_id": hosts["mini"]["id"], "config_path": "/etc/cloudflared/config.yml"}]
    dashboard = _create(client, local)
    assert dashboard.status_code == 422
    assert dashboard.json()["detail"]["field"] == "connectors.0.config_path"
    created = _create(client, local, config_method="config_yml")
    assert created.status_code == 201
    assert created.json()["connectors"][0]["config_path"] == "/etc/cloudflared/config.yml"


def test_update_keeps_connector_ids_and_replaces_set(client, hosts):
    tunnel = _create(client, [{"device_id": hosts["mini"]["id"]}]).json()
    original = tunnel["connectors"][0]["id"]
    both = _put(
        client,
        tunnel["id"],
        [
            {"id": original, "device_id": hosts["mini"]["id"], "install_method": "system"},
            {"device_id": hosts["nas"]["id"], "notes": "備援"},
        ],
    ).json()
    assert [
        (c["id"] == original, c["device"]["name"], c["install_method"]) for c in both["connectors"]
    ] == [
        (True, "迷你主機-1", "system"),
        (False, "NAS-1", "docker"),
    ]
    backup = both["connectors"][1]["id"]
    # 移除原 Connector，只留備援
    only_nas = _put(client, tunnel["id"], [{"id": backup, "device_id": hosts["nas"]["id"]}]).json()
    assert [c["id"] for c in only_nas["connectors"]] == [backup]


def test_cannot_remove_last_connector(client, hosts):
    tunnel = _create(client, [{"device_id": hosts["mini"]["id"]}]).json()
    assert _put(client, tunnel["id"], []).status_code == 422
    assert len(client.get(f"/api/tunnels/{tunnel['id']}").json()["connectors"]) == 1


def test_failed_update_rolls_back_everything(client, hosts):
    tunnel = _create(client, [{"device_id": hosts["mini"]["id"]}], notes="原備註").json()
    original = tunnel["connectors"][0]["id"]
    bad_device = _put(
        client,
        tunnel["id"],
        [{"id": original, "device_id": hosts["nas"]["id"]}, {"device_id": 99999}],
        name="改名",
        notes="新備註",
    )
    assert bad_device.status_code == 422
    assert bad_device.json()["detail"]["field"] == "connectors.1.device_id"
    other = _create(
        client, [{"device_id": hosts["nas"]["id"]}], name="other", tunnel_uuid=UUID
    ).json()
    duplicate_uuid = _put(
        client, tunnel["id"], [{"device_id": hosts["nas"]["id"]}], name="改名", tunnel_uuid=UUID
    )
    assert duplicate_uuid.status_code == 409
    foreign = _put(
        client,
        tunnel["id"],
        [{"id": other["connectors"][0]["id"], "device_id": hosts["nas"]["id"]}],
    )
    assert foreign.status_code == 422
    assert foreign.json()["detail"]["field"] == "connectors.0.id"
    unchanged = client.get(f"/api/tunnels/{tunnel['id']}").json()
    assert (unchanged["name"], unchanged["notes"], unchanged["tunnel_uuid"]) == (
        "home",
        "原備註",
        None,
    )
    assert [(c["id"], c["device"]["name"]) for c in unchanged["connectors"]] == [
        (original, "迷你主機-1")
    ]
    # 另一條通道的 Connector 沒有被搬走
    assert client.get(f"/api/tunnels/{other['id']}").json()["connectors"] == other["connectors"]


@pytest.mark.parametrize(
    ("connector", "notes", "field"),
    [
        ({"notes": SECRET_JSON}, None, "connectors.0.notes"),
        ({"config_path": "/etc/cloudflared --token " + "A" * 40}, None, "connectors.0.config_path"),
        ({}, "-----BEGIN PRIVATE KEY-----", "notes"),
    ],
)
def test_secrets_rejected_without_echo(client, hosts, connector, notes, field):
    response = _create(
        client,
        [{"device_id": hosts["mini"]["id"], **connector}],
        config_method="config_yml",
        notes=notes,
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["field"] == field
    assert "憑證存放位置" not in detail["message"]
    assert "c2VjcmV0LXZhbHVl" not in detail["message"]
    assert "AAAAAAAAAA" not in detail["message"]
    assert "請移除" in detail["message"]
    assert client.get("/api/tunnels").json() == []


def test_snapshot_secret_message_and_credentials_file_path(client, hosts):
    tunnel = _create(
        client, [{"device_id": hosts["mini"]["id"]}], config_method="config_yml"
    ).json()
    url = f"/api/tunnels/{tunnel['id']}/snapshots"
    bad = client.post(url, json={"content": SECRET_JSON})
    assert bad.status_code == 422
    assert "憑證存放位置" not in bad.json()["detail"]["message"]
    ok = client.post(
        url, json={"content": "tunnel: home\ncredentials-file: /etc/cloudflared/abc.json"}
    )
    assert ok.status_code == 200
    assert len(client.get(url).json()) == 1


def test_legacy_credentials_location_is_not_accepted_or_exported(client, hosts):
    tunnel = _create(
        client, [{"device_id": hosts["mini"]["id"]}], credentials_location="1Password / home"
    ).json()
    assert "credentials_location" not in tunnel
    export = client.get("/api/export/json").json()["tables"]
    assert "credentials_location" not in export["tunnels"][0]
    assert "1Password / home" not in client.get("/api/export/json").text
    assert [r["device_id"] for r in export["tunnel_connectors"]] == [hosts["mini"]["id"]]


# ── 設備參照與總覽 ──


def _overview_tunnels(client, device):
    return client.get(f"/api/devices/{device['id']}/overview").json()["tunnels"]


def test_two_hosts_follow_connector_changes(client, hosts):
    mini, nas = hosts["mini"], hosts["nas"]
    tunnel = _create(client, [{"device_id": mini["id"]}]).json()
    endpoint = client.post(
        "/api/access-endpoints",
        json={
            "url": "https://home.example.com",
            "routes": [
                {
                    "scope": "external",
                    "method": "tunnel",
                    "tunnel_id": tunnel["id"],
                    "internal_address": "http://localhost:80",
                }
            ],
        },
    ).json()
    client.post(f"/api/tunnels/{tunnel['id']}/snapshots", json={"content": "tunnel: home"})
    original = tunnel["connectors"][0]["id"]
    assert [t["name"] for t in _overview_tunnels(client, mini)] == ["home"]
    assert _overview_tunnels(client, nas) == []

    # 加入備援：兩台都反查得到；同一台兩筆部署只列一次
    _put(
        client,
        tunnel["id"],
        [
            {"id": original, "device_id": mini["id"]},
            {"device_id": nas["id"]},
            {"device_id": nas["id"], "install_method": "system"},
        ],
    )
    assert [t["name"] for t in _overview_tunnels(client, mini)] == ["home"]
    assert [(t["name"], t["route_count"]) for t in _overview_tunnels(client, nas)] == [("home", 1)]

    # 移除原 Connector：原主機不再反查，可以刪除；網址與快照不變
    current = client.get(f"/api/tunnels/{tunnel['id']}").json()["connectors"]
    _put(
        client,
        tunnel["id"],
        [
            {"id": c["id"], "device_id": nas["id"]}
            for c in current
            if c["device"]["id"] == nas["id"]
        ],
    )
    assert _overview_tunnels(client, mini) == []
    assert client.delete(f"/api/devices/{mini['id']}").status_code == 204
    after = client.get(f"/api/tunnels/{tunnel['id']}").json()
    assert [r["url"] for r in after["routes"]] == ["https://home.example.com/"]
    assert len(client.get(f"/api/tunnels/{tunnel['id']}/snapshots").json()) == 1

    # 仍有部署的主機不能刪除，參照者列出通道（同通道只列一次）
    blocked = client.delete(f"/api/devices/{nas['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["conflicts"] == [
        {"kind": "Tunnel Connector", "id": tunnel["id"], "name": "home"}
    ]

    # 解除存取網址的參照後，刪除通道連帶刪除 Connector，主機保留且可刪除
    assert client.delete(f"/api/tunnels/{tunnel['id']}").status_code == 409
    client.delete(f"/api/access-endpoints/{endpoint['id']}")
    assert client.delete(f"/api/tunnels/{tunnel['id']}").status_code == 204
    assert client.get(f"/api/devices/{nas['id']}").status_code == 200
    assert client.get("/api/export/json").json()["tables"]["tunnel_connectors"] == []
    assert client.delete(f"/api/devices/{nas['id']}").status_code == 204
