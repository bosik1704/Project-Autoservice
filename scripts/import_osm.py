"""Імпорт автосервісів Львівської області з OpenStreetMap.

Запуск: python -m scripts.import_osm [--from-raw] [--retries N]
Результат: data/raw/overpass_services.json (сира відповідь Overpass), data/seed/services.json,
data/seed/service_types.json і README.md. Населені пункти (settlements.json) формує
scripts.import_geonames; тут вони потрібні лише для визначення найближчого пункту сервісу
(data/raw/geonames_places.json).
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
from typing import Any

from app.config import BASE_DIR
from app.services.geo import haversine_km
from app.services.polygons import point_in_geometry
from app.services.osm_mapping import SERVICE_TYPES, fallback_name, map_tags_to_types

OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
USER_AGENT = "kursova-autoservice-import/0.1"

AREA = 'area["ISO3166-2"="UA-46"]->.a;'
SERVICES_QUERY = (
    "[out:json][timeout:120];"
    + AREA
    + '(nwr["shop"="car_repair"](area.a);nwr["shop"="tyres"](area.a);'
    + 'nwr["amenity"="car_wash"](area.a););out center tags qt;'
)

RAW_DIR = BASE_DIR / "data" / "raw"
SEED_DIR = BASE_DIR / "data" / "seed"
BOUNDARIES_PATH = BASE_DIR / "data" / "reference" / "city_boundaries.json"

DEFAULT_RETRIES = 3


# ---------------------------------------------------------------- мережа

def fetch_overpass(query: str, retries: int = DEFAULT_RETRIES) -> dict[str, Any]:
    """Виконує запит до Overpass.

    `retries` — кількість додаткових спроб після першої, тобто всього не більше
    1 + retries спроб (разом для всіх серверів). При 429/504 — пауза й повтор на
    тому ж сервері; при інших помилках — перехід на наступний сервер.
    """
    data = urllib.parse.urlencode({"data": query}).encode()
    last_error: Exception | None = None
    server = 0
    for attempt in range(1 + max(retries, 0)):
        url = OVERPASS_URLS[server % len(OVERPASS_URLS)]
        request = urllib.request.Request(url, data, {"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in (429, 504):
                time.sleep(10 * (attempt + 1))
            else:
                server += 1
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            server += 1
    raise RuntimeError(f"Overpass недоступний: {last_error}")


# ---------------------------------------------------------------- перетворення

def _osm_id(element: dict[str, Any]) -> str:
    return f"{element['type']}/{element['id']}"


def _coords(element: dict[str, Any]) -> tuple[float, float] | None:
    if "lat" in element and "lon" in element:
        return float(element["lat"]), float(element["lon"])
    center = element.get("center")
    if center and "lat" in center and "lon" in center:
        return float(center["lat"]), float(center["lon"])
    return None


_CYRILLIC = re.compile("[Ѐ-ӿ]")


def load_places(path: Path) -> list[dict[str, Any]]:
    """Населені пункти GeoNames для визначення найближчого; лише з кириличною назвою."""
    if not path.exists():
        _warn(f"немає {path.name}: населений пункт без addr:city лишиться порожнім "
              "(спершу виконайте python -m scripts.import_geonames)")
        return []
    places = json.loads(path.read_text(encoding="utf-8"))
    return [p for p in places if _CYRILLIC.search(p["name"])]


def nearest_place_name(lat: float, lon: float, places: list[dict[str, Any]]) -> str:
    """Назва найближчого населеного пункту (порожній рядок, якщо список порожній)."""
    best, best_d = "", float("inf")
    for place in places:
        d = haversine_km(lat, lon, place["lat"], place["lon"])
        if d < best_d:
            best, best_d = place["name"], d
    return best


def load_boundaries(path: Path) -> list[dict[str, Any]]:
    """Межі міст (scripts.import_boundaries); без файлу — попередження і порожній список."""
    if not path.exists():
        _warn(f"немає {path.name}: межі міст не враховуються, пункт визначається за найближчим "
              "пунктом GeoNames (спершу виконайте python -m scripts.import_boundaries)")
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def city_containing(lat: float, lon: float, boundaries: list[dict[str, Any]]) -> str:
    """Назва міста, в межах якого лежить точка (порожній рядок, якщо такого немає)."""
    for boundary in boundaries:
        if point_in_geometry(lon, lat, boundary["geometry"]):
            return boundary["name"]
    return ""


def _first(*values: str | None) -> str | None:
    """Перше непорожнє значення; для списку через `;` — перший елемент."""
    for value in values:
        if value and value.strip():
            return value.split(";")[0].strip()
    return None


def _service_name(tags: dict[str, str], types: list[str]) -> str:
    name = tags.get("name:uk") or tags.get("name")
    if name and name.strip():
        return name.strip()
    return fallback_name(types)


def _address(tags: dict[str, str]) -> str:
    street, house = tags.get("addr:street"), tags.get("addr:housenumber")
    if street and house:
        return f"{street}, {house}"
    return street or ""


def _sort_key(item: dict[str, Any]) -> tuple[str, int]:
    kind, _, number = item["osm_id"].partition("/")
    return kind, int(number)


def build_services(
    raw: dict[str, Any],
    places: list[dict[str, Any]],
    stats: dict[str, int] | None = None,
    boundaries: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Перетворює відповідь Overpass на записи services.json.

    Населений пункт: addr:city/addr:place -> місто, в межах якого лежить точка ->
    найближчий пункт GeoNames. stats (необов'язково) отримує лічильники `from_addr`,
    `from_polygon` і `from_nearest`.
    """
    result: dict[str, dict[str, Any]] = {}
    for element in raw.get("elements", []):
        coords = _coords(element)
        if coords is None:
            continue
        osm_id = _osm_id(element)
        if osm_id in result:
            continue
        tags = element.get("tags", {})
        types = map_tags_to_types(tags)
        settlement = tags.get("addr:city") or tags.get("addr:place")
        if settlement:
            counter = "from_addr"
        else:
            settlement = city_containing(coords[0], coords[1], boundaries or [])
            counter = "from_polygon"
            if not settlement:
                settlement = nearest_place_name(coords[0], coords[1], places)
                counter = "from_nearest"
        if stats is not None:
            stats[counter] = stats.get(counter, 0) + 1
        result[osm_id] = {
            "osm_id": osm_id,
            "name": _service_name(tags, types),
            "address": _address(tags),
            "settlement": settlement,
            "lat": coords[0],
            "lon": coords[1],
            "phone": _first(tags.get("phone"), tags.get("contact:phone")),
            "website": _first(tags.get("website"), tags.get("contact:website")),
            "opening_hours": tags.get("opening_hours") or None,
            "types": types,
        }
    return sorted(result.values(), key=_sort_key)


def build_service_types() -> list[dict[str, str]]:
    return [{"code": code, "name_uk": name} for code, name in SERVICE_TYPES]


# ---------------------------------------------------------------- файли

def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_seed_readme(seed_dir: Path, osm_date: str, geonames_date: str, geonames_processed: str) -> None:
    text = f"""# Початкові дані (seed)

Файли генеруються командами `python -m scripts.import_osm` (автосервіси, види послуг) і
`python -m scripts.import_geonames` (населені пункти); межі міст — командою
`python -m scripts.import_boundaries`; вручну не редагувати.

## Автосервіси (`services.json`, `service_types.json`)

Дані © учасники OpenStreetMap (OpenStreetMap contributors), ліцензія ODbL 1.0:
https://www.openstreetmap.org/copyright

- Дата експорту (стан бази OSM): {osm_date}
- Джерело: Overpass API, область `area["ISO3166-2"="UA-46"]` (Львівська область)
- Відповідність тегів OSM видам послуг: `app/services/osm_mapping.py`

Запит:

```
{SERVICES_QUERY}
```

## Населені пункти (`settlements.json`)

Дані GeoNames (https://www.geonames.org/), ліцензія CC BY 4.0:
https://creativecommons.org/licenses/by/4.0/

- Дата даних GeoNames (найпізніша дата зміни записів області): {geonames_date}
- Дата обробки: {geonames_processed}
- Вибірка: клас `P`, `admin1 = 15` (Львівська область); у довідник входять PPLA (обласний
  центр), PPLA2 (районні центри), PPLA3 (центри громад) і PPL із населенням не менше 5000.
- Українські назви — з таблиці alternateNames GeoNames; офіційні перейменування після 2016 р.
  задано переліком у `scripts/import_geonames.py`.
- Населений пункт сервісу без `addr:city` визначається так: місто, в межах якого лежить
  сервіс (межі нижче), інакше найближчий пункт із повного переліку пунктів області
  (`data/raw/geonames_places.json`).

## Межі міст (`data/reference/city_boundaries.json`)

Межі міст © учасники OpenStreetMap (OpenStreetMap contributors), ліцензія ODbL 1.0:
https://www.openstreetmap.org/copyright. Отримані через Nominatim
(https://nominatim.openstreetmap.org/) командою `python -m scripts.import_boundaries`;
координати спрощено до 5 знаків після коми.
"""
    seed_dir.mkdir(parents=True, exist_ok=True)
    (seed_dir / "README.md").write_text(text, encoding="utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _warn(message: str) -> None:
    print(f"УВАГА: {message}", file=sys.stderr)


def _meta(path: Path) -> dict[str, str]:
    return _read_json(path) if path.exists() else {}


def refresh_seed_readme(raw_dir: Path, seed_dir: Path) -> None:
    """Перезаписує README seed-каталогу за датами обох джерел (з каталогу raw)."""
    services_path = raw_dir / "overpass_services.json"
    osm_date = "невідомо"
    if services_path.exists():
        osm_date = _read_json(services_path).get("osm3s", {}).get("timestamp_osm_base", "невідомо")
    meta = _meta(raw_dir / "geonames_meta.json")
    write_seed_readme(
        seed_dir,
        osm_date,
        meta.get("data_date", "невідомо"),
        meta.get("processed", "невідомо"),
    )


def run(
    from_raw: bool,
    raw_dir: Path = RAW_DIR,
    seed_dir: Path = SEED_DIR,
    retries: int = DEFAULT_RETRIES,
    boundaries_path: Path = BOUNDARIES_PATH,
) -> dict[str, Any]:
    """Завантажує (або читає збережені) автосервіси й записує seed-файли.

    Населені пункти для найближчого-пункту беруться з raw_dir/geonames_places.json
    (лише з кириличною назвою). За невдалого запиту Overpass кидається RuntimeError
    і seed не змінюється.
    """
    services_path = raw_dir / "overpass_services.json"
    fetched: list[str] = []
    if from_raw:
        raw_services = _read_json(services_path)
    else:
        raw_services = fetch_overpass(SERVICES_QUERY, retries=retries)
        _write_json(services_path, raw_services)
        fetched.append("services")

    places = load_places(raw_dir / "geonames_places.json")
    boundaries = load_boundaries(boundaries_path)
    counters: dict[str, int] = {}
    services = build_services(raw_services, places, counters, boundaries)
    _write_json(seed_dir / "service_types.json", build_service_types())
    _write_json(seed_dir / "services.json", services)
    refresh_seed_readme(raw_dir, seed_dir)
    return {
        "services": len(services),
        "places": len(places),
        "from_addr": counters.get("from_addr", 0),
        "from_polygon": counters.get("from_polygon", 0),
        "from_nearest": counters.get("from_nearest", 0),
        "fetched": fetched,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Імпорт автосервісів OSM у seed-файли")
    parser.add_argument("--from-raw", action="store_true", help="не звертатись до мережі")
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help="кількість додаткових спроб після першої для запиту (за замовчуванням 3)",
    )
    args = parser.parse_args(argv)
    if args.retries < 0:
        parser.error("--retries має бути >= 0")
    try:
        stats = run(args.from_raw, retries=args.retries)
    except (RuntimeError, OSError) as exc:
        print(f"ПОМИЛКА: не вдалося отримати обов'язкові дані: {exc}. Seed не змінено.",
              file=sys.stderr)
        return 1
    if stats["fetched"]:
        print("Успішні запити: " + ", ".join(stats["fetched"]))
    print(
        f"Сервісів: {stats['services']} (населений пункт: з addr {stats['from_addr']}, "
        f"за межами міста {stats['from_polygon']}, за найближчим {stats['from_nearest']}); пунктів GeoNames для прив'язки: {stats['places']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
