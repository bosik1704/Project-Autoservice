"""Тести фільтра access-логу без координат (НФВ-10)."""
import logging

import pytest

from app.logging_privacy import (
    ACCESS_LOGGER,
    CoordinateMaskFilter,
    install_access_log_filter,
    mask_coordinates,
)

FMT = '%s - "%s %s HTTP/%s" %d'


def record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, FMT, ("127.0.0.1:5000", "GET", path, "1.1", 200), None
    )


def test_masks_lat_lon_keeps_others() -> None:
    rec = record("/api/services/nearest?lat=49.83826&lon=24.02324&radius_km=10&types=tyres")
    assert CoordinateMaskFilter().filter(rec) is True
    msg = rec.getMessage()
    assert "49.83826" not in msg and "24.02324" not in msg
    assert "lat=***" in msg and "lon=***" in msg
    assert "radius_km=10" in msg and "types=tyres" in msg
    assert "127.0.0.1:5000" in msg and msg.endswith("200")


@pytest.mark.parametrize(
    "path",
    ["/api/services?q=lat", "/api/services/5", "/service/3?x=1", "/api/services?platform=1&lon_x=2", "/"],
)
def test_other_paths_unchanged(path: str) -> None:
    assert mask_coordinates(path) == path
    rec = record(path)
    CoordinateMaskFilter().filter(rec)
    assert path in rec.getMessage()


def test_mask_variants() -> None:
    assert mask_coordinates("/x?radius_km=5&LAT=1.5&lon=") == "/x?radius_km=5&LAT=***&lon=***"
    assert mask_coordinates("/x?lat=1&lat=2") == "/x?lat=***&lat=***"


def test_filter_handles_non_tuple_args() -> None:
    rec = logging.LogRecord("u", logging.INFO, __file__, 1, "GET /n?lat=1&lon=2", None, None)
    CoordinateMaskFilter().filter(rec)
    assert rec.getMessage() == "GET /n?lat=***&lon=***"


def test_install_is_idempotent() -> None:
    logger = logging.getLogger(ACCESS_LOGGER)
    before = [f for f in logger.filters if isinstance(f, CoordinateMaskFilter)]
    try:
        install_access_log_filter()
        install_access_log_filter()
        mine = [f for f in logger.filters if isinstance(f, CoordinateMaskFilter)]
        assert len(mine) == 1
    finally:
        for f in logger.filters[:]:
            if isinstance(f, CoordinateMaskFilter) and f not in before:
                logger.removeFilter(f)


def test_installed_filter_masks_real_log_output(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger(ACCESS_LOGGER)
    install_access_log_filter()
    with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
        logger.info(FMT, "1.2.3.4:1", "GET", "/api/services/nearest?lat=49.1&lon=24.2", "1.1", 200)
    assert "49.1" not in caplog.text and "lat=***" in caplog.text
    for f in logger.filters[:]:
        if isinstance(f, CoordinateMaskFilter):
            logger.removeFilter(f)


def test_lifespan_installs_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    import app.main as main

    monkeypatch.setattr(main, "init_db", lambda: None)  # не чіпаємо реальну БД

    logger = logging.getLogger(ACCESS_LOGGER)
    with TestClient(main.create_app()):
        assert any(isinstance(f, CoordinateMaskFilter) for f in logger.filters)
    for f in logger.filters[:]:
        if isinstance(f, CoordinateMaskFilter):
            logger.removeFilter(f)
