"""Тести POST /api/services (ФВ-27, ФВ-28)."""
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.api.services import get_now
from app.models import Service, ServiceType, Settlement
from app.services.rate_limit import SlidingWindowLimiter, get_create_limiter

URL = "/api/services"
NOW = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
# Точка в межах Жовкви, але поза полігоном (полігони тут не використовуються)
ZH = (50.0542, 23.9725)


@pytest.fixture()
def limiter(app: FastAPI) -> SlidingWindowLimiter:
    lim = SlidingWindowLimiter(5, 3600)
    app.dependency_overrides[get_create_limiter] = lambda: lim
    app.dependency_overrides[get_now] = lambda: NOW
    return lim


@pytest.fixture()
def seeded(db_session: Session, limiter: SlidingWindowLimiter) -> Session:
    db_session.add_all(
        [
            ServiceType(code="repair", name_uk="СТО"),
            ServiceType(code="tyres", name_uk="Шиномонтаж"),
            ServiceType(code="diagnostics", name_uk="Діагностика"),
            Settlement(name="Жовква", kind="city", lat=50.0575, lon=23.9735),
            Settlement(name="Львів", kind="city", lat=49.8383, lon=24.0232),
        ]
    )
    db_session.commit()
    return db_session


def body(**extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"name": "СТО Мотор", "types": ["repair"], "lat": ZH[0], "lon": ZH[1]}
    data.update(extra)
    return data


def test_happy_path(client: TestClient, seeded: Session) -> None:
    r = client.post(
        URL,
        json=body(
            name="  СТО   «Мотор»  ",
            types=["repair", "tyres", "repair"],
            address=" вул. Франка, 12 ",
            phone="+380 (32) 123-45-67",
            website="https://example.com",
            opening_hours="Mo-Fr 09:00-18:00; Sa 10:00-15:00",
        ),
    )
    assert r.status_code == 201
    d = r.json()
    assert d["name"] == "СТО «Мотор»"
    assert d["source"] == "user"
    assert d["osm_id"] == f"user/{d['id']}"
    assert d["osm_url"] is None
    assert d["settlement"] == "Жовква"  # найближчий населений пункт
    assert d["address"] == "вул. Франка, 12"
    assert [t["code"] for t in d["types"]] == ["repair", "tyres"]
    assert d["created_at"] is not None
    assert d["open_status"] == "open"
    assert d["status"] == "pending"
    # на модерації: ніде не видно
    assert client.get(f"{URL}/{d['id']}").status_code == 404
    seeded.get(Service, d["id"]).status = "approved"
    seeded.commit()
    # після схвалення з'являється в пошуку
    n = client.get("/api/services/nearest", params={"lat": ZH[0], "lon": ZH[1], "radius_km": 1}).json()
    assert [(i["id"], i["source"]) for i in n["items"]] == [(d["id"], "user")]
    assert client.get(f"{URL}/{d['id']}").json()["source"] == "user"
    listing = client.get(URL, params={"q": "мотор"}).json()
    assert listing["items"][0]["source"] == "user"


def test_osm_rows_have_source_osm(client: TestClient, seeded: Session) -> None:
    seeded.add(Service(osm_id="node/1", name="X", address="", settlement="", lat=ZH[0], lon=ZH[1]))
    seeded.commit()
    d = client.get(f"{URL}/1").json()
    assert d["source"] == "osm" and d["created_at"] is None


def test_optional_fields_empty(client: TestClient, seeded: Session) -> None:
    r = client.post(URL, json=body(address="", phone="  ", website="", opening_hours=" "))
    assert r.status_code == 201
    d = r.json()
    assert d["address"] == "" and d["phone"] is None and d["website"] is None
    assert d["opening_hours"] is None


def test_settlement_by_polygon(client: TestClient, seeded: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    import json

    from app.services import locality

    poly = {
        "type": "Polygon",
        "coordinates": [[[23.9, 50.0], [24.0, 50.0], [24.0, 50.1], [23.9, 50.1], [23.9, 50.0]]],
    }
    path = tmp_path / "b.json"
    path.write_text(json.dumps([{"name": "Місто-Полігон", "geometry": poly}]), encoding="utf-8")
    monkeypatch.setattr(config, "CITY_BOUNDARIES_PATH", path)
    locality.load_city_boundaries.cache_clear()
    r = client.post(URL, json=body())
    assert r.json()["settlement"] == "Місто-Полігон"
    locality.load_city_boundaries.cache_clear()


@pytest.mark.parametrize(
    "patch",
    [
        {"name": "А"},
        {"name": "   "},
        {"name": "а" * 101},
        {"name": 5},
        {"types": []},
        {"types": ["repair"] * 1 + ["a", "b", "c", "d", "e", "f"]},
        {"types": [" "]},
        {"lat": 95},
        {"lon": 200},
        {"lat": "abc"},
        {"address": "я" * 151},
        {"phone": "12345"},
        {"phone": "abc1234567"},
        {"phone": "1" * 21},
        {"website": "ftp://example.com"},
        {"website": "example.com"},
        {"website": "https://" + "a" * 200},
        {"opening_hours": "x" * 121},
        {"extra_field": 1},
    ],
)
def test_schema_validation_422(client: TestClient, seeded: Session, patch: dict[str, Any]) -> None:
    r = client.post(URL, json=body(**patch))
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)
    assert seeded.scalar(select(Service)) is None


def test_missing_required(client: TestClient, seeded: Session) -> None:
    assert client.post(URL, json={"name": "СТО"}).status_code == 422


def test_unknown_types(client: TestClient, seeded: Session) -> None:
    r = client.post(URL, json=body(types=["repair", "nope", "zzz"]))
    assert r.status_code == 422
    assert r.json()["detail"] == "Невідомі види послуг: nope, zzz"


def test_outside_region(client: TestClient, seeded: Session) -> None:
    r = client.post(URL, json=body(lat=50.45, lon=30.52))  # Київ
    assert r.status_code == 422
    assert r.json()["detail"] == "Точка поза межами Львівської області"


def test_bad_opening_hours(client: TestClient, seeded: Session) -> None:
    r = client.post(URL, json=body(opening_hours="коли завгодно"))
    assert r.status_code == 422
    assert r.json()["detail"] == (
        "Не вдалося розпізнати графік роботи. Приклад: Mo-Fr 09:00-18:00; Sa 10:00-15:00"
    )


def test_honeypot(client: TestClient, seeded: Session) -> None:
    r = client.post(URL, json=body(hp="http://spam"))
    assert r.status_code == 422
    assert r.json()["detail"] == "Запит відхилено"
    assert seeded.scalar(select(Service)) is None
    assert client.post(URL, json=body(hp="")).status_code == 201


def test_duplicate_case_insensitive_cyrillic(client: TestClient, seeded: Session) -> None:
    first = client.post(URL, json=body(name="Автосервіс Їжак")).json()
    seeded.get(Service, first["id"]).status = "approved"
    seeded.commit()
    r = client.post(URL, json=body(name="АВТОСЕРВІС ЇЖАК", lat=ZH[0] + 0.0002))  # ~22 м
    assert r.status_code == 409
    assert r.json() == {"detail": "Такий сервіс уже є поруч", "existing_id": first["id"]}


def test_duplicate_against_osm_row(client: TestClient, seeded: Session) -> None:
    seeded.add(Service(osm_id="node/9", name="Шина", address="", settlement="", lat=ZH[0], lon=ZH[1]))
    seeded.commit()
    r = client.post(URL, json=body(name="шина"))
    assert r.status_code == 409 and r.json()["existing_id"] == 1


def test_not_duplicate_when_far_or_other_name(client: TestClient, seeded: Session) -> None:
    assert client.post(URL, json=body(name="Той самий")).status_code == 201
    assert client.post(URL, json=body(name="Той самий", lat=ZH[0] + 0.001)).status_code == 201  # ~111 м
    assert client.post(URL, json=body(name="Інший")).status_code == 201


def test_rate_limit_sixth_429(client: TestClient, seeded: Session, limiter: SlidingWindowLimiter) -> None:
    for i in range(5):
        assert client.post(URL, json=body(name=f"Сервіс {i}")).status_code == 201
    r = client.post(URL, json=body(name="Сервіс 6"))
    assert r.status_code == 429
    assert r.json()["detail"] == "Забагато нових сервісів з вашої адреси. Спробуйте пізніше."
    assert 1 <= int(r.headers["Retry-After"]) <= 3600
    limiter.reset()
    assert client.post(URL, json=body(name="Сервіс 7")).status_code == 201


def test_failed_requests_not_counted(client: TestClient, seeded: Session) -> None:
    for _ in range(8):
        assert client.post(URL, json=body(types=["nope"])).status_code == 422
    assert client.post(URL, json=body()).status_code == 201


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1"])
def test_xff_trusted_from_loopback(app: FastAPI, seeded: Session, monkeypatch: pytest.MonkeyPatch, peer: str) -> None:
    monkeypatch.setattr(config, "TRUST_PROXY", True)
    client = TestClient(app, client=(peer, 50000))
    for i in range(5):
        h = {"X-Forwarded-For": "1.1.1.1, 9.9.9.9"}
        assert client.post(URL, json=body(name=f"С{i}a"), headers=h).status_code == 201
    assert client.post(URL, json=body(name="Сх"), headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 429
    # інша IP в першому значенні — окремий ліміт
    assert client.post(URL, json=body(name="Сх"), headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 201


def test_xff_ignored_from_non_loopback_peer(app: FastAPI, seeded: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "TRUST_PROXY", True)
    client = TestClient(app, client=("192.168.1.50", 50000))
    for i in range(5):
        h = {"X-Forwarded-For": f"5.5.5.{i}"}
        assert client.post(URL, json=body(name=f"С{i}c"), headers=h).status_code == 201
    r = client.post(URL, json=body(name="Сх"), headers={"X-Forwarded-For": "6.6.6.6"})
    assert r.status_code == 429


def test_xff_ignored_when_not_trusted(app: FastAPI, seeded: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "TRUST_PROXY", False)
    client = TestClient(app, client=("127.0.0.1", 50000))
    for i in range(5):
        h = {"X-Forwarded-For": f"3.3.3.{i}"}
        assert client.post(URL, json=body(name=f"С{i}b"), headers=h).status_code == 201
    r = client.post(URL, json=body(name="Сх"), headers={"X-Forwarded-For": "4.4.4.4"})
    assert r.status_code == 429


def test_xss_name_stored_as_is(client: TestClient, seeded: Session) -> None:
    name = "<script>alert(1)</script>"
    r = client.post(URL, json=body(name=name))
    assert r.status_code == 201
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()["name"] == name
    assert seeded.scalar(select(Service.name)) == name


def test_default_limiter_is_singleton() -> None:
    assert get_create_limiter() is get_create_limiter()


def test_limiter_window_expiry() -> None:
    t = [0.0]
    lim = SlidingWindowLimiter(2, 10, clock=lambda: t[0])
    lim.record("a")
    lim.record("a")
    assert lim.retry_after("a") >= 1
    t[0] = 11
    assert lim.retry_after("a") == 0
    assert lim.retry_after("b") == 0


def test_openapi_documents_post(client: TestClient) -> None:
    op = client.get("/openapi.json").json()["paths"]["/api/services"]["post"]
    assert op["summary"] == "Додати автосервіс"
    assert set(op["responses"]) >= {"201", "409", "422", "429"}
