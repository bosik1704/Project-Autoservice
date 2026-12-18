"""Спільні фікстури: застосунок на тимчасовій SQLite-БД."""
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app import models  # noqa: F401  (реєстрація моделей у metadata)
from app.db import Base, get_db, make_engine
from app.main import create_app


@pytest.fixture()
def db_session(tmp_path: Path) -> Iterator[Session]:
    """Сесія до порожньої файлової БД у тимчасовому каталозі."""
    engine = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def app(db_session: Session) -> FastAPI:
    """Застосунок із підміненою залежністю get_db."""
    application = create_app()
    application.dependency_overrides[get_db] = lambda: db_session
    return application


@pytest.fixture()
def client(app: FastAPI) -> TestClient:
    """HTTP-клієнт (без lifespan, щоб не чіпати реальну БД)."""
    return TestClient(app)
