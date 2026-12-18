"""Тести імпорту населених пунктів з GeoNames (без мережі, на мініатюрних дампах)."""
import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from scripts import import_geonames as g


def _geoname(
    gid: int, name: str, code: str, pop: int = 0, alt: str = "", admin1: str = "15",
    fclass: str = "P", lat: float = 49.5, lon: float = 24.0, modified: str = "2020-01-01",
) -> str:
    cols = [str(gid), name, name, alt, str(lat), str(lon), fclass, code, "UA", "", admin1,
            "", "", "", str(pop), "", "", "Europe/Kyiv", modified]
    return "\t".join(cols)


def _alt(aid: int, gid: int, lang: str, name: str, pref: str = "", short: str = "",
         coll: str = "", hist: str = "") -> str:
    return "\t".join([str(aid), str(gid), lang, name, pref, short, coll, hist, "", ""])


def _zip(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("UA.txt", "\n".join(lines) + "\n")
        archive.writestr("readme.txt", "ignored")
    return path


@pytest.fixture()
def dumps(tmp_path: Path) -> tuple[Path, Path]:
    main = _zip(tmp_path / "UA.zip", [
        _geoname(1, "Lviv", "PPLA", 986000, "Lviv,Львов", modified="2026-01-02"),
        _geoname(2, "Drohobych", "PPLA2", 73000),
        _geoname(3, "Zhydachiv", "PPLA3", 10000),
        _geoname(4, "Bigville", "PPL", 5000),
        _geoname(5, "Smallville", "PPL", 4999),
        _geoname(6, "Sykhiv", "PPLX", 150000, "Сихів"),
        _geoname(7, "Ghost", "PPLQ", 0, "Привид"),
        _geoname(8, "Old", "PPLH", 0, "Старе"),
        _geoname(9, "Elsewhere", "PPL", 90000, admin1="05"),
        _geoname(10, "Mount", "MT", 0, fclass="T"),
        _geoname(710554, "Cherven", "PPLA2", 64000, "Cervonohrad,Червоноград"),
        _geoname(12, "Kam'yanka", "PPL", 10000, "Кам’янка,Каменка"),
        _geoname(13, "Latinonly", "PPLA3", 10, "Latinonly"),
        _geoname(14, "Sokal", "PPLA3", 20000, "Sokal,Сокаль,Сокалъ"),
        _geoname(15, "Rudne", "PPL", 7000, "Рудно,Рудне"),
        _geoname(16, "Twin", "PPL", 6000),
        _geoname(17, "Twin", "PPL", 9000),
        "broken\tline",
    ])
    alt = _zip(tmp_path / "alt" / "UA.zip", [
        _alt(1, 1, "uk", "Львів", pref="1"),
        _alt(2, 1, "ru", "Львов"),
        _alt(3, 2, "uk", "Дрогобиц", hist="1"),
        _alt(4, 2, "uk", "Дрогобич"),
        _alt(5, 3, "uk", "Жидачів"),
        _alt(6, 4, "uk", "Великі Мости"),
        _alt(7, 5, "uk", "Малі"),
        _alt(8, 710554, "uk", "Червоноград", pref="1"),
        _alt(9, 710554, "uk", "Шептицький"),
        _alt(10, 12, "uk", "Kam'yanka"),  # не кирилиця - ігнорується
        _alt(11, 14, "uk", "Старий Сокаль", coll="1"),
        _alt(12, 14, "uk", "Сокаль"),
        _alt(13, 15, "ru", "Рудно"),
        _alt(14, 16, "uk", "Двійня"),
        _alt(15, 17, "uk", "Двійня"),
        _alt(16, 99, "uk", "Чужий"),
        _alt(17, 3, "uk", "Жидачів-2", pref="", short="1"),
        "broken",
        "x\tnotanumber\tuk\tНазва",
    ])
    return main, alt


def test_normalize_name_apostrophes() -> None:
    assert g.normalize_name("Кам’янка-Бузька") == "Кам'янка-Бузька"
    assert g.normalize_name("  Пʼятниця  Нова ") == "П'ятниця Нова"


def test_read_places_filters_oblast_and_class(dumps: tuple[Path, Path]) -> None:
    places = g.read_places(dumps[0])
    ids = {p["geonameid"] for p in places}
    assert 9 not in ids and 10 not in ids and 1 in ids
    assert max(p["modified"] for p in places) == "2026-01-02"


def test_read_alternates_only_requested_ids(dumps: tuple[Path, Path]) -> None:
    alt = g.read_alternates(dumps[1], {1, 2})
    assert set(alt) == {1, 2}
    assert alt[2][0]["historic"] is True and alt[1][0]["preferred"] is True


def test_resolve_prefers_uk_preferred_and_skips_historic(dumps: tuple[Path, Path]) -> None:
    places = {p["geonameid"]: p for p in g.read_places(dumps[0])}
    alt = g.read_alternates(dumps[1], set(places))
    assert g.resolve_name(places[1], alt[1]) == ("Львів", "uk")
    assert g.resolve_name(places[2], alt[2]) == ("Дрогобич", "uk")
    assert g.resolve_name(places[14], alt[14]) == ("Сокаль", "uk")  # розмовну пропущено
    assert g.resolve_name(places[3], alt[3]) == ("Жидачів", "uk")  # не коротка форма


def test_resolve_override_beats_data() -> None:
    place = {"geonameid": 710554, "name": "Sheptytskyi", "alternatenames": []}
    alternates = [{"order": 1, "lang": "uk", "name": "Червоноград", "preferred": True,
                   "short": False, "colloquial": False, "historic": False}]
    assert g.resolve_name(place, alternates) == ("Шептицький", "override")


def test_resolve_from_alternatenames_column_with_uk_letters_and_apostrophe(
    dumps: tuple[Path, Path],
) -> None:
    places = {p["geonameid"]: p for p in g.read_places(dumps[0])}
    # uk-рядок без кирилиці не рахується, Каменка (рос.) не має українських літер
    name, source = g.resolve_name(places[12], [
        {"order": 1, "lang": "uk", "name": "Kam'yanka", "preferred": False, "short": False,
         "colloquial": False, "historic": False}])
    assert (name, source) == ("Кам'янка", "alternatenames")


def test_resolve_uk_historic_when_nothing_else() -> None:
    place = {"geonameid": 5000, "name": "Old", "alternatenames": []}
    alternates = [{"order": 1, "lang": "uk", "name": "Старе", "preferred": False,
                   "short": False, "colloquial": False, "historic": True}]
    assert g.resolve_name(place, alternates) == ("Старе", "uk-historic")


def test_resolve_neutral_variant_excluding_russian(dumps: tuple[Path, Path]) -> None:
    places = {p["geonameid"]: p for p in g.read_places(dumps[0])}
    alt = g.read_alternates(dumps[1], set(places))
    # «Рудно» є в ru-назвах, лишається єдиний нейтральний варіант «Рудне»
    assert g.resolve_name(places[15], alt[15]) == ("Рудне", "alternatenames-neutral")


def test_resolve_latin_fallback(dumps: tuple[Path, Path]) -> None:
    places = {p["geonameid"]: p for p in g.read_places(dumps[0])}
    assert g.resolve_name(places[13], []) == ("Latinonly", "latin")
    # лише російська форма з літерою «ы» не береться
    place = {"geonameid": 6000, "name": "Zubeyki", "alternatenames": ["Зубеыки"]}
    assert g.resolve_name(place, []) == ("Zubeyki", "latin")


def test_build_places_excludes_feature_codes(dumps: tuple[Path, Path]) -> None:
    raw = g.read_places(dumps[0])
    places, sources = g.build_places(raw, g.read_alternates(dumps[1], {p["geonameid"] for p in raw}))
    ids = [p["geonameid"] for p in places]
    assert ids == sorted(ids)
    assert not {6, 7, 8, 9, 10} & set(ids)
    assert set(places[0]) == {"geonameid", "name", "feature_code", "population", "lat", "lon"}
    assert sources["latin"] >= 1 and sources["uk"] >= 1


def test_settlement_kind_and_threshold() -> None:
    def kind(code: str, pop: int) -> str | None:
        return g.settlement_kind({"feature_code": code, "population": pop})

    assert kind("PPLA", 1) == "обласний центр"
    assert kind("PPLA2", 1) == "районний центр"
    assert kind("PPLA3", 0) == "центр громади"
    assert kind("PPL", 5000) == "населений пункт"
    assert kind("PPL", 4999) is None
    assert kind("PPLX", 150000) is None


def test_build_settlements_selection_dedup_and_exclusion(dumps: tuple[Path, Path]) -> None:
    raw = g.read_places(dumps[0])
    places, _ = g.build_places(raw, g.read_alternates(dumps[1], {p["geonameid"] for p in raw}))
    settlements, excluded = g.build_settlements(places)
    by_name = {s["name"]: s for s in settlements}
    assert by_name["Львів"]["kind"] == "обласний центр"
    assert by_name["Дрогобич"]["kind"] == "районний центр"
    assert by_name["Жидачів"]["kind"] == "центр громади"
    assert by_name["Шептицький"]["kind"] == "районний центр"
    assert "Великі Мости" in by_name and "Малі" not in by_name
    assert set(by_name["Львів"]) == {"name", "kind", "lat", "lon"}
    # латиницю виключено й повідомлено
    assert "Latinonly" not in by_name and 13 in {p["geonameid"] for p in excluded}
    # дубль «Двійня»: лишається більший (id 17), менший виключено
    assert sum(1 for s in settlements if s["name"] == "Двійня") == 1
    assert 16 in {p["geonameid"] for p in excluded}
    names = [s["name"].casefold() for s in settlements]
    assert names == sorted(names)


def test_run_writes_files(tmp_path: Path, dumps: tuple[Path, Path]) -> None:
    raw_dir, seed_dir = tmp_path / "raw", tmp_path / "seed"
    (raw_dir).mkdir()
    (raw_dir / "overpass_services.json").write_text(
        json.dumps({"osm3s": {"timestamp_osm_base": "2026-11-23T16:12:00Z"}, "elements": []}),
        encoding="utf-8",
    )
    stats = g.run(dumps[0], dumps[1], raw_dir, seed_dir, today=date(2026, 11, 23))
    places = json.loads((raw_dir / "geonames_places.json").read_text(encoding="utf-8"))
    assert len(places) == stats["places"] == stats["cyrillic"] + stats["latin_only"]
    seeded = json.loads((seed_dir / "settlements.json").read_text(encoding="utf-8"))
    assert [s["name"] for s in seeded] == [s["name"] for s in stats["settlements"]]
    meta = json.loads((raw_dir / "geonames_meta.json").read_text(encoding="utf-8"))
    assert meta == {"data_date": "2026-01-02", "processed": "2026-11-23"}
    readme = (seed_dir / "README.md").read_text(encoding="utf-8")
    assert "GeoNames" in readme and "CC BY 4.0" in readme and "OpenStreetMap" in readme
    assert "2026-11-23T16:12:00Z" in readme and "2026-01-02" in readme


def test_main_ok_and_errors(
    tmp_path: Path, dumps: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    original: Any = g.run
    monkeypatch.setattr(
        g, "run",
        lambda gz, az: original(gz, az, tmp_path / "raw", tmp_path / "seed"),
    )
    assert g.main(["--geonames-zip", str(dumps[0]), "--alt-zip", str(dumps[1])]) == 0
    out = capsys.readouterr().out
    assert "Довідник" in out and "Виключено з довідника: Latinonly" in out
    assert g.main(["--geonames-zip", str(tmp_path / "missing.zip"), "--alt-zip", str(dumps[1])]) == 1
    assert "ПОМИЛКА" in capsys.readouterr().err
