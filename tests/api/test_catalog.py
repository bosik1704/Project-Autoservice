"""Тести етапу 4: картка, текстовий пошук, довідники, обробка помилок."""
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.services import get_now
from app.db import get_db
from app.models import Service, ServiceType, Settlement
from app.services.collation import uk_sort_key

# Пн 2026-11-23 10:00 за Києвом
NOW_MON_10 = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
NOW_SUN_10 = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)

SERVICES = [
    # osm_id, name, address, settlement, типи, hours
    ("node/1", "Шиномонтаж Львів-Центр", "вул. Зелена, 10", "Львів", ["tyres"], "Mo-Fr 09:00-18:00"),
    ("way/2", "СТО Автомайстер", "вул. Шевченка, 5", "Дрогобич", ["repair", "diagnostics"], None),
    ("relation/3", "Автомийка №1", "просп. Свободи, 1", "Львів", ["car_wash"], "24/7"),
    ("node/4", "сто на Липовій", "вул. Липова", "Стрий", ["repair"], "Mo-Fr 12:00-18:00"),
    ("changeset/5", "Їжак-сервіс", "вул. 100%_тест", "Червоноград", ["tyres"], None),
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
            ("unused", "Єдиний без сервісів"),
        ]
    }
    db_session.add_all(types.values())
    for osm_id, name, address, settlement, codes, hours in SERVICES:
        db_session.add(
            Service(
                osm_id=osm_id, name=name, address=address, settlement=settlement,
                lat=49.8, lon=24.0, opening_hours=hours, phone="+380321234567",
                website="https://example.com", types=[types[c] for c in codes],
            )
        )
    db_session.commit()
    return db_session


@pytest.fixture()
def fixed_now(app: FastAPI) -> None:
    app.dependency_overrides[get_now] = lambda: NOW_MON_10


def names(data: dict) -> list[str]:
    return [i["name"] for i in data["items"]]


# ---------------------------------------------------------------- картка

@pytest.mark.usefixtures("seeded", "fixed_now")
def test_detail_ok(client: TestClient) -> None:
    response = client.get("/api/services/1")
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {
        "id", "name", "address", "settlement", "lat", "lon", "phone", "website",
        "opening_hours", "open_status", "types", "osm_id", "osm_url", "updated_at", "source", "created_at", "status",
    }
    assert data["name"] == "Шиномонтаж Львів-Центр"
    assert data["opening_hours"] == "Mo-Fr 09:00-18:00"
    assert data["open_status"] == "open"
    assert data["types"] == [{"code": "tyres", "name": "Шиномонтаж"}]
    assert data["osm_url"] == "https://www.openstreetmap.org/node/1"
    assert data["phone"] == "+380321234567"


@pytest.mark.usefixtures("seeded")
def test_detail_open_status_follows_now(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_now] = lambda: NOW_MON_10
    assert client.get("/api/services/1").json()["open_status"] == "open"
    app.dependency_overrides[get_now] = lambda: NOW_SUN_10
    assert client.get("/api/services/1").json()["open_status"] == "closed"
    assert client.get("/api/services/2").json()["open_status"] == "unknown"


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_detail_osm_url_kinds(client: TestClient) -> None:
    assert client.get("/api/services/2").json()["osm_url"] == "https://www.openstreetmap.org/way/2"
    assert (
        client.get("/api/services/3").json()["osm_url"]
        == "https://www.openstreetmap.org/relation/3"
    )
    assert client.get("/api/services/5").json()["osm_url"] is None


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_detail_404(client: TestClient) -> None:
    response = client.get("/api/services/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Сервіс не знайдено"}


@pytest.mark.usefixtures("seeded", "fixed_now")
@pytest.mark.parametrize("sid", ["0", "-1", "abc", "1.5"])
def test_detail_422(client: TestClient, sid: str) -> None:
    assert client.get(f"/api/services/{sid}").status_code == 422


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_nearest_not_shadowed_by_detail_route(client: TestClient) -> None:
    assert client.get("/api/services/nearest", params={"lat": 49.8, "lon": 24}).status_code == 200


# ---------------------------------------------------------------- текстовий пошук

@pytest.mark.usefixtures("seeded", "fixed_now")
def test_empty_q_returns_all_sorted(client: TestClient) -> None:
    data = client.get("/api/services").json()
    assert data["total"] == 5 and data["pages"] == 1
    assert data["page"] == 1 and data["per_page"] == 20
    # сортування за casefold назви: автомийка, автомайстер... за кодовими точками casefold
    assert names(data) == sorted(names(data), key=str.casefold)
    assert set(data["items"][0]) == {
        "id", "name", "address", "settlement", "lat", "lon", "types", "open_status", "source", "created_at",
    }


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_q_matches_name_address_settlement(client: TestClient) -> None:
    assert names(client.get("/api/services", params={"q": "Центр"}).json()) == [
        "Шиномонтаж Львів-Центр"
    ]
    assert names(client.get("/api/services", params={"q": "шевченка"}).json()) == [
        "СТО Автомайстер"
    ]
    assert names(client.get("/api/services", params={"q": "стрий"}).json()) == ["сто на Липовій"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_q_cyrillic_case_insensitive(client: TestClient) -> None:
    lower = client.get("/api/services", params={"q": "львів"}).json()
    upper = client.get("/api/services", params={"q": "ЛЬВІВ"}).json()
    assert lower == upper
    assert lower["total"] == 2  # назва «Львів-Центр» і settlement «Львів» (двічі) -> 2 сервіси
    sto = client.get("/api/services", params={"q": "СТО"}).json()
    assert sorted(names(sto)) == sorted(["СТО Автомайстер", "сто на Липовій"])
    assert client.get("/api/services", params={"q": "сто"}).json() == sto
    assert names(client.get("/api/services", params={"q": "ЇЖАК"}).json()) == ["Їжак-сервіс"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_q_trimmed_and_wildcards_are_literal(client: TestClient) -> None:
    assert client.get("/api/services", params={"q": "  стрий  "}).json()["total"] == 1
    assert client.get("/api/services", params={"q": "   "}).json()["total"] == 5
    assert client.get("/api/services", params={"q": "%"}).json()["total"] == 1
    assert client.get("/api/services", params={"q": "_"}).json()["total"] == 1
    assert client.get("/api/services", params={"q": "zzz"}).json()["total"] == 0
    assert client.get("/api/services", params={"q": "'; DROP TABLE services;--"}).json()["total"] == 0
    assert client.get("/api/services").json()["total"] == 5


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_types_filter(client: TestClient) -> None:
    data = client.get("/api/services", params={"types": "repair"}).json()
    assert data["total"] == 2
    data = client.get("/api/services", params={"types": "tyres,car_wash"}).json()
    assert data["total"] == 3
    data = client.get("/api/services", params={"types": "tyres", "q": "львів"}).json()
    assert names(data) == ["Шиномонтаж Львів-Центр"]
    assert client.get("/api/services", params={"types": "unused"}).json()["total"] == 0
    assert client.get("/api/services", params={"types": ""}).json()["total"] == 5


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_types_unknown_422(client: TestClient) -> None:
    response = client.get("/api/services", params={"types": "tyres,foo"})
    assert response.status_code == 422
    assert "foo" in response.json()["detail"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_pagination_math(client: TestClient) -> None:
    first = client.get("/api/services", params={"per_page": 2}).json()
    assert (first["total"], first["pages"], len(first["items"])) == (5, 3, 2)
    last = client.get("/api/services", params={"per_page": 2, "page": 3}).json()
    assert len(last["items"]) == 1 and last["page"] == 3
    beyond = client.get("/api/services", params={"per_page": 2, "page": 9}).json()
    assert beyond["items"] == [] and beyond["total"] == 5 and beyond["pages"] == 3
    # сторінки не перетинаються й дають повний список
    all_names = []
    for p in (1, 2, 3):
        all_names += names(client.get("/api/services", params={"per_page": 2, "page": p}).json())
    assert all_names == names(client.get("/api/services").json())
    assert len(set(all_names)) == 5
    # рівно кратна кількість
    assert client.get("/api/services", params={"per_page": 5}).json()["pages"] == 1


@pytest.mark.usefixtures("fixed_now")
def test_empty_db_search(client: TestClient) -> None:
    data = client.get("/api/services").json()
    assert data == {"total": 0, "page": 1, "per_page": 20, "pages": 0, "items": []}


def test_tie_order_by_id(db_session: Session, client: TestClient) -> None:
    db_session.add_all(
        Service(osm_id=f"node/{i}", name="Однакова", address="", settlement="", lat=1, lon=1)
        for i in (1, 2, 3)
    )
    db_session.commit()
    ids = [i["id"] for i in client.get("/api/services").json()["items"]]
    assert ids == sorted(ids)


@pytest.mark.usefixtures("seeded", "fixed_now")
@pytest.mark.parametrize(
    "query",
    [
        {"q": "x" * 101},
        {"page": 0},
        {"page": -1},
        {"page": "abc"},
        {"per_page": 0},
        {"per_page": 101},
        {"per_page": "abc"},
    ],
)
def test_list_validation_422(client: TestClient, query: dict) -> None:
    response = client.get("/api/services", params=query)
    assert response.status_code == 422
    assert response.json()["detail"]


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_list_boundaries_accepted(client: TestClient) -> None:
    assert client.get("/api/services", params={"q": "x" * 100, "per_page": 100}).status_code == 200
    assert client.get("/api/services", params={"per_page": 1}).json()["pages"] == 5


@pytest.mark.usefixtures("seeded", "fixed_now")
def test_list_open_status(client: TestClient) -> None:
    items = {i["name"]: i["open_status"] for i in client.get("/api/services").json()["items"]}
    assert items["Автомийка №1"] == "open"
    assert items["СТО Автомайстер"] == "unknown"
    assert items["сто на Липовій"] == "closed"


# ---------------------------------------------------------------- довідники

@pytest.mark.usefixtures("seeded")
def test_service_types_order_and_counts_exact(client: TestClient) -> None:
    data = client.get("/api/service-types").json()
    assert [(d["name"], d["count"]) for d in data] == [
        ("Автомийка", 1),
        ("Діагностика", 1),
        ("Єдиний без сервісів", 0),
        ("СТО", 2),
        ("Шиномонтаж", 2),
    ]


def test_service_types_empty(client: TestClient) -> None:
    assert client.get("/api/service-types").json() == []


@pytest.fixture()
def settlements(db_session: Session) -> None:
    for name, kind in [
        ("Яворів", "town"), ("Львів", "city"), ("Ірпінь", "city"), ("Їжакевичі", "village"),
        ("Єлизаветин", "village"), ("Жовква", "town"), ("Дрогобич", "city"), ("Ґринів", "village"),
        ("Гола Пристань", "town"), ("Іванів", "town"), ("Ів'яни", "village"), ("Ємці", "village"),
    ]:
        db_session.add(Settlement(name=name, kind=kind, lat=49.5, lon=24.0))
    db_session.commit()


@pytest.mark.usefixtures("settlements")
def test_settlements_ukrainian_order(client: TestClient) -> None:
    data = client.get("/api/settlements").json()
    got = [d["name"] for d in data]
    assert got == [
        "Гола Пристань", "Ґринів", "Дрогобич", "Єлизаветин", "Ємці", "Жовква",
        "Іванів", "Ів'яни", "Ірпінь", "Їжакевичі", "Львів", "Яворів",
    ]
    assert set(data[0]) == {"id", "name", "kind", "lat", "lon"}


@pytest.mark.usefixtures("settlements")
def test_settlements_q_filter(client: TestClient) -> None:
    got = lambda q: [d["name"] for d in client.get("/api/settlements", params={"q": q}).json()]  # noqa: E731
    assert got("львів") == ["Львів"]
    assert got("ЛЬВІВ") == ["Львів"]
    assert got("  іван ") == ["Іванів"]
    assert got("ів") == ["Ґринів", "Іванів", "Ів'яни", "Львів", "Яворів"]
    assert got("нема") == []
    assert len(got("")) == 12
    assert got("%") == []


def test_settlements_q_too_long_422(client: TestClient) -> None:
    assert client.get("/api/settlements", params={"q": "x" * 101}).status_code == 422


def test_uk_sort_key_ignores_apostrophes_and_case() -> None:
    assert uk_sort_key("Ів'яни") == uk_sort_key("івяни")
    assert uk_sort_key("ґ") > uk_sort_key("г") and uk_sort_key("ґ") < uk_sort_key("д")
    assert uk_sort_key("abc") < uk_sort_key("а")


# ---------------------------------------------------------------- помилки

def test_unknown_api_route_json_404(client: TestClient) -> None:
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json() == {"detail": "Ресурс не знайдено"}


def test_unhandled_exception_returns_json_500(app: FastAPI) -> None:
    def broken() -> Session:
        raise RuntimeError("секретна деталь")

    app.dependency_overrides[get_db] = broken
    response = TestClient(app, raise_server_exceptions=False).get("/api/service-types")
    assert response.status_code == 500
    assert response.json() == {"detail": "Внутрішня помилка сервера"}
    assert "секретна" not in response.text


def test_casefold_function_handles_null(db_session: Session) -> None:
    from sqlalchemy import text

    assert db_session.execute(text("SELECT py_casefold(NULL)")).scalar() is None
    assert db_session.execute(text("SELECT py_casefold('ЇЖАК')")).scalar() == "їжак"


def test_openapi_has_ukrainian_tags(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    assert spec["info"]["version"] == "0.4.0"
    tags = {t["name"] for t in spec["tags"]}
    assert tags == {"Сервіси", "Довідники", "Службові"}
    for path, methods in spec["paths"].items():
        for op in methods.values():
            assert op["tags"] and op["summary"], path
