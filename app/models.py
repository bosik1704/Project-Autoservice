"""ORM-моделі (див. ТЗ, розділ 6)."""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# Зв'язок M:N «сервіс — вид послуги»
service_service_type = Table(
    "service_service_type",
    Base.metadata,
    Column("service_id", ForeignKey("services.id", ondelete="CASCADE"), primary_key=True),
    Column("type_id", ForeignKey("service_types.id", ondelete="CASCADE"), primary_key=True),
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Settlement(Base):
    """Населений пункт (місто / смт)."""

    __tablename__ = "settlements"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)
    lat: Mapped[float]
    lon: Mapped[float]


class ServiceType(Base):
    """Вид послуги (довідник)."""

    __tablename__ = "service_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String, unique=True)
    name_uk: Mapped[str] = mapped_column(String)

    services: Mapped[list["Service"]] = relationship(
        secondary=service_service_type, back_populates="types", passive_deletes=True
    )


class Service(Base):
    """Автосервіс."""

    __tablename__ = "services"
    __table_args__ = (Index("ix_services_lat_lon", "lat", "lon"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    osm_id: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    address: Mapped[str] = mapped_column(String)
    settlement: Mapped[str] = mapped_column(String)
    lat: Mapped[float]
    lon: Mapped[float]
    phone: Mapped[str | None] = mapped_column(String, default=None)
    website: Mapped[str | None] = mapped_column(String, default=None)
    opening_hours: Mapped[str | None] = mapped_column(String, default=None)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    # Походження запису: 'osm' (імпорт) або 'user' (додано користувачем, ФВ-27)
    source: Mapped[str] = mapped_column(String, default="osm", server_default="osm")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    # Модерація (ФВ-27/28): 'approved' (видимий) або 'pending' (на перевірці, не віддається GET-запитами)
    status: Mapped[str] = mapped_column(String, default="approved", server_default="approved")

    types: Mapped[list[ServiceType]] = relationship(
        secondary=service_service_type, back_populates="services", passive_deletes=True
    )
