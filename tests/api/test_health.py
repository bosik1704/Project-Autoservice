"""Тести GET /api/health."""
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import get_db


def test_health_ok(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_db_error(app: FastAPI) -> None:
    class BrokenSession:
        def execute(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("БД недоступна")

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    response = TestClient(app).get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "error"}


def test_docs_available(client: TestClient) -> None:
    assert client.get("/docs").status_code == 200
