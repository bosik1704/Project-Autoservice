"""Тести HTML-сторінок етапу 5."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Service, ServiceType

XSS_NAME = "<script>alert(1)</script>"


@pytest.fixture()
def svc(db_session: Session) -> Service:
    t = ServiceType(code="tyres", name_uk="Шиномонтаж")
    s = Service(
        osm_id="node/10", name=XSS_NAME, address="вул. Зелена, 1", settlement="Львів",
        lat=49.84, lon=24.03, phone="+380 32 123-45-67", website="https://example.com",
        opening_hours="Mo-Fr 09:00-18:00", types=[t],
    )
    db_session.add_all([t, s])
    db_session.commit()
    return s


def make(db_session: Session, **kw) -> Service:
    s = Service(
        osm_id=kw.pop("osm_id", "node/99"), name="Тест", address="а", settlement="Львів",
        lat=49.8, lon=24.0, **kw,
    )
    db_session.add(s)
    db_session.commit()
    return s


def test_index_page(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert '<html lang="uk">' in r.text
    for marker in ("geo-btn", "geo-link", "omnibox", "suggestions", 'role="listbox"', "open-now", "radius-chip",
                   "radius-menu", "type-chips", "more-btn", "more-panel", "type-filters", "limit-20", "limit-50",
                   "sheet-handle", "origin-clear", "radius-note", "warning", "results", "status-line", 'id="map"',
                   "/static/vendor/leaflet/leaflet.js", "/static/vendor/leaflet/leaflet.css",
                   "/static/js/index.js", "Місто, село або назва сервісу", "Відчинено зараз",
                   'href="/about"', 'href="/docs"', "Про проєкт", "Автосервіс поруч"):
        assert marker in r.text, marker
    # омнібокс з підписом (візуально прихованим)
    assert 'id="omnibox"' in r.text and 'for="omnibox"' in r.text
    assert "Пошук місця або сервісу" in r.text
    assert 'type="search"' in r.text and 'role="combobox"' in r.text
    # ручка шторки має aria-expanded
    assert 'id="sheet-handle"' in r.text and 'aria-expanded="false"' in r.text
    assert 'aria-pressed="false"' in r.text   # чіпи-перемикачі


def test_index_js_structure() -> None:
    from pathlib import Path
    js = Path(__file__).parents[2] / "app" / "static" / "js"
    api = (js / "api.js").read_text(encoding="utf-8")
    index = (js / "index.js").read_text(encoding="utf-8")
    assert "/api/services?" in api
    assert "stadiamaps.com/tiles/" in api
    assert "tiles/alidade_smooth/{z}/{x}/{y}{r}.png" in api   # світла тема
    assert "osm_bright" not in api
    assert "tiles/alidade_smooth_dark/{z}/{x}/{y}{r}.png" in api   # темна тема (v1.10), без CSS-фільтра
    # супутник (ФВ-29): Esri World Imagery + два накладені шари; порядок {z}/{y}/{x}
    assert "World_Imagery/MapServer/tile/{z}/{y}/{x}" in api
    assert "World_Transportation" not in api   # без виділення доріг (v1.11)
    assert "Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}" in api
    assert "autoservice.maptype" in api and "createBaseMap" in api and "Source: Esri, Maxar, Earthstar Geographics" in api
    assert "createBaseMap" in index and "addMapTypeControl" in index
    assert "autoservice.theme" in api and "prefers-color-scheme" in api
    assert "Stadia Maps" in api and "OpenStreetMap" in api   # атрибуція підкладки
    assert "tile.openstreetmap.org" not in api
    assert "Api.searchText" in index
    for token in ("aria-activedescendant", "pointerdown", "aria-expanded", "L.divIcon", "createElementNS"):
        assert token in index or token in api, token
    # геолокація (ФВ-16): захищений контекст, дозволи, параметри виклику
    for token in ("isSecureContext", "navigator.permissions", "enableHighAccuracy: false", "timeout: 10000",
                  "maximumAge: 60000", "geo-help", "Escape"):
        assert token in index, token


def test_theme_toggle_and_inline_script_on_all_pages(client: TestClient, svc: Service) -> None:
    for path in ("/", "/about", "/nope", f"/service/{svc.id}"):
        r = client.get(path)
        assert 'id="theme-toggle"' in r.text, path
        assert 'aria-pressed="false"' in r.text and "Темна тема" in r.text, path
        # inline-скрипт теми — у <head>, до підключення таблиці стилів
        head = r.text.split("</head>")[0]
        assert "autoservice.theme" in head and "dataset.theme" in head, path
        assert head.index("dataset.theme") < head.index("style.css"), path
        assert "prefers-color-scheme" in head, path
        assert "innerHTML" not in r.text, path


def test_logo_and_wordmark(client: TestClient) -> None:
    r = client.get("/")
    assert 'id="i-logo"' in r.text and "#FF6A13" in r.text
    assert "Автосервіс поруч" in r.text
    from pathlib import Path
    fav = (Path(__file__).parents[2] / "app" / "static" / "img" / "favicon.svg").read_text(encoding="utf-8")
    assert "#FF6A13" in fav


def test_geo_help_dialog_markup(client: TestClient) -> None:
    r = client.get("/")
    for marker in ('id="geo-help"', 'role="dialog"', 'aria-labelledby="geo-help-title"',
                   "Як дозволити доступ до місцезнаходження", 'id="geo-help-retry"', "Спробувати ще раз",
                   'id="geo-help-place"', "Обрати населений пункт", 'id="geo-help-close"',
                   "Chrome / Edge на комп'ютері", "Android, Chrome", "iPhone, Safari",
                   "Дозволити класичним програмам доступ до розташування"):
        assert marker in r.text, marker


def test_css_has_theme_tokens_and_chip_wrap() -> None:
    from pathlib import Path
    css = (Path(__file__).parents[2] / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
    assert '[data-theme="dark"]' in css and "#FF6A13" in css and "#15181C" in css
    assert "flex-wrap: wrap" in css                       # чіпи переносяться на ПК
    assert "(max-width: 768px) and (pointer: coarse)" in css   # свайп лише на сенсорних


def test_service_page_has_basemap_attribution_and_buttons(client: TestClient, svc: Service) -> None:
    r = client.get(f"/service/{svc.id}")
    for marker in ('id="back-link"', 'id="route-google"', 'id="route-osm"', 'id="action-call"',
                   'id="action-site"', 'id="action-osm"', "Зателефонувати", "OSM маршрут", "В OpenStreetMap"):
        assert marker in r.text, marker


def test_service_page_without_phone_or_site_has_no_those_buttons(client: TestClient, db_session: Session) -> None:
    s = make(db_session)
    r = client.get(f"/service/{s.id}")
    assert 'id="action-call"' not in r.text and 'id="action-site"' not in r.text
    assert 'id="route-google"' in r.text


@pytest.mark.parametrize(("codes", "expected"), [
    ({"car_wash"}, "drop"), ({"tyres"}, "tyre"), ({"tyres", "car_wash"}, "tyre"),
    ({"repair", "tyres"}, "wrench"), ({"diagnostics"}, "wrench"), (set(), "wrench"),
])
def test_primary_icon(codes: set[str], expected: str) -> None:
    from app.web.routes import primary_icon
    assert primary_icon(codes) == expected


def test_about_page(client: TestClient) -> None:
    r = client.get("/about")
    assert r.status_code == 200
    assert "ODbL" in r.text and "CC BY 4.0" in r.text and "/docs" in r.text
    assert "Автосервіси</strong>" in r.text and "Межі міст</strong>" in r.text
    assert "Overpass API" in r.text and "Nominatim" in r.text
    assert "Автосервіси та межі області" not in r.text
    assert "Python 3.12+" in r.text
    assert "Stadia Maps" in r.text and "OpenStreetMap" in r.text


def test_openapi_description_mentions_geonames(client: TestClient) -> None:
    desc = client.get("/openapi.json").json()["info"]["description"]
    assert "GeoNames (CC BY 4.0)" in desc


def test_service_page_escapes_html(client: TestClient, svc: Service) -> None:
    r = client.get(f"/service/{svc.id}")
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text
    assert "Шиномонтаж" in r.text and "вул. Зелена, 1" in r.text
    assert 'href="tel:+380321234567"' in r.text
    assert "https://example.com" in r.text
    assert "https://www.openstreetmap.org/node/10" in r.text
    assert "destination=49.84,24.03" in r.text
    assert "Назад до результатів" in r.text


def test_service_page_javascript_website_not_link(client: TestClient, db_session: Session) -> None:
    s = make(db_session, website="javascript:alert(1)")
    r = client.get(f"/service/{s.id}")
    assert r.status_code == 200
    assert 'href="javascript:' not in r.text
    assert "javascript:alert(1)" in r.text  # показано як текст


def test_service_page_unknown_hours_and_no_contacts(client: TestClient, db_session: Session) -> None:
    s = make(db_session)
    r = client.get(f"/service/{s.id}")
    assert "Графік не вказано" in r.text
    assert "tel:" not in r.text


@pytest.mark.parametrize("path", ["/service/9999", "/service/abc", "/service/0"])
def test_service_not_found_html(client: TestClient, path: str) -> None:
    r = client.get(path)
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]
    assert "404" in r.text and 'href="/"' in r.text


def test_unknown_html_route_404(client: TestClient) -> None:
    r = client.get("/nope")
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]


def test_unknown_api_route_404_json(client: TestClient) -> None:
    r = client.get("/api/nope")
    assert r.status_code == 404
    assert r.json() == {"detail": "Ресурс не знайдено"}


def test_api_business_404_keeps_message(client: TestClient) -> None:
    r = client.get("/api/services/12345")
    assert r.status_code == 404
    assert r.json() == {"detail": "Сервіс не знайдено"}


@pytest.mark.parametrize("path", [
    "/static/css/style.css", "/static/js/api.js", "/static/js/index.js",
    "/static/js/service.js", "/static/img/favicon.svg",
    "/static/vendor/leaflet/leaflet.js", "/static/vendor/leaflet/leaflet.css",
])
def test_static_files(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 200


def test_index_js_has_no_inner_html() -> None:
    from pathlib import Path
    for name in ("index.js", "service.js", "api.js"):
        text = (Path(__file__).parents[2] / "app" / "static" / "js" / name).read_text(encoding="utf-8")
        assert "innerHTML" not in text


# ---------- Додавання сервісу (ФВ-27, ФВ-28) ----------

def test_index_has_add_service_entry_points_and_pick_banner(client: TestClient) -> None:
    r = client.get("/")
    for marker in ('id="add-btn"', 'id="menu-add"', "Додати сервіс", 'id="pick-banner"',
                   "Клацніть на карті, де розташований сервіс", 'id="pick-confirm"', "Використати цю точку",
                   'id="pick-cancel"', "Скасувати"):
        assert marker in r.text, marker


def test_add_dialog_markup_labels_and_honeypot(client: TestClient) -> None:
    t = client.get("/").text
    assert 'id="add-dialog"' in t and 'role="dialog"' in t and 'aria-modal="true"' in t
    assert 'aria-labelledby="add-title"' in t and 'id="add-title"' in t
    # підписи до полів
    for field in ("add-name", "add-address", "add-phone", "add-website", "add-hours"):
        assert f'for="{field}"' in t and f'id="{field}"' in t, field
    assert 'type="tel"' in t and 'type="url"' in t
    assert "<legend>" in t and 'id="add-types-main"' in t and 'id="add-types-more"' in t
    assert "Mo-Fr 09:00-18:00; Sa 10:00-15:00" in t and 'id="add-hours-help"' in t
    assert 'id="add-coords"' in t and 'id="add-change-place"' in t and "Змінити місце" in t
    assert 'id="add-submit"' in t and 'id="add-error"' in t and 'role="alert"' in t
    # поле-пастка: name=hp, поза фокусом, прихований від скрінрідерів
    hp = t[t.index('id="add-hp"') - 80: t.index('id="add-hp"') + 200]
    assert 'name="hp"' in hp and 'tabindex="-1"' in hp and 'autocomplete="off"' in hp
    assert 'class="hp-field" aria-hidden="true"' in t


def test_add_flow_js_and_empty_state_hook() -> None:
    from pathlib import Path
    js = Path(__file__).parents[2] / "app" / "static" / "js"
    index = (js / "index.js").read_text(encoding="utf-8")
    api = (js / "api.js").read_text(encoding="utf-8")
    assert "/api/services" in api and 'method: "POST"' in api
    for token in ("Не знайшли сервіс? Додайте його", "Відкрити наявний сервіс",
                  "existing_id", "Додано користувачем", "draggable: true", "retryAfter"):
        assert token in index or token in api, token


def test_no_dark_tile_filter_in_css() -> None:
    from pathlib import Path
    css = (Path(__file__).parents[2] / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
    assert ".leaflet-tile-pane" not in css   # v1.10: темна карта — власні плитки Alidade Smooth Dark, без фільтра
    assert "invert(1)" not in css
    assert ".hp-field" in css and "crosshair" in css


def test_map_type_button_on_index_and_service(client: TestClient, svc: Service) -> None:
    from pathlib import Path
    js = Path(__file__).parents[2] / "app" / "static" / "js"
    for path in ("/", f"/service/{svc.id}"):
        t = client.get(path).text
        assert 'id="maptype-btn"' in t and 'aria-pressed="false"' in t and "Супутниковий вигляд" in t, path
        assert "innerHTML" not in t, path
    assert "createBaseMap" in (js / "service.js").read_text(encoding="utf-8")
    for name in ("api.js", "index.js", "service.js"):
        assert "innerHTML" not in (js / name).read_text(encoding="utf-8"), name


def test_about_has_contribute_section(client: TestClient) -> None:
    t = client.get("/about").text
    assert "Як доповнити базу" in t and "Жовкві" in t and "Додати сервіс" in t
    assert "після перевірки адміністратором" in t
    assert "одразу з'явиться" not in t
    assert "OSM Bright" not in t and "Alidade Smooth" in t and "Alidade Smooth Dark" in t
    assert "Esri World Imagery" in t


def test_service_page_marks_user_added(client: TestClient, db_session: Session) -> None:
    from datetime import datetime
    osm = make(db_session)
    assert "Додано користувачем" not in client.get(f"/service/{osm.id}").text   # сервіс з OSM без позначки
    user = make(db_session, osm_id="user/1", source="user", created_at=datetime(2026, 11, 20, 12, 0))
    t = client.get(f"/service/{user.id}").text
    assert 'id="user-badge"' in t and "Додано користувачем" in t
    assert "Додано: 20.11.2026" in t
    assert "в OpenStreetMap" not in t.split("Графік роботи")[1].split("Послуги")[0]


# ---------- Панель опису сервісу та popup мітки (ФВ-22, v1.9) ----------

def test_index_has_details_panel_markup(client: TestClient) -> None:
    r = client.get("/")
    for marker in ('id="details"', 'role="region"', 'aria-labelledby="details-title"', 'id="details-title"',
                   'tabindex="-1"', 'id="details-back"', "Назад до списку", 'id="details-close"',
                   'id="details-retry"', "Спробувати ще раз", 'id="details-skeleton"', 'id="details-error"',
                   'id="details-route"', 'id="details-route-osm"', 'id="details-call"', 'id="details-site"',
                   'id="details-share"', "Поділитися", 'id="details-open-page"', "Відкрити окремою сторінкою",
                   'id="details-hours"', 'id="details-types"', 'id="details-updated"', 'id="list-view"'):
        assert marker in r.text, marker
    assert "innerHTML" not in r.text


def test_details_panel_js_history_and_security() -> None:
    from pathlib import Path
    js = Path(__file__).parents[2] / "app" / "static" / "js"
    index = (js / "index.js").read_text(encoding="utf-8")
    api = (js / "api.js").read_text(encoding="utf-8")
    for name in ("pushState", "popstate", "replaceState", "?service=", "interceptOpen", "metaKey", "navigator.share",
                 "Посилання скопійовано", "noopener", "Api.service("):
        assert name in index, name
    assert '"/api/services/"' in api
    for name in ("innerHTML", "outerHTML", "insertAdjacentHTML"):
        assert name not in index and name not in api, name


def test_popup_and_details_css() -> None:
    from pathlib import Path
    css = (Path(__file__).parents[2] / "app" / "static" / "css" / "style.css").read_text(encoding="utf-8")
    for token in (".svc-popup", ".leaflet-popup-close-button", "width: 32px", ".popup-actions", ".pbtn",
                  ".details-view", ".show-details", "220ms", "-webkit-line-clamp: 2", "prefers-reduced-motion"):
        assert token in css, token


# ---------- Модерація та приватність (ФВ-27, НФВ-10, v1.12) ----------

def _js(name: str) -> str:
    from pathlib import Path
    return (Path(__file__).parents[2] / "app" / "static" / "js" / name).read_text(encoding="utf-8")


def test_api_js_rounds_coordinates_to_three_decimals() -> None:
    import re
    api = _js("api.js")
    assert "function roundCoord" in api and "* 1000) / 1000" in api
    # єдиний будівник запитів округлює lat/lon для обох видів GET-запитів
    assert re.search(r'for \(const key of \["lat", "lon"\]\)', api)
    assert "Object.entries(privateParams(params))" in api
    assert "URLSearchParams(privateParams(params))" in api


def test_index_js_rounds_origin_and_has_no_unrounded_origin() -> None:
    index = _js("index.js")
    assert index.count("roundCoord(") >= 5   # геолокація, клік по карті, setOrigin (2)
    assert "roundCoord(pos.coords.latitude)" in index and "roundCoord(e.latlng.lat)" in index
    assert "round6(pos.coords" not in index and "round6(e.latlng" not in index
    assert "Store.remove(ORIGIN_KEY)" in index   # ✕ стирає точку з localStorage
    # координати форми додавання — місце бізнесу, 5 знаків (коментар у коді)
    assert "toFixed(5)" in index and "не персональні дані" in index


def test_moderation_success_path_has_toast_and_no_fly_to_created_service() -> None:
    index = _js("index.js")
    assert "Дякуємо! Сервіс з'явиться на карті після перевірки." in index
    assert "6000" in index
    for gone in ("pendingItem", "applyPending", "tempLayer"):
        assert gone not in index, gone
    start = index.index("function onAdded")
    body = index[start: index.index("}", index.index("restoreAddFocus", start))]
    assert "flyTo" not in body and "scheduleSearch" not in body and "openPopup" not in body
    assert "Відкрити наявний сервіс" in index and "existing_id" in index


def test_add_dialog_mentions_moderation(client: TestClient) -> None:
    t = client.get("/").text
    assert "Нові сервіси з'являються після перевірки адміністратором." in t


def test_about_has_privacy_section(client: TestClient) -> None:
    t = client.get("/about").text
    assert "Приватність" in t and "≈ 100 м" in t
    assert "не зберігає" in t and "журнал" in t and "localStorage" in t and "✕" in t
    assert "innerHTML" not in t
