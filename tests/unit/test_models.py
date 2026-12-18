"""Тести ORM-моделей."""
from typing import Any

import pytest
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Service, ServiceType, service_service_type


def _service(osm_id: str = "node/1", **kw: Any) -> Service:
    return Service(
        osm_id=osm_id, name="СТО", address="вул. Тестова, 1",
        settlement="Львів", lat=49.84, lon=24.03, **kw,
    )


def _types() -> tuple[ServiceType, ServiceType]:
    return (
        ServiceType(code="tyres", name_uk="Шиномонтаж"),
        ServiceType(code="diagnostics", name_uk="Діагностика"),
    )


def test_many_to_many_both_directions(db_session: Session) -> None:
    t1, t2 = _types()
    svc = _service()
    svc.types = [t1, t2]
    db_session.add(svc)
    db_session.commit()

    assert {t.code for t in svc.types} == {"tyres", "diagnostics"}
    assert t1.services == [svc]
    assert t2.services == [svc]
    assert svc.updated_at is not None
    assert svc.phone is None and svc.website is None and svc.opening_hours is None


def test_osm_id_unique(db_session: Session) -> None:
    db_session.add(_service("node/1"))
    db_session.commit()
    db_session.add(_service("node/1"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_delete_service_cascades_association(db_session: Session) -> None:
    t1, t2 = _types()
    svc = _service()
    svc.types = [t1, t2]
    db_session.add(svc)
    db_session.commit()

    db_session.delete(svc)
    db_session.commit()

    assert db_session.scalar(select(func.count()).select_from(service_service_type)) == 0
    assert db_session.scalar(select(func.count()).select_from(ServiceType)) == 2


def test_delete_type_cascades_association(db_session: Session) -> None:
    t1, t2 = _types()
    svc = _service()
    svc.types = [t1, t2]
    db_session.add(svc)
    db_session.commit()

    db_session.delete(t1)
    db_session.commit()

    db_session.refresh(svc)
    assert [t.code for t in svc.types] == ["diagnostics"]


def test_lat_lon_index_exists(db_session: Session) -> None:
    indexes = inspect(db_session.get_bind()).get_indexes("services")
    assert any(ix["column_names"] == ["lat", "lon"] for ix in indexes)
