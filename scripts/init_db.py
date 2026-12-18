"""Створення БД і завантаження seed-даних.

Запуск: python -m scripts.init_db [--database-url URL]
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.config import BASE_DIR, DATABASE_URL
from app.db import init_db, make_engine
from app.services.seed_loader import load_seed

SEED_DIR = BASE_DIR / "data" / "seed"


def main(argv: list[str] | None = None, seed_dir: Path = SEED_DIR) -> int:
    parser = argparse.ArgumentParser(description="Ініціалізація БД із seed-файлів")
    parser.add_argument("--database-url", default=DATABASE_URL)
    args = parser.parse_args(argv)

    engine = make_engine(args.database_url)
    init_db(engine)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        counts = load_seed(session, seed_dir)
    engine.dispose()
    print(
        f"Готово: видів послуг {counts['service_types']}, "
        f"населених пунктів {counts['settlements']}, сервісів {counts['services']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
