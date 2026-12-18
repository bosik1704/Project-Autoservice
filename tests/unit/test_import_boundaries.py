"""Тести імпорту меж міст (без мережі)."""
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from scripts import import_boundaries as ib

CITY = {"name": "Тестоград", "lat": 49.5, "lon": 24.5}


def _square(lon: float, lat: float, size: float = 0.05) -> dict[str, Any]:
    return {"type": "Polygon", "coordinates": [[
        [lon - size, lat - size], [lon + size, lat - size], [lon + size, lat + size],
        [lon - size, lat + size], [lon - size, lat - size]]]}


def _item(name: str, display: str, geojson: dict[str, Any], **kw: Any) -> dict[str, Any]:
    base = {"osm_type": "relation", "osm_id": 1, "name": name, "category": "boundary",
            "type": "administrative", "addresstype": "city", "display_name": display,
            "geojson": geojson}
    base.update(kw)
    return base


CITY_ITEM = _item("Тестоград", "Тестоград, Тестівський район, Львівська область, Україна",
                  _square(24.5, 49.5), osm_id=10)
HROMADA = _item("Тестоградська міська громада",
                "Тестоградська міська громада, Тестівський район, Львівська область, Україна",
                _square(24.5, 49.5, 0.3), osm_id=11, addresstype="municipality")
HROMADA_AS_CITY = dict(HROMADA, addresstype="city", osm_id=12)
OTHER_OBLAST = _item("Тестоград", "Тестоград, Київська область, Україна", _square(30.0, 50.0), osm_id=13)
SAME_COORDS_OTHER_OBLAST = _item("Тестоград", "Тестоград, Волинська область, Україна",
                                 _square(24.5, 49.5), osm_id=14)
FAR_VILLAGE = _item("Тестоград", "Тестоград, Жовківський район, Львівська область, Україна",
                    _square(25.5, 49.5), osm_id=15, addresstype="village")


def test_pick_city_boundary_among_noise() -> None:
    results = [OTHER_OBLAST, SAME_COORDS_OTHER_OBLAST, HROMADA, HROMADA_AS_CITY, FAR_VILLAGE, CITY_ITEM]
    picked, reason = ib.pick_result(results, CITY)
    assert picked is CITY_ITEM and reason == ""


@pytest.mark.parametrize("item,expected", [
    (OTHER_OBLAST, "не Львівська область"),
    (SAME_COORDS_OTHER_OBLAST, "не Львівська область"),
    (HROMADA, "межі громади, а не міста"),
    (HROMADA_AS_CITY, "межі громади, а не міста"),
    (FAR_VILLAGE, "від точки GeoNames"),
    (_item("Тестоград", "Тестоград, Львівська область", {"type": "Point", "coordinates": [24.5, 49.5]}),
     "без полігона"),
    (_item("Тестоград", "Тестоград, Львівська область", _square(24.5, 49.5), category="highway"),
     "не адміністративна межа"),
])
def test_pick_rejects(item: dict[str, Any], expected: str) -> None:
    picked, reason = ib.pick_result([item], CITY)
    assert picked is None and expected in reason


def test_pick_no_results() -> None:
    assert ib.pick_result([], CITY) == (None, "немає результатів")


def test_pick_place_fallback_with_polygon() -> None:
    item = _item("Тестоград", "Тестоград, Львівська область, Україна", _square(24.5, 49.5),
                 category="place", type="town")
    assert ib.pick_result([item], CITY)[0] is item


def test_pick_prefers_administrative_boundary() -> None:
    place = _item("Тестоград", "Тестоград, Львівська область", _square(24.5, 49.5),
                  category="place", type="city")
    assert ib.pick_result([place, CITY_ITEM], CITY)[0] is CITY_ITEM


def test_within_three_km_of_point() -> None:
    near = _item("Тестоград", "Тестоград, Львівська область", _square(24.5, 49.52, 0.01))
    assert ib.pick_result([near], CITY)[0] is near  # ~1 км від межі


def test_select_cities() -> None:
    settlements = [
        {"name": "А", "kind": "обласний центр", "lat": 1.0, "lon": 1.0},
        {"name": "Б", "kind": "районний центр", "lat": 2.0, "lon": 2.0},
        {"name": "В", "kind": "населений пункт", "lat": 3.0, "lon": 3.0},
        {"name": "Г", "kind": "населений пункт", "lat": 4.0, "lon": 4.0},
        {"name": "Д", "kind": "центр громади", "lat": 5.0, "lon": 5.0},
    ]
    places = [
        {"name": "В", "population": 20000, "lat": 3.0, "lon": 3.0},
        {"name": "Г", "population": 9000, "lat": 4.0, "lon": 4.0},
        {"name": "Д", "population": 30000, "lat": 50.0, "lon": 50.0},  # інший пункт з тією ж назвою
    ]
    assert [c["name"] for c in ib.select_cities(settlements, places)] == ["А", "Б", "В"]


def test_simplify_geometry_rounds_and_closes() -> None:
    ring = [[24.123456789, 49.0], [24.2, 49.0], [24.2, 49.1], [24.12345, 49.1], [24.123456789, 49.0]]
    simple = ib.simplify_geometry({"type": "Polygon", "coordinates": [ring]})
    out = simple["coordinates"][0]
    assert out[0] == out[-1] and out[0] == [24.12346, 49.0]
    collinear = [[0, 0], [1, 0], [2, 0], [2, 2], [0, 2], [0, 0]]
    assert len(ib.simplify_ring(collinear)[:-1]) == 4
    assert ib.simplify_ring([[0, 0], [1, 1], [0, 0]]) == []


def test_simplify_multipolygon_drops_degenerate() -> None:
    geometry = {"type": "MultiPolygon", "coordinates": [
        [_square(1, 1)["coordinates"][0]], [[[0, 0], [1, 1], [0, 0]]]]}
    assert len(ib.simplify_geometry(geometry)["coordinates"]) == 1


def _prepare(tmp_path: Path) -> tuple[Path, Path]:
    raw, seed = tmp_path / "raw", tmp_path / "seed"
    raw.mkdir()
    seed.mkdir()
    (seed / "settlements.json").write_text(json.dumps([
        {"name": "Тестоград", "kind": "районний центр", "lat": 49.5, "lon": 24.5},
        {"name": "Безмежне", "kind": "обласний центр", "lat": 10.0, "lon": 10.0},
    ]), encoding="utf-8")
    (raw / "geonames_places.json").write_text("[]", encoding="utf-8")
    return raw, seed


def test_run_from_raw_cache(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raw, seed = _prepare(tmp_path)
    cache = raw / "nominatim"
    cache.mkdir()
    (cache / "Тестоград.json").write_text(json.dumps([HROMADA, CITY_ITEM]), encoding="utf-8")
    out = tmp_path / "ref" / "city_boundaries.json"
    stats = ib.run(True, raw_dir=raw, seed_dir=seed, out_path=out)
    assert stats["found"] == 1 and stats["requests"] == 0
    assert stats["skipped"] == [("Безмежне", "немає даних")]
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data[0]["name"] == "Тестоград" and data[0]["osm_id"] == 10
    assert data[0]["geometry"]["type"] == "Polygon"
    assert "Безмежне" in capsys.readouterr().err


def test_run_fetches_with_pause_and_second_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, seed = _prepare(tmp_path)
    queries: list[str] = []
    sleeps: list[float] = []

    def fake_fetch(query: str) -> list[dict[str, Any]]:
        queries.append(query)
        return [CITY_ITEM] if query == "Тестоград, Львівська область" else []

    monkeypatch.setattr(ib, "fetch_nominatim", fake_fetch)
    monkeypatch.setattr(ib.time, "sleep", sleeps.append)
    stats = ib.run(False, raw_dir=raw, seed_dir=seed, out_path=tmp_path / "b.json")
    assert len(queries) == 4  # по два запити на місто, не більше
    assert stats["requests"] == 4 and stats["found"] == 1
    assert len(sleeps) == 3 and all(s >= 1.1 for s in sleeps)
    assert (raw / "nominatim" / "Тестоград__2.json").exists()


def test_run_network_error_skips_city(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw, seed = _prepare(tmp_path)

    def boom(query: str) -> list[dict[str, Any]]:
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(ib, "fetch_nominatim", boom)
    monkeypatch.setattr(ib.time, "sleep", lambda s: None)
    stats = ib.run(False, raw_dir=raw, seed_dir=seed, out_path=tmp_path / "b.json")
    assert stats["found"] == 0 and len(stats["skipped"]) == 2


def test_fetch_nominatim_builds_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Resp:
        def __enter__(self) -> "Resp":
            return self

        def __exit__(self, *a: Any) -> None:
            return None

        def read(self) -> bytes:
            return b"[]"

    def fake_urlopen(request: Any, timeout: int) -> Resp:
        seen["url"], seen["ua"] = request.full_url, request.get_header("User-agent")
        return Resp()

    monkeypatch.setattr(ib.urllib.request, "urlopen", fake_urlopen)
    assert ib.fetch_nominatim("Львів") == []
    assert "polygon_geojson=1" in seen["url"] and "countrycodes=ua" in seen["url"]
    assert seen["ua"] == "kursova-autoservice-import/0.1"


def test_main(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(ib, "run", lambda from_raw: {
        "cities": 2, "found": 1, "skipped": [("X", "причина")], "requests": 3, "size": 100})
    assert ib.main(["--from-raw"]) == 0
    out = capsys.readouterr().out
    assert "Меж знайдено: 1 з 2" in out and "Пропущено: X" in out

    def fail(from_raw: bool) -> dict[str, Any]:
        raise OSError("немає файлу")

    monkeypatch.setattr(ib, "run", fail)
    assert ib.main([]) == 1
