from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app


def test_docs_hidden_in_production(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    client = TestClient(create_app())
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_docs_available_locally(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "local")
    client = TestClient(create_app())
    assert client.get("/docs").status_code == 200
    assert "/api/v1/client-config" not in client.get("/openapi.json").json()["paths"]
