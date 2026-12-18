"""Тести завантаження seed у БД та скрипта init_db."""
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Service
from app.services.seed_loader import load_seed
from scripts import import_osm, init_db

FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.fixture()
def seed_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in ("overpass_services.json", "geonames_places.json"):
        source = "overpass_services_sample.json" if name.startswith("overpass") else "geonames_places_sample.json"
        (raw / name).write_text((FIXTURES / source).read_text(encoding="utf-8"), encoding="utf-8")
    seed = tmp_path / "seed"
    import_osm.run(True, raw_dir=raw, seed_dir=seed)
    # settlements.json формує import_geonames: фіксуємо його вручну
    settlements = [
        {"name": "Дрогобич", "kind": "районний центр", "lat": 49.35, "lon": 23.5},
        {"name": "Львів", "kind": "обласний центр", "lat": 49.8397, "lon": 24.0297},
    ]
    (seed / "settlements.json").write_text(json.dumps(settlements, ensure_ascii=False), encoding="utf-8")
    return seed


def test_load_counts_and_relationships(db_session: Session, seed_dir: Path) -> None:
    counts = load_seed(db_session, seed_dir)
    assert counts == {"service_types": 11, "settlements": 2, "services": 7}
    multi = db_session.scalar(select(Service).where(Service.osm_id == "node/6"))
    assert multi is not None
    assert sorted(t.code for t in multi.types) == [
        "car_wash", "diagnostics", "oil_change", "repair", "tyres",
    ]


def test_idempotent(db_session: Session, seed_dir: Path) -> None:
    first = load_seed(db_session, seed_dir)
    second = load_seed(db_session, seed_dir)
    assert first == second


def test_changed_field_and_types_updated(db_session: Session, seed_dir: Path) -> None:
    load_seed(db_session, seed_dir)
    path = seed_dir / "services.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data:
        if item["osm_id"] == "node/1":
            item["name"] = "Нова назва"
            item["types"] = ["tyres"]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    counts = load_seed(db_session, seed_dir)
    assert counts["services"] == 7
    service = db_session.scalar(select(Service).where(Service.osm_id == "node/1"))
    assert service is not None
    assert service.name == "Нова назва"
    assert [t.code for t in service.types] == ["tyres"]


def test_settlement_coordinates_updated(db_session: Session, seed_dir: Path) -> None:
    from app.models import Settlement

    load_seed(db_session, seed_dir)
    path = seed_dir / "settlements.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["lat"] = 1.5
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert load_seed(db_session, seed_dir)["settlements"] == 2
    updated = db_session.scalar(select(Settlement).where(Settlement.name == data[0]["name"]))
    assert updated is not None
    assert updated.lat == 1.5


def test_init_db_script_twice(
    tmp_path: Path, seed_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    url = f"sqlite:///{(tmp_path / 'x.db').as_posix()}"
    assert init_db.main(["--database-url", url], seed_dir=seed_dir) == 0
    first = capsys.readouterr().out
    assert init_db.main(["--database-url", url], seed_dir=seed_dir) == 0
    assert capsys.readouterr().out == first
    assert "сервісів 7" in first
