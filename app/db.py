"""Підключення до БД: двигун, сесії, базовий клас моделей."""
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import DATABASE_URL


class Base(DeclarativeBase):
    """Базовий клас ORM-моделей."""


def py_casefold(value: str | None) -> str | None:
    """Регістронезалежне порівняння для Unicode (SQLite `lower()` не знає кирилиці)."""
    return None if value is None else value.casefold()


def _enable_sqlite_fk(dbapi_connection: Any, _record: Any) -> None:
    """Вмикає зовнішні ключі й реєструє SQL-функцію `py_casefold` для кожного з'єднання."""
    dbapi_connection.create_function("py_casefold", 1, py_casefold, deterministic=True)
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def make_engine(url: str) -> Engine:
    """Створює двигун; для SQLite вмикає foreign keys і дозволяє багатопотоковість."""
    is_sqlite = url.startswith("sqlite")
    kwargs: dict[str, Any] = {}
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    if is_sqlite:
        event.listen(engine, "connect", _enable_sqlite_fk)
    return engine


engine: Engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI-залежність: сесія БД на час запиту."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(bind: Engine | None = None) -> None:
    """Створює каталог (для файлової SQLite) і всі таблиці."""
    target = bind or engine
    database = target.url.database
    if target.url.get_backend_name() == "sqlite" and database not in (None, "", ":memory:"):
        Path(database).parent.mkdir(parents=True, exist_ok=True)
    from app import models  # noqa: F401  (реєстрація моделей у metadata)

    Base.metadata.create_all(target)
    migrate_schema(target)


def migrate_schema(target: Engine) -> None:
    """Проста міграція SQLite: додає відсутні стовпці `services.source`, `services.created_at` і `services.status`."""
    if target.url.get_backend_name() != "sqlite":
        return
    columns = {c["name"] for c in inspect(target).get_columns("services")}
    statements = []
    if "source" not in columns:
        statements.append("ALTER TABLE services ADD COLUMN source TEXT NOT NULL DEFAULT 'osm'")
    if "created_at" not in columns:
        statements.append("ALTER TABLE services ADD COLUMN created_at DATETIME")
    if "status" not in columns:
        # наявні рядки (зокрема користувацькі) вже були видимі, тому лишаються схваленими
        statements.append("ALTER TABLE services ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'")
    if statements:
        with target.begin() as conn:
            for stmt in statements:
                conn.execute(text(stmt))
