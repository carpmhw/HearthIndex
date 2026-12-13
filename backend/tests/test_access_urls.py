import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AccessEndpoint
from app.services.access import UrlKey, endpoint_url, parse_endpoint_url


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("https://App.Example.com", UrlKey("https", "app.example.com", 443, "/")),
        ("HTTPS://app.example.com:443/", UrlKey("https", "app.example.com", 443, "/")),
        ("http://app.example.com", UrlKey("http", "app.example.com", 80, "/")),
        ("https://app.example.com:8443/API/", UrlKey("https", "app.example.com", 8443, "/API/")),
        ("https://app.example.com/api", UrlKey("https", "app.example.com", 443, "/api")),
        ("http://192.168.50.20:2283/api/", UrlKey("http", "192.168.50.20", 2283, "/api/")),
        ("http://[FE80::0001]:8080", UrlKey("http", "fe80::1", 8080, "/")),
        ("http://nas:5000", UrlKey("http", "nas", 5000, "/")),
        ("  https://home.example.com  ", UrlKey("https", "home.example.com", 443, "/")),
    ],
)
def test_parse_normalizes_host_port_and_keeps_path(raw, key):
    assert parse_endpoint_url(raw) == key


@pytest.mark.parametrize(
    "raw",
    [
        "ftp://files.example.com",
        "app.example.com",
        "https://user:pw@app.example.com",
        "https://app.example.com/?a=1",
        "https://app.example.com/#top",
        "https://app.example.com:0",
        "https://app.example.com:70000",
        "https://*.example.com",
        "https://bad_host.example.com",
        "http://192.168.050.1",
        "https://app.example.com/a b",
        "https://",
    ],
)
def test_parse_rejects_invalid_urls(raw):
    with pytest.raises(ValueError):
        parse_endpoint_url(raw)


@pytest.mark.parametrize(
    ("key", "url"),
    [
        (UrlKey("https", "app.example.com", 443, "/"), "https://app.example.com/"),
        (UrlKey("http", "app.example.com", 80, "/x"), "http://app.example.com/x"),
        (UrlKey("https", "app.example.com", 8443, "/api/"), "https://app.example.com:8443/api/"),
        (UrlKey("http", "fe80::1", 8080, "/"), "http://[fe80::1]:8080/"),
    ],
)
def test_endpoint_url_omits_default_port(key, url):
    assert endpoint_url(key) == url


def test_endpoint_key_is_unique_but_path_case_and_port_differ(client):
    with Session(client.app.state.engine) as db:
        db.add(AccessEndpoint(scheme="https", host="app.example.com", port=443, path="/"))
        db.add(AccessEndpoint(scheme="https", host="app.example.com", port=443, path="/API"))
        db.add(AccessEndpoint(scheme="https", host="app.example.com", port=443, path="/api"))
        db.add(AccessEndpoint(scheme="https", host="app.example.com", port=8443, path="/"))
        db.add(AccessEndpoint(scheme="http", host="app.example.com", port=443, path="/"))
        db.commit()
        db.add(AccessEndpoint(scheme="https", host="app.example.com", port=443, path="/"))
        with pytest.raises(IntegrityError):
            db.commit()
