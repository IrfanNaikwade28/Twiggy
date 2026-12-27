"""Tests for health endpoints and basic application wiring."""


def test_health_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "twiggy-genie-backend"
    assert "environment" in body


def test_health_db_reports_connectivity(client):
    response = client.get("/health/db")
    assert response.status_code == 200
    body = response.json()
    assert body["connected"] is True
    assert body["tables"] >= 1
    assert body["checked_at"]


def test_unknown_route_returns_404(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
