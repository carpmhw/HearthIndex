"""服務關聯：類型管理、有向關聯增修刪、雙向反查、共用網路唯讀投影，以及不影響入口與網路設定。"""

import pytest

from tests.helpers import make_device

WEB = {"transport": "tcp", "app_protocol": "http"}


def _service(client, host, name, **fields):
    response = client.post(
        "/api/services", json={"name": name, "host_device_id": host["id"], **fields}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _kind(client, code):
    return next(k for k in client.get("/api/dependency-kinds").json() if k["code"] == code)


def _relate(client, source, target, kind, **fields):
    body = {
        "source_service_id": source["id"],
        "target_service_id": target["id"],
        "kind_id": kind["id"],
        **fields,
    }
    return client.post("/api/service-dependencies", json=body)


@pytest.fixture
def world(client):
    """Mint 與 RaspberryPVE 各跑一個 cAdvisor（8100），Prometheus 在 Mint。"""
    mint = make_device(client, "Mint", "迷你主機")
    pve = make_device(client, "RaspberryPVE", "Proxmox 主機")
    metrics = [{"purpose": "metrics", "host_port": 8100, "container_port": 8080, **WEB}]
    return {
        "mint": mint,
        "pve": pve,
        "prometheus": _service(client, mint, "Prometheus", ports=[{"host_port": 9090, **WEB}]),
        "cadvisor_mint": _service(client, mint, "cAdvisor", ports=metrics),
        "cadvisor_pve": _service(client, pve, "cAdvisor", ports=metrics),
    }


# ── 類型與匯出 ──


def test_kinds_require_login(anon_client):
    assert anon_client.get("/api/dependency-kinds").status_code == 401
    assert anon_client.post("/api/dependency-kinds", json={"name": "x"}).status_code == 401
    assert anon_client.get("/api/service-dependencies/1").status_code in (401, 404, 405)


def test_builtin_kinds_listed_with_stable_codes(client):
    kinds = client.get("/api/dependency-kinds").json()
    assert kinds[0] == {
        "id": kinds[0]["id"],
        "code": "proxy",
        "name": "代理轉發",
        "builtin": True,
        "usage": 0,
        "default_flow": "forward",
    }
    assert [k["code"] for k in kinds][-1] == "other"
    exported = client.get("/api/export/json").json()["tables"]["dependency_kinds"]
    assert {k["code"] for k in exported} >= {"proxy", "metrics_scrape", "gateway"}


def test_custom_kind_rename_duplicate_and_in_use(client, world):
    created = client.post("/api/dependency-kinds", json={"name": "  檔案同步  "})
    assert created.status_code == 201
    kind = created.json()
    assert (kind["name"], kind["code"], kind["builtin"]) == ("檔案同步", None, False)
    assert client.post("/api/dependency-kinds", json={"name": "檔案同步"}).status_code == 409
    assert client.post("/api/dependency-kinds", json={"name": "代理轉發"}).status_code == 409
    assert client.post("/api/dependency-kinds", json={"name": "   "}).status_code == 422

    relation = _relate(client, world["cadvisor_mint"], world["cadvisor_pve"], kind).json()
    renamed = client.put(f"/api/dependency-kinds/{kind['id']}", json={"name": "雙向同步"})
    assert renamed.status_code == 200
    source = client.get(f"/api/services/{world['cadvisor_mint']['id']}").json()
    target = client.get(f"/api/services/{world['cadvisor_pve']['id']}").json()
    assert source["uses"][0]["kind"]["name"] == "雙向同步"
    assert target["used_by"][0]["kind"]["name"] == "雙向同步"

    in_use = client.delete(f"/api/dependency-kinds/{kind['id']}")
    assert in_use.status_code == 409
    assert in_use.json()["detail"]["conflicts"][0]["id"] == relation["id"]
    client.delete(f"/api/service-dependencies/{relation['id']}")
    assert client.delete(f"/api/dependency-kinds/{kind['id']}").status_code == 204


def test_builtin_kind_can_be_renamed_but_not_deleted(client):
    proxy = _kind(client, "proxy")
    response = client.put(f"/api/dependency-kinds/{proxy['id']}", json={"name": "反向代理"})
    assert response.status_code == 200
    assert response.json()["code"] == "proxy"
    assert client.delete(f"/api/dependency-kinds/{proxy['id']}").status_code == 409


# ── 有向關聯與雙向反查 ──


def test_prometheus_scrapes_two_cadvisors(client, world):
    scrape = _kind(client, "metrics_scrape")
    relations = []
    for key in ("cadvisor_mint", "cadvisor_pve"):
        target = world[key]
        response = _relate(
            client,
            world["prometheus"],
            target,
            scrape,
            target_port_id=target["ports"][0]["id"],
            path="/metrics",
            notes="15s",
        )
        assert response.status_code == 201, response.text
        relations.append(response.json())
    prometheus = client.get(f"/api/services/{world['prometheus']['id']}").json()
    assert [
        (u["target"]["name"], u["target"]["host"]["name"], u["target_port"]["host_port"], u["path"])
        for u in prometheus["uses"]
    ] == [("cAdvisor", "Mint", 8100, "/metrics"), ("cAdvisor", "RaspberryPVE", 8100, "/metrics")]
    for key in ("cadvisor_mint", "cadvisor_pve"):
        used_by = client.get(f"/api/services/{world[key]['id']}").json()["used_by"]
        assert [(u["source"]["name"], u["kind"]["code"], u["readonly"]) for u in used_by] == [
            ("Prometheus", "metrics_scrape", False)
        ]
    assert client.delete(f"/api/service-dependencies/{relations[0]['id']}").status_code == 204
    assert client.get(f"/api/services/{world['cadvisor_mint']['id']}").json()["used_by"] == []
    assert len(client.get(f"/api/services/{world['cadvisor_pve']['id']}").json()["used_by"]) == 1


def test_update_relation(client, world):
    relation = _relate(
        client, world["prometheus"], world["cadvisor_mint"], _kind(client, "health_check")
    ).json()
    body = {
        "source_service_id": world["prometheus"]["id"],
        "target_service_id": world["cadvisor_pve"]["id"],
        "kind_id": _kind(client, "metrics_scrape")["id"],
        "target_port_id": world["cadvisor_pve"]["ports"][0]["id"],
        "path": "/metrics",
    }
    response = client.put(f"/api/service-dependencies/{relation['id']}", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["target"]["host"]["name"] == "RaspberryPVE"


def test_self_reference_and_foreign_port_rejected(client, world):
    api = _kind(client, "api")
    response = _relate(client, world["prometheus"], world["prometheus"], api)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "target_service_id"
    response = _relate(
        client,
        world["prometheus"],
        world["cadvisor_mint"],
        api,
        target_port_id=world["cadvisor_pve"]["ports"][0]["id"],
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "target_port_id"


def test_shared_network_kind_is_not_manual(client, world):
    response = _relate(
        client, world["prometheus"], world["cadvisor_mint"], _kind(client, "shared_network")
    )
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "kind_id"


def test_duplicate_with_empty_values_conflicts_but_notes_ignored(client, world):
    api = _kind(client, "api")
    first = _relate(client, world["prometheus"], world["cadvisor_mint"], api, notes="a")
    assert first.status_code == 201
    again = _relate(client, world["prometheus"], world["cadvisor_mint"], api, notes="b")
    assert again.status_code == 409
    assert again.json()["detail"]["conflicts"][0]["id"] == first.json()["id"]
    # 路徑不同就不是重複
    other = _relate(client, world["prometheus"], world["cadvisor_mint"], api, path="/api/")
    assert other.status_code == 201


def test_mutual_dependency_allowed(client, world):
    api = _kind(client, "api")
    assert _relate(client, world["prometheus"], world["cadvisor_mint"], api).status_code == 201
    assert _relate(client, world["cadvisor_mint"], world["prometheus"], api).status_code == 201


def test_secrets_rejected(client, world):
    api = _kind(client, "api")
    key = "-----BEGIN PRIVATE KEY-----"
    response = _relate(client, world["prometheus"], world["cadvisor_mint"], api, notes=key)
    assert response.status_code == 422
    assert response.json()["detail"]["field"] == "notes"


def test_referenced_service_and_port_cannot_be_removed(client, world):
    target = world["cadvisor_mint"]
    _relate(
        client,
        world["prometheus"],
        target,
        _kind(client, "metrics_scrape"),
        target_port_id=target["ports"][0]["id"],
    )
    for service in (world["prometheus"], target):
        response = client.delete(f"/api/services/{service['id']}")
        assert response.status_code == 409
        assert any(c["kind"] == "服務關聯" for c in response.json()["detail"]["conflicts"])
    body = {"name": "cAdvisor", "host_device_id": world["mint"]["id"], "ports": []}
    response = client.put(f"/api/services/{target['id']}", json=body)
    assert response.status_code == 409
    assert response.json()["detail"]["conflicts"][0]["kind"] == "服務關聯"


# ── 共用網路唯讀投影與不影響入口 ──


def test_shared_network_projected_read_only_and_gateway_separate(client, world):
    host = world["mint"]
    gluetun = _service(client, host, "gluetun")
    qbit = _service(
        client,
        host,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8080, "container_port": 8080, **WEB}],
    )
    gateway = _relate(client, qbit, gluetun, _kind(client, "gateway"))
    assert gateway.status_code == 201
    uses = client.get(f"/api/services/{qbit['id']}").json()["uses"]
    assert [
        (u["kind"]["code"], u["target"]["name"], u["readonly"], u["id"] is None) for u in uses
    ] == [
        ("shared_network", "gluetun", True, True),
        ("gateway", "gluetun", False, False),
    ]
    used_by = client.get(f"/api/services/{gluetun['id']}").json()["used_by"]
    assert [(u["kind"]["code"], u["source"]["name"]) for u in used_by] == [
        ("shared_network", "qBittorrent"),
        ("gateway", "qBittorrent"),
    ]
    # 移除閘道不改變共用設定或埠發布
    client.delete(f"/api/service-dependencies/{gateway.json()['id']}")
    after = client.get(f"/api/services/{qbit['id']}").json()
    assert after["network_mode"] == "service"
    assert after["publisher"]["name"] == "gluetun"
    assert [u["kind"]["code"] for u in after["uses"]] == ["shared_network"]


def test_relations_do_not_change_access_network_or_ports(client, world):
    host = world["mint"]
    gluetun = _service(client, host, "gluetun")
    qbit = _service(
        client,
        host,
        "qBittorrent",
        network_mode="service",
        network_target_id=gluetun["id"],
        ports=[{"host_port": 8080, "container_port": 8080, **WEB}],
    )
    proxy = _service(client, host, "Caddy", ports=[{"host_port": 443, **WEB}])
    before = {s["id"]: s for s in client.get("/api/services").json()}
    _relate(client, proxy, qbit, _kind(client, "proxy"), target_port_id=qbit["ports"][0]["id"])
    _relate(client, world["prometheus"], world["cadvisor_mint"], _kind(client, "metrics_scrape"))
    _relate(client, qbit, gluetun, _kind(client, "gateway"))
    after = {s["id"]: s for s in client.get("/api/services").json()}
    for service_id, service in before.items():
        for field in ("access", "network_mode", "network_target", "publisher", "ports"):
            assert after[service_id][field] == service[field], (service["name"], field)
    assert client.get("/api/access-endpoints").json() == []
    assert client.get("/api/services", params={"scope": "unset"}).json().__len__() == len(before)


# ── 資料流向 ──


def _flows(client, service):
    """回傳服務兩端清單中各關聯的 (id, flow_override, effective_flow)。"""
    detail = client.get(f"/api/services/{service['id']}").json()
    return [(r["id"], r["flow_override"], r["effective_flow"]) for r in detail["uses"]], [
        (r["id"], r["flow_override"], r["effective_flow"]) for r in detail["used_by"]
    ]


def _put_relation(client, relation, **changes):
    body = {
        "source_service_id": relation["source"]["id"],
        "target_service_id": relation["target"]["id"],
        "kind_id": relation["kind"]["id"],
        "target_port_id": relation["target_port"]["id"] if relation["target_port"] else None,
        "path": relation["path"],
        "notes": relation["notes"],
        **changes,
    }
    return client.put(f"/api/service-dependencies/{relation['id']}", json=body)


def test_kind_default_flow_create_update_and_validation(client):
    created = client.post("/api/dependency-kinds", json={"name": "檔案同步"})
    assert created.json()["default_flow"] == "none"
    kind = created.json()
    for flow in ("forward", "reverse", "both", "none"):
        response = client.put(
            f"/api/dependency-kinds/{kind['id']}", json={"name": "檔案同步", "default_flow": flow}
        )
        assert response.status_code == 200, response.text
        assert response.json()["default_flow"] == flow
    # 省略預設值時保留原值，只改名稱
    client.put(
        f"/api/dependency-kinds/{kind['id']}", json={"name": "檔案同步", "default_flow": "both"}
    )
    renamed = client.put(f"/api/dependency-kinds/{kind['id']}", json={"name": "雙向同步"})
    assert renamed.json()["default_flow"] == "both"
    for bad in ("sideways", None):
        response = client.put(
            f"/api/dependency-kinds/{kind['id']}", json={"name": "x", "default_flow": bad}
        )
        assert response.status_code == 422
    assert (
        client.post("/api/dependency-kinds", json={"name": "y", "default_flow": "up"}).status_code
        == 422
    )
    custom = client.post("/api/dependency-kinds", json={"name": "推送", "default_flow": "forward"})
    assert custom.json()["default_flow"] == "forward"


def test_builtin_kind_default_flow_editable(client):
    scrape = _kind(client, "metrics_scrape")
    assert scrape["default_flow"] == "reverse"
    response = client.put(
        f"/api/dependency-kinds/{scrape['id']}",
        json={"name": scrape["name"], "default_flow": "both"},
    )
    assert response.status_code == 200
    assert _kind(client, "metrics_scrape")["default_flow"] == "both"
    assert _kind(client, "data_write")["default_flow"] == "forward"


def test_relation_flow_override_inherit_and_restore(client, world):
    scrape = _kind(client, "metrics_scrape")
    inheriting = _relate(client, world["prometheus"], world["cadvisor_mint"], scrape).json()
    assert (inheriting["flow_override"], inheriting["effective_flow"]) == (None, "reverse")
    # 明確指定與目前預設相同的值也要保存
    pinned = _relate(
        client, world["prometheus"], world["cadvisor_pve"], scrape, flow_override="reverse"
    ).json()
    assert (pinned["flow_override"], pinned["effective_flow"]) == ("reverse", "reverse")

    client.put(
        f"/api/dependency-kinds/{scrape['id']}",
        json={"name": scrape["name"], "default_flow": "both"},
    )
    uses, _ = _flows(client, world["prometheus"])
    assert uses == [
        (inheriting["id"], None, "both"),
        (pinned["id"], "reverse", "reverse"),
    ]
    # 更新省略覆寫時保留原值
    kept = _put_relation(client, pinned, notes="15s")
    assert (kept.json()["flow_override"], kept.json()["effective_flow"]) == ("reverse", "reverse")
    # 明傳 null 恢復繼承
    restored = _put_relation(client, pinned, flow_override=None)
    assert (restored.json()["flow_override"], restored.json()["effective_flow"]) == (None, "both")
    # 四種方向都可覆寫，非法值 422
    for flow in ("forward", "reverse", "both", "none"):
        response = _put_relation(client, inheriting, flow_override=flow)
        assert response.json()["effective_flow"] == flow
    bad = _put_relation(client, inheriting, flow_override="up")
    assert bad.status_code == 422
    assert (
        _relate(
            client, world["cadvisor_mint"], world["prometheus"], scrape, flow_override="x"
        ).status_code
        == 422
    )


def test_changing_kind_follows_new_default_unless_overridden(client, world):
    api = _kind(client, "api")
    write = _kind(client, "data_write")
    inheriting = _relate(client, world["prometheus"], world["cadvisor_mint"], api).json()
    pinned = _relate(
        client, world["prometheus"], world["cadvisor_pve"], api, flow_override="none"
    ).json()
    changed = _put_relation(client, inheriting, kind_id=write["id"]).json()
    assert (changed["flow_override"], changed["effective_flow"]) == (None, "forward")
    kept = _put_relation(client, pinned, kind_id=write["id"]).json()
    assert (kept["flow_override"], kept["effective_flow"]) == ("none", "none")


def test_flow_does_not_affect_duplicate_check(client, world):
    api = _kind(client, "api")
    assert _relate(client, world["prometheus"], world["cadvisor_mint"], api).status_code == 201
    again = _relate(
        client, world["prometheus"], world["cadvisor_mint"], api, flow_override="reverse"
    )
    assert again.status_code == 409
