"""Імпорт меж міст Львівщини з OpenStreetMap через Nominatim (ТЗ v1.3, ФВ-4, ФВ-5).

Запуск: python -m scripts.import_boundaries [--from-raw]
Результат: data/raw/nominatim/*.json (сирі відповіді, кеш) та
data/reference/city_boundaries.json - [{name, osm_type, osm_id, geometry}].
Межі використовує scripts.import_osm, щоб сервіс без addr:city отримував назву міста,
а не найближчого мікрорайону з GeoNames. Дані © учасники OpenStreetMap, ODbL 1.0.

Політика Nominatim: не більше 1 запиту за секунду, власний User-Agent, не більше двох
запитів на місто, відповіді кешуються.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterator

from app.config import BASE_DIR
from app.services.geo import haversine_km
from app.services.polygons import point_in_geometry

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "kursova-autoservice-import/0.1"
REQUEST_PAUSE_S = 1.1
REGION = "Львівська область"
MAX_DISTANCE_KM = 3.0
POPULATION_THRESHOLD = 15000
CITY_KINDS = ("обласний центр", "районний центр")
SETTLEMENT_ADDRESSTYPES = frozenset({"city", "town", "village", "suburb", "hamlet"})
COORD_DECIMALS = 5
SIMPLIFY_TOLERANCE = 2e-5  # градусів (~2 м)

RAW_DIR = BASE_DIR / "data" / "raw"
SEED_DIR = BASE_DIR / "data" / "seed"
BOUNDARIES_PATH = BASE_DIR / "data" / "reference" / "city_boundaries.json"


def _warn(message: str) -> None:
    print(f"УВАГА: {message}", file=sys.stderr)


# ---------------------------------------------------------------- перелік міст

def select_cities(
    settlements: list[dict[str, Any]], places: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Обласні/районні центри та пункти з населенням >= 15000 (за GeoNames)."""
    cities = []
    for s in settlements:
        population = 0
        for p in places:
            if p["name"] == s["name"] and haversine_km(s["lat"], s["lon"], p["lat"], p["lon"]) <= 5:
                population = max(population, p["population"])
        if s["kind"] in CITY_KINDS or population >= POPULATION_THRESHOLD:
            cities.append({"name": s["name"], "lat": s["lat"], "lon": s["lon"],
                           "kind": s["kind"], "population": population})
    return sorted(cities, key=lambda c: c["name"].casefold())


# ---------------------------------------------------------------- геометрія

def _iter_points(geometry: dict[str, Any]) -> Iterator[list[float]]:
    coords = geometry.get("coordinates", [])
    if geometry.get("type") == "Polygon":
        coords = [coords]
    for polygon in coords:
        for ring in polygon:
            yield from ring


def distance_to_geometry_km(lat: float, lon: float, geometry: dict[str, Any]) -> float:
    """0, якщо точка всередині; інакше відстань до найближчої вершини межі."""
    if point_in_geometry(lon, lat, geometry):
        return 0.0
    return min(
        (haversine_km(lat, lon, p[1], p[0]) for p in _iter_points(geometry)),
        default=float("inf"),
    )


def _dp(points: list[list[float]], tol: float) -> list[list[float]]:
    """Douglas-Peucker (ітеративно) для ланцюжка точок."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        ax, ay = points[i]
        bx, by = points[j]
        dx, dy = bx - ax, by - ay
        norm = dx * dx + dy * dy
        best, best_k = 0.0, -1
        for k in range(i + 1, j):
            px, py = points[k]
            if norm == 0:
                d = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / norm))
                d = ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5
            if d > best:
                best, best_k = d, k
        if best > tol and best_k >= 0:
            keep[best_k] = True
            stack.append((i, best_k))
            stack.append((best_k, j))
    return [p for p, k in zip(points, keep) if k]


def simplify_ring(ring: list[list[float]], tol: float = SIMPLIFY_TOLERANCE) -> list[list[float]]:
    """Округлює до 5 знаків, спрощує, зберігає замкненість; порожній список, якщо <3 вершин."""
    pts = [[round(p[0], COORD_DECIMALS), round(p[1], COORD_DECIMALS)] for p in ring]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if len(pts) > 3:
        pts = _dp(pts + [pts[0]], tol)[:-1]
    deduped = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
    if len(deduped) < 3:
        return []
    return deduped + [deduped[0]]


def _simplify_polygon(rings: list[list[list[float]]]) -> list[list[list[float]]]:
    result = []
    for i, ring in enumerate(rings):
        simple = simplify_ring(ring)
        if simple:
            result.append(simple)
        elif i == 0:
            return []
    return result


def simplify_geometry(geometry: dict[str, Any]) -> dict[str, Any]:
    if geometry["type"] == "Polygon":
        return {"type": "Polygon", "coordinates": _simplify_polygon(geometry["coordinates"])}
    polys = [p for p in (_simplify_polygon(x) for x in geometry["coordinates"]) if p]
    return {"type": "MultiPolygon", "coordinates": polys}


# ---------------------------------------------------------------- вибір результату

def pick_result(
    results: list[dict[str, Any]], city: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """Підходящий результат Nominatim для міста та причина, якщо його немає."""
    reason = "немає результатів"
    best: tuple[int, dict[str, Any]] | None = None
    for item in results:
        geojson = item.get("geojson") or {}
        category = item.get("category") or item.get("class")
        name = (item.get("name") or "").strip()
        display = item.get("display_name") or ""
        if geojson.get("type") not in ("Polygon", "MultiPolygon"):
            reason = "результат без полігона"
            continue
        if REGION not in display:
            reason = f"не {REGION}"
            continue
        if name.lower().endswith("громада") or display.split(",")[0].strip().lower().endswith("громада"):
            reason = "межі громади, а не міста"
            continue
        is_boundary = category == "boundary" and item.get("type") == "administrative"
        if not is_boundary and category != "place":
            reason = "не адміністративна межа"
            continue
        if item.get("addresstype") not in SETTLEMENT_ADDRESSTYPES:
            reason = f"addresstype {item.get('addresstype')}"
            continue
        if distance_to_geometry_km(city["lat"], city["lon"], geojson) > MAX_DISTANCE_KM:
            reason = f"полігон далі {MAX_DISTANCE_KM:g} км від точки GeoNames"
            continue
        score = (2 if is_boundary else 0) + (1 if name == city["name"] else 0)
        if best is None or score > best[0]:
            best = (score, item)
    if best is None:
        return None, reason
    return best[1], ""


# ---------------------------------------------------------------- мережа та кеш

def fetch_nominatim(query: str) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({
        "q": query, "countrycodes": "ua", "format": "jsonv2", "polygon_geojson": 1,
        "limit": 10, "accept-language": "uk",
    })
    request = urllib.request.Request(f"{NOMINATIM_URL}?{params}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def _cache_path(raw_dir: Path, name: str, attempt: int) -> Path:
    safe = re.sub(r"[^\w'-]", "_", name)
    return raw_dir / "nominatim" / (f"{safe}.json" if attempt == 1 else f"{safe}__{attempt}.json")


def _query(city: dict[str, Any], attempt: int) -> str:
    return city["name"] if attempt == 1 else f"{city['name']}, {REGION}"


def resolve_city(
    city: dict[str, Any], raw_dir: Path, from_raw: bool, state: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """До двох запитів на місто; відповіді кешуються у raw_dir/nominatim.

    Наявний кеш використовується і без --from-raw (щоб не повторювати запити).
    """
    reason = "немає даних"
    for attempt in (1, 2):
        path = _cache_path(raw_dir, city["name"], attempt)
        if path.exists():
            results = json.loads(path.read_text(encoding="utf-8"))
        elif from_raw:
            continue
        else:
            if state.get("requests"):
                time.sleep(REQUEST_PAUSE_S)
            results = fetch_nominatim(_query(city, attempt))
            state["requests"] = state.get("requests", 0) + 1
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
        picked, reason = pick_result(results, city)
        if picked:
            return picked, ""
    return None, reason


def build_boundary(city: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": city["name"],
        "osm_type": item.get("osm_type"),
        "osm_id": item.get("osm_id"),
        "geometry": simplify_geometry(item["geojson"]),
    }


def run(
    from_raw: bool,
    raw_dir: Path = RAW_DIR,
    seed_dir: Path = SEED_DIR,
    out_path: Path = BOUNDARIES_PATH,
) -> dict[str, Any]:
    settlements = json.loads((seed_dir / "settlements.json").read_text(encoding="utf-8"))
    places = json.loads((raw_dir / "geonames_places.json").read_text(encoding="utf-8"))
    cities = select_cities(settlements, places)
    print(f"Міста ({len(cities)}): " + ", ".join(c["name"] for c in cities))
    state: dict[str, Any] = {}
    boundaries, skipped = [], []
    for city in cities:
        try:
            item, reason = resolve_city(city, raw_dir, from_raw, state)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            item, reason = None, f"помилка запиту: {exc}"
        if item is None:
            skipped.append((city["name"], reason))
            _warn(f"{city['name']}: пропущено ({reason})")
            continue
        boundaries.append(build_boundary(city, item))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(boundaries, ensure_ascii=False, separators=(",", ":")) + "\n",
                        encoding="utf-8")
    return {"cities": len(cities), "found": len(boundaries), "skipped": skipped,
            "requests": state.get("requests", 0), "size": out_path.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Імпорт меж міст з OSM через Nominatim")
    parser.add_argument("--from-raw", action="store_true", help="не звертатись до мережі")
    args = parser.parse_args(argv)
    try:
        stats = run(args.from_raw)
    except (OSError, KeyError, ValueError) as exc:
        print(f"ПОМИЛКА: {exc}", file=sys.stderr)
        return 1
    print(f"Меж знайдено: {stats['found']} з {stats['cities']}; запитів: {stats['requests']}; "
          f"файл {stats['size']} байт")
    for name, reason in stats["skipped"]:
        print(f"Пропущено: {name} - {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
