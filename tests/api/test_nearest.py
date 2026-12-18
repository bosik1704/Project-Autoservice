"""Тести GET /api/services/nearest на контрольних даних."""
from collections.abc import Iterator
from datetime import datetime, timezone
from math import degrees

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.services import get_now
from app.models import Service, ServiceType
from app.services.geo import EARTH_RADIUS_KM, haversine_km
from app.services.search import find_nearest

ORIGIN = (49.8397, 24.0297)  # Львів
URL = "/api/services/nearest"

# Пн 2026-11-23 10:00 за Києвом (UTC+2) = 08:00 UTC
NOW_MON_10 = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
# Нд 2026-11-29 10:00 за Києвом
NOW_SUN_10 = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)


def north(km: float) -> tuple[float, float]:
    """Точка рівно на `km` км на північ від ORIGIN (відстань за гаверсинусом = km)."""
    return ORIGIN[0] + degrees(km / EARTH_RADIUS_KM), ORIGIN[1]


# (osm_id, name, відстань км, типи, opening_hours)
CONTROL = [
    ("n/1", "Біля", 1.04, ["tyres"], "Mo-Fr 09:00-18:00"),  # -> 1.0, відчинено в пн 10:00
    ("n/2", "Друге", 2.5, ["repair"], "Mo-Fr 12:00-18:00"),  # зачинено о 10:00
    ("n/3", "Третє", 3.26, ["tyres", "diagnostics"], None),  # -> 3.3, невідомо
    ("n/4", "Четверте", 5.0, ["car_wash"], "24/7"),
    ("n/5", "П'яте", 7.5, ["repair"], "Mo-Sa 08:00-20:00"),  # пн відчинено, нд — ні
    ("n/6", "Шосте", 12.0, ["tyres"], "Mo-Su 00:00-24:00"),
    ("n/7", "Сьоме", 30.0, ["diagnostics"], '"за призначенням"'),
    ("n/8", "Восьме", 95.0, ["repair"], "Mo-Su 08:00-20:00"),
]


@pytest.fixture()
def seeded(db_session: Session) -> Session:
    types = {
        code: ServiceType(code=code, name_uk=name)
        for code, name in [
            ("tyres", "Шиномонтаж"),
            ("repair", "СТО"),
            ("diagnostics", "Діагностика"),
            ("car_wash", "Автомийка"),
            ("unused", "Невикористаний"),
        ]
    }
    db_session.add_all(types.values())
    for osm_id, name, km, codes, hours in CONTROL:
        lat, lon = north(km)
        db_session.add(
            Service(
                osm_id=osm_id,
                name=name,
                address=f"вул. {name}",
                settlement="Львів",
                lat=lat,
                lon=lon,
                opening_hours=hours,
                types=[types[c] for c in codes],
            )
        )
    db_session.commit()
    return db_session


@pytest.fixture()
def fixed_now(app: FastAPI) -> Iterator[None]:
    app.dependency_overrides[get_now] = lambda: NOW_MON_10
    yield


def params(**extra: object) -> dict[str, object]:
    return {"lat": ORIGIN[0], "lon": ORIGIN[1], **extra}


def ids(data: dict) -> list[str]:
    return [i["name"] for i in data["items"]]


def test_control_distances_are_exact() -> None:
    for _, _, km, _, _ in CONTROL:
        assert haversine_km(*ORIGIN, *north(km)) == pytest.approx(km, abs=1e-6)


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_sorted_by_distance_with_rounding_and_default_radius(client: TestClient) -> None:
    response = client.get(URL, params=params())
    assert response.status_code == 200
    data = response.json()
    assert data["origin"] == {"lat": ORIGIN[0], "lon": ORIGIN[1]}
    assert data["radius_km"] == 10
    assert data["in_region"] is True
    assert data["count"] == 5
    assert ids(data) == ["Біля", "Друге", "Третє", "Четверте", "П'яте"]
    assert [i["distance_km"] for i in data["items"]] == [1.0, 2.5, 3.3, 5.0, 7.5]
    first = data["items"][0]
    assert first["types"] == [{"code": "tyres", "name": "Шиномонтаж"}]
    assert set(first) == {
        "id", "name", "address", "settlement", "lat", "lon", "distance_km", "types", "open_status", "source", "created_at",
    }


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_radius_cuts_results(client: TestClient) -> None:
    assert ids(client.get(URL, params=params(radius_km=3)).json()) == ["Біля", "Друге"]
    # межа радіуса: сервіс рівно на 5.0 км включається при radius=5
    assert "Четверте" in ids(client.get(URL, params=params(radius_km=5.001)).json())
    assert "Четверте" not in ids(client.get(URL, params=params(radius_km=4.9)).json())
    assert client.get(URL, params=params(radius_km=100)).json()["count"] == 8


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_types_filter_or_logic(client: TestClient) -> None:
    data = client.get(URL, params=params(radius_km=50, types="tyres")).json()
    assert ids(data) == ["Біля", "Третє", "Шосте"]
    data = client.get(URL, params=params(radius_km=50, types="diagnostics,car_wash")).json()
    assert ids(data) == ["Третє", "Четверте", "Сьоме"]
    # зайві пробіли / дублікати / порожні елементи
    data = client.get(URL, params=params(radius_km=50, types=" tyres , tyres,,")).json()
    assert ids(data) == ["Біля", "Третє", "Шосте"]
    # відомий тип без сервісів -> порожньо
    data = client.get(URL, params=params(types="unused")).json()
    assert data["count"] == 0 and data["items"] == []
    # порожній параметр = без фільтра
    assert client.get(URL, params=params(types="")).json()["count"] == 5


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_open_status_values(client: TestClient) -> None:
    items = client.get(URL, params=params(radius_km=50)).json()["items"]
    statuses = {i["name"]: i["open_status"] for i in items}
    assert statuses == {
        "Біля": "open",
        "Друге": "closed",
        "Третє": "unknown",
        "Четверте": "open",
        "П'яте": "open",
        "Шосте": "open",
        "Сьоме": "unknown",
    }


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_open_now_filter_excludes_closed_and_unknown(client: TestClient) -> None:
    data = client.get(URL, params=params(radius_km=50, open_now=True)).json()
    assert ids(data) == ["Біля", "Четверте", "П'яте", "Шосте"]
    assert all(i["open_status"] == "open" for i in data["items"])


@pytest.mark.usefixtures("seeded")
def test_open_now_with_overridden_now_sunday(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_now] = lambda: NOW_SUN_10
    data = client.get(URL, params=params(radius_km=50, open_now=True)).json()
    assert ids(data) == ["Четверте", "Шосте"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_limit(client: TestClient) -> None:
    data = client.get(URL, params=params(radius_km=100, limit=2)).json()
    assert ids(data) == ["Біля", "Друге"]
    assert data["count"] == 2
    # limit застосовується ПІСЛЯ open_now
    data = client.get(URL, params=params(radius_km=100, limit=2, open_now=True)).json()
    assert ids(data) == ["Біля", "Четверте"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_in_region_false_but_search_still_runs(client: TestClient) -> None:
    data = client.get(URL, params={"lat": 50.4501, "lon": 30.5234}).json()  # Київ
    assert data["in_region"] is False
    assert data["count"] == 0
    # точка поза областю, але радіус дотягується до сервісів (захід від Львова)
    data = client.get(URL, params={"lat": ORIGIN[0], "lon": 22.0, "radius_km": 100}).json()
    assert data["in_region"] is False


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_empty_result(client: TestClient) -> None:
    data = client.get(URL, params={"lat": 0, "lon": 0}).json()
    assert data["count"] == 0
    assert data["items"] == []


@pytest.mark.usefixtures("fixed_now")
def test_empty_database(client: TestClient) -> None:
    response = client.get(URL, params=params())
    assert response.status_code == 200
    assert response.json()["count"] == 0


def test_tie_broken_by_id(db_session: Session, client: TestClient) -> None:
    lat, lon = north(2)
    db_session.add_all(
        Service(osm_id=f"t/{i}", name=f"Т{i}", address="", settlement="", lat=lat, lon=lon)
        for i in (3, 1, 2)
    )
    db_session.commit()
    results = find_nearest(db_session, *ORIGIN, 10, None, False, 10, NOW_MON_10)
    assert [s.id for s, _, _ in results] == sorted(s.id for s, _, _ in results)
    assert [d for _, d, _ in results] == pytest.approx([2.0, 2.0, 2.0])


@pytest.mark.usefixtures("seeded")
def test_find_nearest_returns_unrounded_distance(db_session: Session) -> None:
    results = find_nearest(db_session, *ORIGIN, 10, None, False, 1, NOW_MON_10)
    assert results[0][1] == pytest.approx(1.04, abs=1e-6)


@pytest.mark.usefixtures("seeded", "fixed_now")
@pytest.mark.parametrize(
    "query",
    [
        {"lat": 90.1, "lon": 24},
        {"lat": -90.1, "lon": 24},
        {"lat": 49, "lon": 180.1},
        {"lat": 49, "lon": -181},
        {"lat": 49, "lon": 24, "radius_km": 0},
        {"lat": 49, "lon": 24, "radius_km": 0.5},
        {"lat": 49, "lon": 24, "radius_km": 101},
        {"lat": 49, "lon": 24, "limit": 0},
        {"lat": 49, "lon": 24, "limit": 101},
        {"lon": 24},
        {"lat": 49},
        {},
        {"lat": "abc", "lon": 24},
        {"lat": 49, "lon": 24, "open_now": "maybe"},
    ],
)
def test_validation_errors_422(client: TestClient, query: dict) -> None:
    response = client.get(URL, params=query)
    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_unknown_type_422_lists_codes(client: TestClient) -> None:
    response = client.get(URL, params=params(types="tyres,foo,bar"))
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Невідомі види послуг" in detail
    assert "foo" in detail and "bar" in detail and "tyres" not in detail


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_boundary_values_accepted(client: TestClient) -> None:
    for q in (
        {"lat": 90, "lon": 180, "radius_km": 1, "limit": 1},
        {"lat": -90, "lon": -180, "radius_km": 100, "limit": 100},
    ):
        assert client.get(URL, params=q).status_code == 200


def test_default_get_now_is_aware_utc() -> None:
    now = get_now()
    assert now.tzinfo is not None and now.utcoffset().total_seconds() == 0


@pytest.mark.usefixtures("seeded")
def test_works_with_real_clock(client: TestClient) -> None:
    assert client.get(URL, params=params()).status_code == 200


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_sql_injection_attempt_in_types_is_harmless(client: TestClient) -> None:
    response = client.get(URL, params=params(types="tyres'; DROP TABLE services;--"))
    assert response.status_code == 422
    assert client.get(URL, params=params()).json()["count"] == 5
