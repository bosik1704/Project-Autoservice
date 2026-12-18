"""Пошук найближчих сервісів: bbox-відбір у БД + точна відстань (гаверсинус) у Python."""
from datetime import datetime

from math import ceil

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import Service, ServiceType
from app.services.geo import bounding_box, haversine_km
from app.services.opening_hours import OpenStatus, open_status


def find_nearest(
    db: Session,
    lat: float,
    lon: float,
    radius_km: float,
    type_codes: list[str] | None,
    open_now: bool,
    limit: int,
    now: datetime,
) -> list[tuple[Service, float, OpenStatus]]:
    """Сервіси в радіусі, відсортовані за (відстань, id).

    Відстань повертається неокругленою (округлення — на рівні API).
    `type_codes` — логіка «АБО»; `open_now` залишає лише статус "open".
    """
    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius_km)
    stmt = (
        select(Service)
        .where(
            Service.status == "approved",
            Service.lat.between(min_lat, max_lat),
            Service.lon.between(min_lon, max_lon),
        )
        .options(selectinload(Service.types))
    )
    if type_codes:
        stmt = stmt.where(Service.types.any(ServiceType.code.in_(type_codes)))

    found: list[tuple[Service, float, OpenStatus]] = []
    for service in db.scalars(stmt):
        distance = haversine_km(lat, lon, service.lat, service.lon)
        if distance > radius_km:
            continue
        status = open_status(service.opening_hours, now)
        if open_now and status != "open":
            continue
        found.append((service, distance, status))
    found.sort(key=lambda item: (item[1], item[0].id))
    return found[:limit]


def search_services(
    db: Session,
    q: str,
    type_codes: list[str] | None,
    page: int,
    per_page: int,
) -> tuple[int, list[Service]]:
    """Текстовий пошук (ФВ-10): (усього, сторінка сервісів).

    Збіг — підрядок без урахування регістру в назві, адресі або населеному пункті.
    Порівняння йде через SQL-функцію `py_casefold` (див. app/db.py), бо `lower()`/`LIKE`
    в SQLite не нормалізують регістр кирилиці. Порядок: назва (casefold), потім id.
    """
    conditions = [Service.status == "approved"]
    needle = q.casefold()
    if needle:
        conditions.append(
            or_(
                *(
                    func.py_casefold(column).contains(needle, autoescape=True)
                    for column in (Service.name, Service.address, Service.settlement)
                )
            )
        )
    if type_codes:
        conditions.append(Service.types.any(ServiceType.code.in_(type_codes)))

    total = db.scalar(select(func.count()).select_from(Service).where(*conditions)) or 0
    stmt = (
        select(Service)
        .where(*conditions)
        .options(selectinload(Service.types))
        .order_by(func.py_casefold(Service.name), Service.id)
        .limit(per_page)
        .offset((page - 1) * per_page)
    )
    return total, list(db.scalars(stmt))


def page_count(total: int, per_page: int) -> int:
    """Кількість сторінок (0, якщо результатів немає)."""
    return ceil(total / per_page)
