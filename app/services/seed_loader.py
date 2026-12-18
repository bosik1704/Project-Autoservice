"""Завантаження seed-файлів у БД (ідемпотентне)."""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Service, ServiceType, Settlement

SERVICE_FIELDS = ("name", "address", "settlement", "lat", "lon", "phone", "website", "opening_hours")


def _read(seed_dir: Path, name: str) -> list[dict[str, Any]]:
    return json.loads((seed_dir / name).read_text(encoding="utf-8"))


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def load_seed(session: Session, seed_dir: Path) -> dict[str, int]:
    """Upsert типів послуг (за code), населених пунктів (name, kind) і сервісів (osm_id).

    Повертає кількість рядків у таблицях після завантаження.
    """
    types = {t.code: t for t in session.scalars(select(ServiceType))}
    for item in _read(seed_dir, "service_types.json"):
        type_obj = types.get(item["code"])
        if type_obj is None:
            type_obj = ServiceType(code=item["code"], name_uk=item["name_uk"])
            session.add(type_obj)
            types[item["code"]] = type_obj
        else:
            type_obj.name_uk = item["name_uk"]

    settlements = {(s.name, s.kind): s for s in session.scalars(select(Settlement))}
    for item in _read(seed_dir, "settlements.json"):
        key = (item["name"], item["kind"])
        settlement = settlements.get(key)
        if settlement is None:
            settlement = Settlement(name=item["name"], kind=item["kind"], lat=item["lat"], lon=item["lon"])
            session.add(settlement)
            settlements[key] = settlement
        else:
            settlement.lat, settlement.lon = item["lat"], item["lon"]

    # Рядки source='user' (додані користувачами) seed не чіпає: ні не оновлює, ні не видаляє.
    services = {s.osm_id: s for s in session.scalars(select(Service).where(Service.source != "user"))}
    now = datetime.now(timezone.utc)
    for item in _read(seed_dir, "services.json"):
        if str(item["osm_id"]).startswith("user/"):
            continue
        service = services.get(item["osm_id"])
        if service is None:
            service = Service(osm_id=item["osm_id"])
            session.add(service)
            services[item["osm_id"]] = service
        for field in SERVICE_FIELDS:
            setattr(service, field, item.get(field))
        service.updated_at = now
        service.types = [types[code] for code in item.get("types", []) if code in types]

    session.commit()
    return {
        "service_types": _count(session, ServiceType),
        "settlements": _count(session, Settlement),
        "services": _count(session, Service),
    }
