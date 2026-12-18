"""Тести CLI scripts/user_services.py."""
from datetime import datetime
from pathlib import Path

import pytest

from app.db import init_db, make_engine
from app.models import Service, ServiceType
from scripts import user_services
from sqlalchemy.orm import sessionmaker


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    engine = make_engine(url)
    init_db(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        t = ServiceType(code="repair", name_uk="СТО")
        s.add(t)
        s.add(Service(osm_id="node/1", name="ОСМ-сервіс", address="", settlement="Львів", lat=49.8, lon=24.0, types=[t]))
        s.add(Service(osm_id="user/2", name="Користувацький", address="", settlement="Жовква", lat=50.05,
                      lon=23.97, source="user", created_at=datetime(2026, 11, 23, 10, 30), types=[t]))
        s.add(Service(osm_id="user/3", name="Другий", address="", settlement="", lat=50.0, lon=24.0, source="user"))
        s.commit()
    engine.dispose()
    return url


def ids(url: str) -> set[int]:
    engine = make_engine(url)
    with sessionmaker(bind=engine)() as s:
        result = {x.id for x in s.query(Service)}
    engine.dispose()
    return result


def test_list(db_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert user_services.main(["--database-url", db_url, "list"]) == 0
    out = capsys.readouterr().out
    assert "Користувацький" in out and "Жовква" in out and "2026-11-23 10:30" in out and "repair" in out
    assert "ОСМ-сервіс" not in out
    assert "Разом: 2" in out


def test_list_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    url = f"sqlite:///{(tmp_path / 'e.db').as_posix()}"
    assert user_services.main(["--database-url", url, "list"]) == 0
    assert "немає" in capsys.readouterr().out


def test_delete_user_rows(db_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert user_services.main(["--database-url", db_url, "delete", "2", "3"]) == 0
    assert "Видалено: 2, 3" in capsys.readouterr().out
    assert ids(db_url) == {1}


def test_delete_refuses_osm_and_reports_missing(db_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert user_services.main(["--database-url", db_url, "delete", "1", "2", "99"]) == 1
    out = capsys.readouterr().out
    assert "Видалено: 2" in out and "заборонено): 1" in out and "Не знайдено: 99" in out
    assert ids(db_url) == {1, 3}
