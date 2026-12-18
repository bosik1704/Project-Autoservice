"""Тести визначення населеного пункту (app/services/locality.py)."""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Settlement
from app.services.locality import load_city_boundaries, resolve_settlement

SQUARE = {"type": "Polygon", "coordinates": [[[24.0, 49.8], [24.1, 49.8], [24.1, 49.9], [24.0, 49.9], [24.0, 49.8]]]}


def make_file(tmp_path: Path) -> Path:
    path = tmp_path / "b.json"
    path.write_text(json.dumps([{"name": "Квадрат", "geometry": SQUARE}], ensure_ascii=False), encoding="utf-8")
    return path


def add_settlements(db: Session) -> None:
    db.add_all(
        [
            Settlement(name="Північ", kind="city", lat=50.5, lon=24.0),
            Settlement(name="Південь", kind="city", lat=49.0, lon=24.0),
        ]
    )
    db.commit()


def test_polygon_wins_over_nearest(db_session: Session, tmp_path: Path) -> None:
    add_settlements(db_session)
    path = make_file(tmp_path)
    assert resolve_settlement(db_session, 49.85, 24.05, path) == "Квадрат"


def test_nearest_when_outside_polygon(db_session: Session, tmp_path: Path) -> None:
    add_settlements(db_session)
    path = make_file(tmp_path)
    assert resolve_settlement(db_session, 50.3, 24.0, path) == "Північ"
    assert resolve_settlement(db_session, 49.2, 24.0, path) == "Південь"


def test_empty_when_nothing(db_session: Session, tmp_path: Path) -> None:
    assert resolve_settlement(db_session, 50.0, 24.0, tmp_path / "missing.json") == ""


def test_boundaries_cached(tmp_path: Path) -> None:
    path = make_file(tmp_path)
    assert load_city_boundaries(path) is load_city_boundaries(path)
    assert load_city_boundaries(tmp_path / "none.json") == ()
