from app.models import (
    AccessEndpoint,
    AccessRoute,
    ConfigSnapshot,
    IpAssignment,
    Network,
    NginxLocation,
    NginxSite,
    Service,
    ServicePort,
    Tunnel,
)
from tests.helpers import make_device, make_interface


def test_search_related_records(client):
    host = make_device(client, "Node", model="Rack7", serial_number="Sn-123")
    other = make_device(client, "Node")
    nic = make_interface(client, host["id"], mac="02:ab:cd:00:00:01")
    with client.app.state.session_factory() as db:
        net = Network(name="LAN", cidr="10.1.1.0/24")
        app = Service(
            name="Reader",
            host_device_id=host["id"],
            ports=[ServicePort(host_port=8100, container_port=3000), ServicePort(host_port=8101)],
        )
        site = NginxSite(
            host_device_id=host["id"],
            server_name="web.example",
            locations=[NginxLocation(path="/", upstream="http://10.1.1.8:8100?token=hidden-key")],
        )
        tunnel = Tunnel(name="Office")
        db.add_all([net, app, site, tunnel])
        db.flush()
        db.add(
            IpAssignment(interface_id=nic["id"], network_id=net.id, ip="10.1.1.8", ip_int=167837960)
        )
        db.add(
            AccessEndpoint(
                scheme="https",
                host="docs.example",
                port=443,
                path="/API",
                routes=[
                    AccessRoute(
                        scope="external",
                        method="tunnel",
                        tunnel_id=tunnel.id,
                        internal_address="http://private-user:example-pass@reader.local:8100#hidden-part",
                    )
                ],
            )
        )
        db.commit()
        from app.services.search import search

        groups = {g.kind: g for g in search(db, "10.1.1.8")}
        assert set(groups) == {"device", "interface", "service", "nginx"}
        assert groups["interface"].items[0].owner_id == host["id"]
        assert [i.id for i in groups["service"].items] == [app.id]
        assert [i.id for i in search(db, "node")[0].items] == [host["id"], other["id"]]
        for q in ("02ABCD000001", "02-ab-cd-00-00-01", "02ab.cd00.0001", nic["mac"]):
            assert search(db, q)[0].items[0].owner_id == host["id"]
        for q, kind in [
            ("rack7", "device"),
            ("sn-123", "device"),
            ("reader.local", "tunnel"),
            ("office", "tunnel"),
            ("https://docs.example/api", "access"),
            ("web.example", "nginx"),
            ("8101", "service"),
            ("3000", "service"),
            ("Reader", "service"),
        ]:
            assert search(db, q)[0].kind == kind
        assert not search(db, "300")
        for secret in ("hidden-key", "private-user", "example-pass", "hidden-part"):
            assert not search(db, secret)


def test_search_requires_login(anon_client):
    assert anon_client.post("/api/search", json={"q": "test"}).status_code == 401


def test_search_api(client, clock):
    for q in ("   ", "x" * 129):
        assert client.post("/api/search", json={"q": q}).status_code == 422
    with client.app.state.session_factory() as db:
        db.add_all([Tunnel(name=name) for name in ["A_hit", "hitZ", "Hit", *["hitB"] * 8]])
        db.add(
            ConfigSnapshot(
                created_at=clock.now(),
                owner_type="tunnel",
                owner_id=1,
                content="secret-only",
                content_sha256="abc",
            )
        )
        db.commit()
    result = client.post("/api/search", json={"q": " HIT "}).json()["groups"][0]
    assert result["total"] == 11
    assert [i["label"] for i in result["items"]] == ["Hit", *["hitB"] * 8, "hitZ"]
    assert client.post("/api/search", json={"q": "_"}).json()["groups"][0]["total"] == 1
    for q in ("%", "secret-only", "admin"):
        assert client.post("/api/search", json={"q": q}).json() == {"groups": []}
