"""Тести перетворення відповідей Overpass на seed-дані (без мережі)."""
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from app.services.osm_mapping import fallback_name
from scripts import import_osm

FIXTURES = Path(__file__).parent.parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _copy_raw(tmp_path: Path, places: bool = True) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    text = (FIXTURES / "overpass_services_sample.json").read_text(encoding="utf-8")
    (raw / "overpass_services.json").write_text(text, encoding="utf-8")
    if places:
        text = (FIXTURES / "geonames_places_sample.json").read_text(encoding="utf-8")
        (raw / "geonames_places.json").write_text(text, encoding="utf-8")
    return raw


@pytest.fixture()
def places(tmp_path: Path) -> list[dict[str, Any]]:
    return import_osm.load_places(_copy_raw(tmp_path) / "geonames_places.json")


@pytest.fixture()
def services(places: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    built = import_osm.build_services(_load("overpass_services_sample.json"), places)
    return {s["osm_id"]: s for s in built}


def test_load_places_keeps_only_cyrillic_names(places: list[dict[str, Any]]) -> None:
    assert [p["name"] for p in places] == ["Львів", "Дрогобич", "Тестове"]


def test_load_places_missing_file_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert import_osm.load_places(tmp_path / "none.json") == []
    assert "none.json" in capsys.readouterr().err


def test_dedup_missing_coords_and_sorting(services: dict[str, dict[str, Any]]) -> None:
    assert list(services) == ["node/1", "node/3", "node/4", "node/5", "node/6", "node/7", "way/2"]
    assert services["node/1"]["name"] == "СТО «Альфа»"
    assert "node/8" not in services


def test_name_fallbacks(services: dict[str, dict[str, Any]]) -> None:
    assert services["node/3"]["name"] == "СТО"
    assert services["node/4"]["name"] == "Шиномонтаж"
    assert services["node/5"]["name"] == "Автомийка"
    assert services["way/2"]["name"] == "Бета"


def test_address(services: dict[str, dict[str, Any]]) -> None:
    assert services["node/1"]["address"] == "вулиця Городоцька, 100"
    assert services["way/2"]["address"] == "вулиця Шевченка"
    assert services["node/7"]["address"] == ""
    assert services["node/3"]["address"] == ""


def test_settlement_explicit_and_nearest(services: dict[str, dict[str, Any]]) -> None:
    assert services["node/1"]["settlement"] == "Львів"
    assert services["node/3"]["settlement"] == "Львів"
    assert services["way/2"]["settlement"] == "Дрогобич"
    assert services["node/6"]["settlement"] == "Дрогобич"


def test_way_center_coordinates(services: dict[str, dict[str, Any]]) -> None:
    assert (services["way/2"]["lat"], services["way/2"]["lon"]) == (49.35, 23.51)


def test_contacts_and_hours(services: dict[str, dict[str, Any]]) -> None:
    assert services["node/7"]["phone"] == "+380671111111"
    assert services["node/7"]["website"] == "https://koleso.example"
    assert services["node/1"]["phone"] == "+380322000001"
    assert services["node/1"]["opening_hours"] == "Mo-Fr 09:00-18:00"
    assert services["node/3"]["phone"] is None
    assert services["node/3"]["opening_hours"] is None


def test_types(services: dict[str, dict[str, Any]]) -> None:
    assert services["node/1"]["types"] == ["repair"]
    assert services["node/4"]["types"] == ["tyres"]
    assert services["node/6"]["types"] == [
        "car_wash", "diagnostics", "oil_change", "repair", "tyres",
    ]


def test_nearest_place_name_empty() -> None:
    assert import_osm.nearest_place_name(1, 1, []) == ""


def test_service_types_vocabulary() -> None:
    codes = [t["code"] for t in import_osm.build_service_types()]
    assert {"repair", "tyres", "car_wash"} <= set(codes)


def test_nearest_ignores_latin_only_places(services: dict[str, dict[str, Any]]) -> None:
    # node/6 лежить поруч із «Latinville», але назву лише латиницею не використовуємо
    assert services["node/6"]["settlement"] == "Дрогобич"


def test_build_services_counts_sources(places: list[dict[str, Any]]) -> None:
    stats: dict[str, int] = {}
    built = import_osm.build_services(_load("overpass_services_sample.json"), places, stats)
    assert stats["from_addr"] + stats["from_nearest"] == len(built)
    assert stats["from_addr"] >= 1 and stats["from_nearest"] >= 1


def test_run_from_raw_writes_seed(tmp_path: Path) -> None:
    raw = _copy_raw(tmp_path)
    seed = tmp_path / "seed"
    stats = import_osm.run(True, raw_dir=raw, seed_dir=seed, boundaries_path=tmp_path / "none.json")
    assert stats["services"] == 7 and stats["places"] == 3 and stats["fetched"] == []
    assert stats["from_addr"] + stats["from_polygon"] + stats["from_nearest"] == 7
    for name in ("services.json", "service_types.json", "README.md"):
        assert (seed / name).exists()
    assert not (seed / "settlements.json").exists()  # це робить import_geonames
    readme = (seed / "README.md").read_text(encoding="utf-8")
    assert "OpenStreetMap" in readme and "GeoNames" in readme and "CC BY 4.0" in readme
    assert import_osm.SERVICES_QUERY in readme


def test_query_text() -> None:
    assert import_osm.SERVICES_QUERY.endswith("out center tags qt;")
    assert not hasattr(import_osm, "TOWNS_QUERY") and not hasattr(import_osm, "VILLAGES_QUERY")


def test_run_from_raw_without_places_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = _copy_raw(tmp_path, places=False)
    stats = import_osm.run(True, raw_dir=raw, seed_dir=tmp_path / "seed", boundaries_path=tmp_path / "none.json")
    assert stats["places"] == 0
    assert "geonames_places.json" in capsys.readouterr().err
    seeded = json.loads((tmp_path / "seed" / "services.json").read_text(encoding="utf-8"))
    by_id = {s["osm_id"]: s for s in seeded}
    assert by_id["node/6"]["settlement"] == ""


def test_run_from_raw_requires_services(tmp_path: Path) -> None:
    raw = _copy_raw(tmp_path)
    (raw / "overpass_services.json").unlink()
    with pytest.raises(FileNotFoundError):
        import_osm.run(True, raw_dir=raw, seed_dir=tmp_path / "seed", boundaries_path=tmp_path / "none.json")


def test_run_fetches_when_not_from_raw(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []

    def fake_fetch(q: str, retries: int = 3) -> dict[str, Any]:
        calls.append((q, retries))
        return _load("overpass_services_sample.json")

    monkeypatch.setattr(import_osm, "fetch_overpass", fake_fetch)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "geonames_places.json").write_text(
        (FIXTURES / "geonames_places_sample.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    stats = import_osm.run(False, raw_dir=raw, seed_dir=tmp_path / "seed", retries=5,
                           boundaries_path=tmp_path / "none.json")
    assert stats["services"] == 7 and stats["fetched"] == ["services"]
    assert (raw / "overpass_services.json").exists()
    assert calls == [(import_osm.SERVICES_QUERY, 5)]


def test_run_fetch_failure_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_fetch(q: str, retries: int = 3) -> dict[str, Any]:
        raise RuntimeError("Overpass недоступний: test")

    monkeypatch.setattr(import_osm, "fetch_overpass", fake_fetch)
    seed = tmp_path / "seed"
    original_run = import_osm.run
    monkeypatch.setattr(
        import_osm, "run",
        lambda *a, **k: original_run(*a, raw_dir=tmp_path / "raw", seed_dir=seed, **k),
    )
    assert import_osm.main([]) == 1
    assert "ПОМИЛКА" in capsys.readouterr().err
    assert not seed.exists()


def test_main(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: dict[str, Any] = {}

    def fake_run(from_raw: bool, **kwargs: Any) -> dict[str, Any]:
        seen.update(from_raw=from_raw, **kwargs)
        return {"services": 1, "places": 3, "from_addr": 1, "from_polygon": 0, "from_nearest": 0, "fetched": ["services"]}

    monkeypatch.setattr(import_osm, "run", fake_run)
    assert import_osm.main(["--from-raw"]) == 0
    assert "Сервісів: 1" in capsys.readouterr().out
    assert seen == {"from_raw": True, "retries": 3}
    assert import_osm.main(["--retries", "7"]) == 0
    assert seen == {"from_raw": False, "retries": 7}


def test_main_rejects_bad_args() -> None:
    with pytest.raises(SystemExit):
        import_osm.main(["--places-only"])
    with pytest.raises(SystemExit):
        import_osm.main(["--retries", "-1"])


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        (["repair"], "СТО"),
        (["tyres"], "Шиномонтаж"),
        (["car_wash"], "Автомийка"),
        (["oil_change", "repair"], "СТО"),
        (["repair", "tyres"], "Автосервіс"),
        (["car_wash", "tyres"], "Автосервіс"),
        (["oil_change", "repair", "tyres"], "Автосервіс"),
        (["repair", "tyres", "car_wash"], "Автосервіс"),
        (["repair", "car_wash"], "Автосервіс"),
        ([], "Автосервіс"),
        (["oil_change", "electrical"], "Автосервіс"),
        (["electrical"], "Автосервіс"),
    ],
)
def test_fallback_name(codes: list[str], expected: str) -> None:
    assert fallback_name(codes) == expected


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def read(self) -> bytes:
        return self.payload

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_fetch_overpass_retries_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fake_urlopen(request: Any, timeout: int) -> _FakeResponse:
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "busy", {}, None)  # type: ignore[arg-type]
        return _FakeResponse(b'{"elements": []}')

    monkeypatch.setattr(import_osm.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(import_osm.time, "sleep", lambda s: None)
    assert import_osm.fetch_overpass("q") == {"elements": []}
    assert len(calls) == 2


def test_fetch_overpass_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: int) -> _FakeResponse:
        raise urllib.error.URLError("down")

    monkeypatch.setattr(import_osm.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError):
        import_osm.fetch_overpass("q")


@pytest.mark.parametrize("retries", [0, 1, 3])
def test_fetch_overpass_attempts_are_one_plus_retries(
    monkeypatch: pytest.MonkeyPatch, retries: int
) -> None:
    calls: list[str] = []

    def fake_urlopen(request: Any, timeout: int) -> _FakeResponse:
        calls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 504, "slow", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(import_osm.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(import_osm.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError):
        import_osm.fetch_overpass("q", retries=retries)
    assert len(calls) == 1 + retries


def test_fetch_overpass_switches_server_on_other_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def fake_urlopen(request: Any, timeout: int) -> _FakeResponse:
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 500, "err", {}, None)  # type: ignore[arg-type]
        return _FakeResponse(b'{"elements": []}')

    monkeypatch.setattr(import_osm.urllib.request, "urlopen", fake_urlopen)
    assert import_osm.fetch_overpass("q", retries=1) == {"elements": []}
    assert calls == list(import_osm.OVERPASS_URLS)
