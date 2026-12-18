"""Тести модерації сервісів користувачів (ФВ-27, ФВ-28)."""
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.services import get_now
from app.db import make_engine
from app.models import Service, ServiceType, Settlement
from app.services.rate_limit import SlidingWindowLimiter, get_create_limiter
from scripts import user_services

URL = "/api/services"
NOW = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
ZH = (50.0542, 23.9725)
PENDING_DUP = "Такий сервіс уже надіслано і він на перевірці"


@pytest.fixture()
def seeded(app: FastAPI, db_session: Session) -> Session:
    app.dependency_overrides[get_create_limiter] = lambda: SlidingWindowLimiter(50, 3600)
    app.dependency_overrides[get_now] = lambda: NOW
    db_session.add_all(
        [
            ServiceType(code="repair", name_uk="СТО"),
            ServiceType(code="tyres", name_uk="Шиномонтаж"),
            Settlement(name="Жовква", kind="city", lat=50.0575, lon=23.9735),
        ]
    )
    db_session.commit()
    return db_session


def post(client: TestClient, **extra):
    data = {"name": "СТО Мотор", "types": ["repair"], "lat": ZH[0], "lon": ZH[1]}
    data.update(extra)
    return client.post(URL, json=data)


def counts(client: TestClient) -> dict[str, int]:
    return {t["code"]: t["count"] for t in client.get("/api/service-types").json()}


def test_post_pending_and_invisible_everywhere(client: TestClient, seeded: Session) -> None:
    r = post(client)
    assert r.status_code == 201
    sid = r.json()["id"]
    assert r.json()["status"] == "pending" and r.json()["source"] == "user"
    assert seeded.get(Service, sid).status == "pending"

    near = client.get("/api/services/nearest", params={"lat": ZH[0], "lon": ZH[1], "radius_km": 5}).json()
    assert near["count"] == 0
    assert client.get(URL, params={"q": "мотор"}).json()["total"] == 0
    assert client.get(URL).json()["total"] == 0
    g = client.get(f"{URL}/{sid}")
    assert g.status_code == 404 and g.json()["detail"] == "Сервіс не знайдено"
    assert counts(client) == {"repair": 0, "tyres": 0}
    assert client.get(f"/service/{sid}").status_code == 404


def test_approved_visible_and_counted(client: TestClient, seeded: Session) -> None:
    sid = post(client).json()["id"]
    seeded.get(Service, sid).status = "approved"
    seeded.commit()
    assert client.get(f"{URL}/{sid}").json()["status"] == "approved"
    assert client.get(URL, params={"q": "мотор"}).json()["total"] == 1
    near = client.get("/api/services/nearest", params={"lat": ZH[0], "lon": ZH[1], "radius_km": 5}).json()
    assert [i["id"] for i in near["items"]] == [sid]
    assert counts(client) == {"repair": 1, "tyres": 0}
    assert client.get(f"/service/{sid}").status_code == 200


def test_duplicate_of_pending_hides_id(client: TestClient, seeded: Session) -> None:
    assert post(client).status_code == 201
    r = post(client, name="сто мотор", lat=ZH[0] + 0.0002)
    assert r.status_code == 409
    assert r.json() == {"detail": PENDING_DUP, "existing_id": None}


def test_duplicate_of_approved_keeps_id(client: TestClient, seeded: Session) -> None:
    sid = post(client).json()["id"]
    seeded.get(Service, sid).status = "approved"
    seeded.commit()
    r = post(client)
    assert r.status_code == 409
    assert r.json() == {"detail": "Такий сервіс уже є поруч", "existing_id": sid}


def test_cli_approve_makes_visible(client: TestClient, seeded: Session, tmp_path: Path) -> None:
    # CLI працює з окремою БД, тому перевіряємо на файлі, який використовує сесія тестів
    url = str(seeded.get_bind().url)
    sid = post(client).json()["id"]
    assert user_services.main(["--database-url", url, "approve", str(sid)]) == 0
    seeded.expire_all()
    assert client.get(f"{URL}/{sid}").status_code == 200
    near = client.get("/api/services/nearest", params={"lat": ZH[0], "lon": ZH[1], "radius_km": 5}).json()
    assert near["count"] == 1


def test_cli_list_and_approve_reports(client: TestClient, seeded: Session, capsys: pytest.CaptureFixture[str]) -> None:
    url = str(seeded.get_bind().url)
    a = post(client, name="Перший").json()["id"]
    b = post(client, name="Другий", lat=ZH[0] + 0.01).json()["id"]
    seeded.add(Service(osm_id="node/7", name="ОСМ", address="", settlement="", lat=50.0, lon=24.0))
    seeded.commit()
    osm_id = seeded.scalar(select(Service.id).where(Service.osm_id == "node/7"))
    assert user_services.main(["--database-url", url, "approve", str(a)]) == 0
    capsys.readouterr()
    assert user_services.main(["--database-url", url, "list"]) == 0
    out = capsys.readouterr().out
    assert out.index("Другий") < out.index("Перший")  # спочатку на перевірці
    assert "на перевірці" in out and "схвалено" in out and "ОСМ" not in out
    assert user_services.main(["--database-url", url, "list", "--pending"]) == 0
    out = capsys.readouterr().out
    assert "Другий" in out and "Перший" not in out and "Разом: 1" in out
    assert user_services.main(["--database-url", url, "approve", str(b), str(osm_id), "999"]) == 1
    out = capsys.readouterr().out
    assert f"Схвалено: {b}" in out and "не є сервісами користувачів" in out and "Не знайдено: 999" in out
    assert user_services.main(["--database-url", url, "list", "--pending"]) == 0
    assert "немає" in capsys.readouterr().out


def test_cli_delete_rejects_pending(client: TestClient, seeded: Session) -> None:
    url = str(seeded.get_bind().url)
    sid = post(client).json()["id"]
    assert user_services.main(["--database-url", url, "delete", str(sid)]) == 0
    seeded.expire_all()
    assert seeded.get(Service, sid) is None


def test_default_status_approved_for_plain_rows(seeded: Session) -> None:
    seeded.add(Service(osm_id="node/1", name="X", address="", settlement="", lat=50.0, lon=24.0))
    seeded.commit()
    assert seeded.scalar(select(Service.status)) == "approved"


def test_nearest_endpoint_does_not_log_coordinates() -> None:
    src = Path("app/api/services.py").read_text(encoding="utf-8")
    assert "print(" not in src and "logging" not in src and "logger" not in src
