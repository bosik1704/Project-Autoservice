"""Тести легкої міграції: додавання source / created_at до старої схеми та незмінність seed-рядків user."""
import sqlite3
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.db import init_db, make_engine
from app.models import Service, ServiceType
from app.services.seed_loader import load_seed

OLD_SCHEMA = """
CREATE TABLE services (
    id INTEGER PRIMARY KEY, osm_id VARCHAR NOT NULL UNIQUE, name VARCHAR NOT NULL,
    address VARCHAR NOT NULL, settlement VARCHAR NOT NULL, lat FLOAT NOT NULL, lon FLOAT NOT NULL,
    phone VARCHAR, website VARCHAR, opening_hours VARCHAR, updated_at DATETIME NOT NULL
);
INSERT INTO services (osm_id, name, address, settlement, lat, lon, updated_at)
VALUES ('node/1', 'Старий', '', 'Львів', 49.8, 24.0, '2026-01-01 00:00:00');
"""


def old_db(tmp_path: Path) -> str:
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA)
    con.commit()
    con.close()
    return f"sqlite:///{path.as_posix()}"


def test_migration_adds_columns_and_is_idempotent(tmp_path: Path) -> None:
    engine = make_engine(old_db(tmp_path))
    assert "source" not in {c["name"] for c in inspect(engine).get_columns("services")}
    init_db(engine)
    init_db(engine)  # повторно — без помилок
    cols = {c["name"] for c in inspect(engine).get_columns("services")}
    assert {"source", "created_at"} <= cols
    with sessionmaker(bind=engine)() as s:
        old = s.query(Service).one()
        assert old.name == "Старий" and old.source == "osm" and old.created_at is None
    engine.dispose()


def test_seed_rerun_keeps_user_rows(tmp_path: Path) -> None:
    import json

    seed = tmp_path / "seed"
    seed.mkdir()
    (seed / "service_types.json").write_text(json.dumps([{"code": "repair", "name_uk": "СТО"}]), encoding="utf-8")
    (seed / "settlements.json").write_text("[]", encoding="utf-8")
    item = {"osm_id": "node/5", "name": "Осм", "address": "", "settlement": "", "lat": 49.8, "lon": 24.0,
            "types": ["repair"]}
    (seed / "services.json").write_text(json.dumps([item]), encoding="utf-8")
    engine = make_engine(f"sqlite:///{(tmp_path / 'n.db').as_posix()}")
    init_db(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        load_seed(s, seed)
        s.add(Service(osm_id="user/1", name="Мій", address="", settlement="Х", lat=50.0, lon=24.0,
                      source="user", types=[s.query(ServiceType).one()]))
        s.commit()
        counts = load_seed(s, seed)
        assert counts["services"] == 2
        user = s.query(Service).filter_by(source="user").one()
        assert (user.name, user.settlement, user.osm_id) == ("Мій", "Х", "user/1")
        assert s.query(Service).filter_by(source="osm").count() == 1
    engine.dispose()


def test_migration_adds_status_keeping_rows_approved(tmp_path: Path) -> None:
    engine = make_engine(old_db(tmp_path))
    init_db(engine)
    init_db(engine)  # ідемпотентно
    assert "status" in {c["name"] for c in inspect(engine).get_columns("services")}
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        assert s.query(Service).one().status == "approved"
        s.add(Service(osm_id="user/9", name="Н", address="", settlement="", lat=50.0, lon=24.0,
                      source="user", status="pending"))
        s.commit()
    init_db(engine)
    with sessionmaker(bind=engine)() as s:
        assert {x.status for x in s.query(Service)} == {"approved", "pending"}
    engine.dispose()


def test_migration_from_pre_status_schema_with_user_row(tmp_path: Path) -> None:
    path = tmp_path / "mid.db"
    con = sqlite3.connect(path)
    con.executescript(OLD_SCHEMA.replace("updated_at DATETIME NOT NULL", "updated_at DATETIME NOT NULL, "
                                         "source TEXT NOT NULL DEFAULT 'osm', created_at DATETIME"))
    con.execute("INSERT INTO services (osm_id, name, address, settlement, lat, lon, updated_at, source) "
                "VALUES ('user/2', 'К', '', '', 50, 24, '2026-01-01', 'user')")
    con.commit()
    con.close()
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    init_db(engine)
    with sessionmaker(bind=engine)() as s:
        assert {x.status for x in s.query(Service)} == {"approved"}
    engine.dispose()
