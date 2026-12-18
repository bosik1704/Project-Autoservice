"""Довідники: види послуг і населені пункти."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Service, ServiceType, Settlement, service_service_type
from app.schemas import ServiceTypeWithCount, SettlementOut
from app.services.collation import uk_sort_key

router = APIRouter(tags=["Довідники"])


@router.get(
    "/service-types",
    response_model=list[ServiceTypeWithCount],
    summary="Види послуг",
    description="Усі види послуг за назвою (укр. алфавіт) з кількістю сервісів кожного виду.",
)
def service_types(db: Session = Depends(get_db)) -> list[ServiceTypeWithCount]:
    """Довідник видів послуг."""
    stmt = (
        select(ServiceType, func.count(service_service_type.c.service_id))
        .outerjoin(
            service_service_type,
            (service_service_type.c.type_id == ServiceType.id)
            & service_service_type.c.service_id.in_(
                select(Service.id).where(Service.status == "approved")
            ),
        )
        .group_by(ServiceType.id)
    )
    rows = sorted(db.execute(stmt).all(), key=lambda r: (uk_sort_key(r[0].name_uk), r[0].id))
    return [ServiceTypeWithCount(code=t.code, name=t.name_uk, count=n) for t, n in rows]


@router.get(
    "/settlements",
    response_model=list[SettlementOut],
    summary="Населені пункти",
    description=(
        "Міста й смт для вибору точки пошуку; сортування за українським алфавітом. "
        "Параметр `q` — підрядок без урахування регістру."
    ),
)
def settlements(
    q: str = Query("", max_length=100, description="Фільтр за назвою (0–100 символів)"),
    db: Session = Depends(get_db),
) -> list[SettlementOut]:
    """Довідник населених пунктів."""
    stmt = select(Settlement)
    needle = q.strip().casefold()
    if needle:
        stmt = stmt.where(func.py_casefold(Settlement.name).contains(needle, autoescape=True))
    rows = sorted(db.scalars(stmt), key=lambda r: (uk_sort_key(r.name), r.id))
    return [SettlementOut(id=r.id, name=r.name, kind=r.kind, lat=r.lat, lon=r.lon) for r in rows]
