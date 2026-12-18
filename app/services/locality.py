"""Визначення населеного пункту за координатами (ФВ-27).

Порядок: межі міста (data/reference/city_boundaries.json) -> найближчий рядок таблиці
`settlements` -> порожній рядок. Та сама логіка, що й в scripts/import_osm.py.
"""
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.models import Settlement
from app.services.geo import haversine_km
from app.services.polygons import point_in_geometry


@lru_cache(maxsize=4)
def load_city_boundaries(path: Path) -> tuple[dict[str, Any], ...]:
    """Межі міст з файлу (кешується; порожньо, якщо файлу немає)."""
    if not path.exists():
        return ()
    return tuple(json.loads(path.read_text(encoding="utf-8")))


def resolve_settlement(db: Session, lat: float, lon: float, boundaries_path: Path | None = None) -> str:
    """Назва населеного пункту для точки (порожній рядок, якщо визначити не вдалося)."""
    for boundary in load_city_boundaries(boundaries_path or config.CITY_BOUNDARIES_PATH):
        if point_in_geometry(lon, lat, boundary["geometry"]):
            return boundary["name"]
    best, best_d = "", float("inf")
    for s in db.scalars(select(Settlement)):
        d = haversine_km(lat, lon, s.lat, s.lon)
        if d < best_d:
            best, best_d = s.name, d
    return best
