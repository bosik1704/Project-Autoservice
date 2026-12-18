"""Маршрути пошуку сервісів."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config
from app.db import get_db
from app.models import Service, ServiceType
from app.schemas import (
    ErrorResponse,
    NearestResponse,
    Origin,
    ServiceDetail,
    ServiceListItem,
    ServiceCreate,
    ServiceListResponse,
    ServiceShort,
    ServiceTypeOut,
)
from app.services.geo import bounding_box, haversine_km, in_lviv_oblast
from app.services.locality import resolve_settlement
from app.services.opening_hours import open_status
from app.services.rate_limit import SlidingWindowLimiter, get_create_limiter
from app.services.search import find_nearest, page_count, search_services

router = APIRouter(prefix="/services", tags=["Сервіси"])

TYPES_DESCRIPTION = "Коди видів послуг через кому (логіка «АБО»), напр. `tyres,diagnostics`"
OSM_KINDS = ("node", "way", "relation")
LOOPBACK_HOSTS = ("127.0.0.1", "::1")
DUPLICATE_RADIUS_KM = 0.05  # 50 м (ФВ-28)


def get_now() -> datetime:
    """Поточний момент (aware, UTC); підміняється в тестах."""
    return datetime.now(timezone.utc)


def resolve_type_codes(db: Session, types: str | None) -> list[str] | None:
    """Розбирає параметр `types`; невідомі коди дають 422. Порожнє значення = без фільтра."""
    if types is None:
        return None
    codes = list(dict.fromkeys(c.strip() for c in types.split(",") if c.strip()))
    if not codes:
        return None
    known = set(db.scalars(select(ServiceType.code).where(ServiceType.code.in_(codes))))
    unknown = [c for c in codes if c not in known]
    if unknown:
        raise HTTPException(status_code=422, detail=f"Невідомі види послуг: {', '.join(unknown)}")
    return codes


def _types_out(service: Service) -> list[ServiceTypeOut]:
    return [ServiceTypeOut(code=t.code, name=t.name_uk) for t in service.types]


def build_service_detail(db: Session, service_id: int, now: datetime) -> ServiceDetail | None:
    """Збирає картку сервісу (спільно для API та HTML-сторінки); `None`, якщо не знайдено."""
    s = db.get(Service, service_id)
    if s is None or s.status != "approved":
        return None  # сервіси на модерації нікому не показуються
    return _detail_of(s, now)


def _detail_of(s: Service, now: datetime) -> ServiceDetail:
    """Картка з готового ORM-об'єкта (без перевірки статусу)."""
    kind = s.osm_id.partition("/")[0]
    return ServiceDetail(
        id=s.id,
        name=s.name,
        address=s.address,
        settlement=s.settlement,
        lat=s.lat,
        lon=s.lon,
        phone=s.phone,
        website=s.website,
        opening_hours=s.opening_hours,
        open_status=open_status(s.opening_hours, now),
        types=_types_out(s),
        osm_id=s.osm_id,
        osm_url=f"https://www.openstreetmap.org/{s.osm_id}" if kind in OSM_KINDS else None,
        updated_at=s.updated_at,
        source=s.source,
        created_at=s.created_at,
        status=s.status,
    )


def client_ip(request: Request) -> str:
    """IP клієнта.

    `X-Forwarded-For` (лише перше значення) враховується, тільки якщо config.TRUST_PROXY
    і безпосередній з'єднувач — loopback (cloudflared підключається з localhost);
    інакше заголовок ігнорується, щоб клієнт з LAN не міг його підробити.
    """
    peer = request.client.host if request.client else "unknown"
    if config.TRUST_PROXY and peer in LOOPBACK_HOSTS:
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return peer


@router.post(
    "",
    response_model=ServiceDetail,
    status_code=201,
    summary="Додати автосервіс",
    description=(
        "Додає сервіс, якого немає в базі (ФВ-27). Населений пункт визначається автоматично "
        "(межі міста, інакше найближчий населений пункт). Сервіс отримує `source = \"user\"` і "
        "`status = \"pending\"`: він на модерації й не показується в жодному GET-запиті, доки "
        "адміністратор його не схвалить.\n\n"
        "Захист (ФВ-28): точка має бути в межах Львівської області (422); сервіс із такою самою "
        "назвою (без урахування регістру) в радіусі 50 м вважається дублікатом (409, у відповіді "
        "`existing_id`; дублікат серед сервісів на перевірці — 409 з `existing_id: null`); не більше 5 успішних додавань з однієї IP-адреси за годину (429 із "
        "заголовком `Retry-After`); поле `hp` — пастка для ботів, має бути порожнім. "
        "Помилки схеми повертаються стандартним FastAPI-списком `detail`."
    ),
    responses={
        409: {
            "description": (
                "Дублікат: `{\"detail\": \"Такий сервіс уже є поруч\", \"existing_id\": 1}`; "
                "для сервісу на перевірці — `{\"detail\": \"Такий сервіс уже надіслано і він на "
                "перевірці\", \"existing_id\": null}`"
            )
        },
        422: {"model": ErrorResponse, "description": "Помилка валідації / поза областю / невідомі види"},
        429: {"model": ErrorResponse, "description": "Перевищено ліміт додавань"},
    },
)
def create_service(
    body: ServiceCreate = Body(...),
    ip: str = Depends(client_ip),
    db: Session = Depends(get_db),
    limiter: SlidingWindowLimiter = Depends(get_create_limiter),
    now: datetime = Depends(get_now),
) -> ServiceDetail | JSONResponse:
    """Створює сервіс користувача."""
    if body.hp:
        raise HTTPException(status_code=422, detail="Запит відхилено")
    wait = limiter.retry_after(ip)
    if wait:
        return JSONResponse(
            status_code=429,
            content={"detail": "Забагато нових сервісів з вашої адреси. Спробуйте пізніше."},
            headers={"Retry-After": str(wait)},
        )
    if not in_lviv_oblast(body.lat, body.lon):
        raise HTTPException(status_code=422, detail="Точка поза межами Львівської області")
    type_codes = resolve_type_codes(db, ",".join(body.types)) or []
    if body.opening_hours and open_status(body.opening_hours, now) == "unknown":
        raise HTTPException(
            status_code=422,
            detail="Не вдалося розпізнати графік роботи. Приклад: Mo-Fr 09:00-18:00; Sa 10:00-15:00",
        )
    min_lat, max_lat, min_lon, max_lon = bounding_box(body.lat, body.lon, DUPLICATE_RADIUS_KM)
    candidates = db.scalars(
        select(Service).where(
            Service.lat.between(min_lat, max_lat),
            Service.lon.between(min_lon, max_lon),
            func.py_casefold(Service.name) == body.name.casefold(),
        )
    )
    for existing in candidates:
        if haversine_km(body.lat, body.lon, existing.lat, existing.lon) <= DUPLICATE_RADIUS_KM:
            if existing.status != "approved":
                # id сервісу на модерації не розкриваємо
                return JSONResponse(
                    status_code=409,
                    content={
                        "detail": "Такий сервіс уже надіслано і він на перевірці",
                        "existing_id": None,
                    },
                )
            return JSONResponse(
                status_code=409,
                content={"detail": "Такий сервіс уже є поруч", "existing_id": existing.id},
            )
    types = list(db.scalars(select(ServiceType).where(ServiceType.code.in_(type_codes))))
    types.sort(key=lambda t: type_codes.index(t.code))
    moment = now.astimezone(timezone.utc).replace(tzinfo=None)
    service = Service(
        osm_id=f"user/pending-{uuid.uuid4().hex}",
        name=body.name,
        address=body.address or "",
        settlement=resolve_settlement(db, body.lat, body.lon),
        lat=body.lat,
        lon=body.lon,
        phone=body.phone,
        website=body.website,
        opening_hours=body.opening_hours,
        source="user",
        status="pending",
        created_at=moment,
        updated_at=moment,
        types=types,
    )
    db.add(service)
    db.flush()
    service.osm_id = f"user/{service.id}"
    db.commit()
    limiter.record(ip)
    return _detail_of(service, now)


@router.get(
    "/nearest",
    response_model=NearestResponse,
    summary="Найближчі автосервіси",
    description=(
        "Повертає автосервіси в заданому радіусі від точки, відсортовані за зростанням відстані "
        "(гаверсинус, округлення до 0,1 км). Поле `in_region` показує, чи точка в межах "
        "Львівської області; якщо ні — пошук усе одно виконується."
    ),
)
def nearest(
    lat: float = Query(..., ge=-90, le=90, description="Широта точки пошуку, градуси"),
    lon: float = Query(..., ge=-180, le=180, description="Довгота точки пошуку, градуси"),
    radius_km: float = Query(10, ge=1, le=100, description="Радіус пошуку, км (1–100)"),
    types: str | None = Query(None, description=TYPES_DESCRIPTION),
    open_now: bool = Query(False, description="Лише відчинені зараз (Europe/Kyiv)"),
    limit: int = Query(20, ge=1, le=100, description="Максимум результатів (1–100)"),
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> NearestResponse:
    """Пошук найближчих сервісів."""
    codes = resolve_type_codes(db, types)
    results = find_nearest(db, lat, lon, radius_km, codes, open_now, limit, now)
    items = [
        ServiceShort(
            id=s.id,
            name=s.name,
            address=s.address,
            settlement=s.settlement,
            lat=s.lat,
            lon=s.lon,
            distance_km=round(dist, 1),
            types=_types_out(s),
            open_status=status,
            source=s.source,
            created_at=s.created_at,
        )
        for s, dist, status in results
    ]
    return NearestResponse(
        origin=Origin(lat=lat, lon=lon),
        radius_km=radius_km,
        in_region=in_lviv_oblast(lat, lon),
        count=len(items),
        items=items,
    )


@router.get(
    "",
    response_model=ServiceListResponse,
    summary="Текстовий пошук сервісів",
    description=(
        "Пошук за підрядком у назві, адресі або населеному пункті (без урахування регістру, "
        "зокрема кирилиці), з фільтром за видами послуг і пагінацією. "
        "Порядок: назва за алфавітом, потім id."
    ),
)
def list_services(
    q: str = Query("", max_length=100, description="Рядок пошуку (0–100 символів)"),
    types: str | None = Query(None, description=TYPES_DESCRIPTION),
    page: int = Query(1, ge=1, description="Номер сторінки, від 1"),
    per_page: int = Query(20, ge=1, le=100, description="Елементів на сторінці (1–100)"),
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ServiceListResponse:
    """Список сервісів за текстовим запитом."""
    codes = resolve_type_codes(db, types)
    total, services = search_services(db, q.strip(), codes, page, per_page)
    return ServiceListResponse(
        total=total,
        page=page,
        per_page=per_page,
        pages=page_count(total, per_page),
        items=[
            ServiceListItem(
                id=s.id,
                name=s.name,
                address=s.address,
                settlement=s.settlement,
                lat=s.lat,
                lon=s.lon,
                types=_types_out(s),
                open_status=open_status(s.opening_hours, now),
                source=s.source,
                created_at=s.created_at,
            )
            for s in services
        ],
    )


@router.get(
    "/{service_id}",
    response_model=ServiceDetail,
    summary="Картка сервісу",
    description="Повна інформація про сервіс: контакти, графік (сирий рядок OSM), статус «відчинено».",
    responses={404: {"model": ErrorResponse, "description": "Сервіс не знайдено"}},
)
def get_service(
    service_id: int = Path(..., ge=1, description="Ідентифікатор сервісу"),
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> ServiceDetail:
    """Деталі одного сервісу."""
    detail = build_service_detail(db, service_id, now)
    if detail is None:
        raise HTTPException(status_code=404, detail="Сервіс не знайдено")
    return detail
