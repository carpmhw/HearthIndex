def test_health_returns_ok_without_business_data(anon_client):
    response = anon_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_deep_frontend_path_serves_index(anon_client):
    response = anon_client.get("/devices/12")
    assert response.status_code == 200
    assert "HearthIndex" in response.text


def test_unknown_api_path_is_json_404(anon_client):
    response = anon_client.get("/api/unknown")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


def test_static_path_traversal_is_not_served(anon_client):
    response = anon_client.get("/..%2F..%2Fetc%2Fpasswd")
    assert "root:" not in response.text
