"""Pydantic-схеми запитів і відповідей."""
from datetime import datetime
from typing import Literal

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError


class HealthResponse(BaseModel):
    """Відповідь перевірки стану сервера."""

    status: Literal["ok", "error"]
    database: Literal["ok", "error"]


class ServiceTypeOut(BaseModel):
    """Вид послуги."""

    code: str
    name: str


class ServiceShort(BaseModel):
    """Короткий опис сервісу в результатах пошуку."""

    id: int
    name: str
    address: str
    settlement: str
    lat: float
    lon: float
    distance_km: float
    types: list[ServiceTypeOut]
    open_status: Literal["open", "closed", "unknown"]
    source: Literal["osm", "user"] = "osm"
    created_at: datetime | None = None


class Origin(BaseModel):
    """Точка, відносно якої шукали."""

    lat: float
    lon: float


class NearestResponse(BaseModel):
    """Відповідь `/api/services/nearest`.

    `in_region` — чи точка пошуку в межах Львівської області (ФВ-18):
    якщо `false`, клієнт показує попередження, а пошук усе одно виконується.
    """

    origin: Origin
    radius_km: float
    in_region: bool
    count: int
    items: list[ServiceShort]


OpenStatus = Literal["open", "closed", "unknown"]


class ServiceListItem(BaseModel):
    """Елемент списку сервісів (текстовий пошук), без відстані."""

    id: int
    name: str
    address: str
    settlement: str
    lat: float
    lon: float
    types: list[ServiceTypeOut]
    open_status: OpenStatus
    source: Literal["osm", "user"] = "osm"
    created_at: datetime | None = None


class ServiceListResponse(BaseModel):
    """Сторінка результатів `/api/services`."""

    total: int
    page: int
    per_page: int
    pages: int
    items: list[ServiceListItem]


class ServiceDetail(BaseModel):
    """Повна картка сервісу."""

    id: int
    name: str
    address: str
    settlement: str
    lat: float
    lon: float
    phone: str | None
    website: str | None
    opening_hours: str | None
    open_status: OpenStatus
    types: list[ServiceTypeOut]
    osm_id: str
    osm_url: str | None
    updated_at: datetime
    source: Literal["osm", "user"] = "osm"
    created_at: datetime | None = None
    status: Literal["approved", "pending"] = "approved"


class ServiceTypeWithCount(ServiceTypeOut):
    """Вид послуги з кількістю сервісів."""

    count: int


class SettlementOut(BaseModel):
    """Населений пункт."""

    id: int
    name: str
    kind: str
    lat: float
    lon: float


class ErrorResponse(BaseModel):
    """Помилка API."""

    detail: str


PHONE_ALLOWED = re.compile(r"^[0-9 +\-()]+$")
WEBSITE_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


def _bad(msg: str) -> PydanticCustomError:
    return PydanticCustomError("invalid_value", msg)


class ServiceCreate(BaseModel):
    """Тіло запиту `POST /api/services` (ФВ-27, ФВ-28). Зайві поля відхиляються."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "name": "СТО «Мотор»",
                "types": ["repair", "diagnostics"],
                "lat": 50.0542,
                "lon": 23.9725,
                "address": "вул. Івана Франка, 12",
                "phone": "+380 32 123-45-67",
                "website": "https://example.com",
                "opening_hours": "Mo-Fr 09:00-18:00; Sa 10:00-15:00",
            }
        },
    )

    name: str = Field(description="Назва, 2–100 символів (зайві пробіли прибираються)")
    types: list[str] = Field(description="Коди видів послуг (1–6, з /api/service-types)")
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False, description="Широта, градуси")
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False, description="Довгота, градуси")
    address: str | None = Field(None, description="Адреса, до 150 символів")
    phone: str | None = Field(None, description="Телефон: цифри, пробіли, +, -, (, ); 7–20 цифр")
    website: str | None = Field(None, description="Сайт: http:// або https://, до 200 символів")
    opening_hours: str | None = Field(None, description="Графік у форматі OSM, до 120 символів")
    hp: str | None = Field(None, description="Службове поле-пастка для ботів: має бути порожнім")

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        v = " ".join(v.split())
        if not 2 <= len(v) <= 100:
            raise _bad("Назва має містити від 2 до 100 символів")
        return v

    @field_validator("types")
    @classmethod
    def _types(cls, v: list[str]) -> list[str]:
        v = [c.strip() for c in v]
        if any(not c for c in v):
            raise _bad("Код виду послуги не може бути порожнім")
        v = list(dict.fromkeys(v))
        if not 1 <= len(v) <= 6:
            raise _bad("Потрібно вказати від 1 до 6 видів послуг")
        return v

    @field_validator("address", "opening_hours", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("address")
    @classmethod
    def _address(cls, v: str | None) -> str | None:
        if v is not None and len(v) > 150:
            raise _bad("Адреса: не більше 150 символів")
        return v

    @field_validator("opening_hours")
    @classmethod
    def _hours(cls, v: str | None) -> str | None:
        if v is not None and len(v) > 120:
            raise _bad("Графік роботи: не більше 120 символів")
        return v

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        v = v.strip()
        if not v:
            return None
        digits = sum(ch.isdigit() for ch in v)
        if not PHONE_ALLOWED.match(v) or not 7 <= digits <= 20:
            raise _bad("Телефон: лише цифри, пробіли, +, -, (, ); від 7 до 20 цифр")
        return v

    @field_validator("website", mode="before")
    @classmethod
    def _website(cls, v: object) -> object:
        if not isinstance(v, str):
            return v
        v = v.strip()
        if not v:
            return None
        if not WEBSITE_RE.match(v) or len(v) > 200:
            raise _bad("Сайт: адреса має починатися з http:// або https://, до 200 символів")
        return v
