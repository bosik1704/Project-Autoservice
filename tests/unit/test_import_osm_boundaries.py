"""Порядок визначення населеного пункту сервісу: addr -> межі міста -> найближчий (без мережі)."""
import json
from pathlib import Path

import pytest

from scripts import import_osm

FIXTURES = Path(__file__).parent.parent / "fixtures"

SQUARE_CITY = {
    "name": "Квадратне",
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[24.0, 49.8], [24.1, 49.8], [24.1, 49.9], [24.0, 49.9], [24.0, 49.8]]],
    },
}


def test_city_containing() -> None:
    assert import_osm.city_containing(49.85, 24.05, [SQUARE_CITY]) == "Квадратне"
    assert import_osm.city_containing(50.5, 24.05, [SQUARE_CITY]) == ""


def test_resolution_order_addr_polygon_nearest() -> None:
    near = [{"name": "Сусідній", "lat": 49.85, "lon": 24.05}]
    raw = {"elements": [
        {"type": "node", "id": 1, "lat": 49.85, "lon": 24.05,
         "tags": {"shop": "tyres", "addr:city": "Власне"}},
        {"type": "node", "id": 2, "lat": 49.85, "lon": 24.05, "tags": {"shop": "tyres"}},
        {"type": "node", "id": 3, "lat": 49.85, "lon": 25.5, "tags": {"shop": "tyres"}},
    ]}
    stats: dict[str, int] = {}
    built = {s["osm_id"]: s for s in import_osm.build_services(raw, near, stats, [SQUARE_CITY])}
    assert built["node/1"]["settlement"] == "Власне"
    assert built["node/2"]["settlement"] == "Квадратне"
    assert built["node/3"]["settlement"] == "Сусідній"
    assert stats == {"from_addr": 1, "from_polygon": 1, "from_nearest": 1}


def test_load_boundaries_missing_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert import_osm.load_boundaries(tmp_path / "none.json") == []
    assert "none.json" in capsys.readouterr().err


def test_run_uses_boundaries_and_readme_attribution(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("overpass_services_sample.json", "geonames_places_sample.json"):
        text = (FIXTURES / name).read_text(encoding="utf-8")
        target = "overpass_services.json" if name.startswith("overpass") else "geonames_places.json"
        (raw / target).write_text(text, encoding="utf-8")
    path = tmp_path / "city_boundaries.json"
    path.write_text(json.dumps([{
        "name": "Квадрат",
        "geometry": {"type": "Polygon",
                     "coordinates": [[[24.0, 49.79], [24.06, 49.79], [24.06, 49.85],
                                      [24.0, 49.85], [24.0, 49.79]]]},
    }]), encoding="utf-8")
    seed = tmp_path / "seed"
    stats = import_osm.run(True, raw_dir=raw, seed_dir=seed, boundaries_path=path)
    assert stats["from_polygon"] >= 1
    seeded = {s["osm_id"]: s for s in json.loads((seed / "services.json").read_text(encoding="utf-8"))}
    assert seeded["node/3"]["settlement"] == "Квадрат"
    readme = (seed / "README.md").read_text(encoding="utf-8")
    assert "Межі міст" in readme and "Nominatim" in readme and "ODbL" in readme
