"""Модерація сервісів, доданих користувачами (ФВ-28).

Запуск:
    python -m scripts.user_services list [--pending] [--database-url URL]
    python -m scripts.user_services approve ID [ID ...] [--database-url URL]
    python -m scripts.user_services delete ID [ID ...] [--database-url URL]

Нові сервіси користувачів мають статус `pending` (на перевірці) і не видні нікому в застосунку.
`list` показує спочатку сервіси на перевірці, потім схвалені (`--pending` — лише перші);
`approve` схвалює сервіси (вони з'являються в пошуку); `delete` видаляє (відхиляє) їх.
Усі команди діють лише на записи з source = 'user'; OSM-записи не змінюються.
"""
import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import DATABASE_URL
from app.db import init_db, make_engine
from app.models import Service


STATUS_LABEL = {"pending": "на перевірці", "approved": "схвалено"}


def _list(session, pending_only: bool = False) -> int:
    stmt = select(Service).where(Service.source == "user")
    if pending_only:
        stmt = stmt.where(Service.status == "pending")
    # спочатку на перевірці ('pending' < 'approved' за зворотним порядком), потім схвалені
    rows = sorted(session.scalars(stmt), key=lambda s: (s.status != "pending", s.id))
    if not rows:
        print("Сервісів на перевірці немає" if pending_only else "Сервісів, доданих користувачами, немає")
        return 0
    header = ("id", "статус", "назва", "види", "населений пункт", "lat", "lon", "створено")
    table = [header]
    for s in rows:
        table.append((
            str(s.id), STATUS_LABEL.get(s.status, s.status), s.name, ",".join(t.code for t in s.types),
            s.settlement, f"{s.lat:.5f}", f"{s.lon:.5f}",
            s.created_at.strftime("%Y-%m-%d %H:%M") if s.created_at else "",
        ))
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    for r in table:
        print("  ".join(cell.ljust(w) for cell, w in zip(r, widths)).rstrip())
    print(f"Разом: {len(rows)}")
    return 0


def _approve(session, ids: list[int]) -> int:
    approved, refused, missing = [], [], []
    for sid in dict.fromkeys(ids):
        service = session.get(Service, sid)
        if service is None:
            missing.append(sid)
        elif service.source != "user":
            refused.append(sid)
        else:
            service.status = "approved"
            approved.append(sid)
    session.commit()
    if approved:
        print(f"Схвалено: {', '.join(map(str, approved))}")
    if refused:
        print(f"Пропущено (не є сервісами користувачів): {', '.join(map(str, refused))}")
    if missing:
        print(f"Не знайдено: {', '.join(map(str, missing))}")
    return 0 if approved and not (refused or missing) else 1


def _delete(session, ids: list[int]) -> int:
    deleted, refused, missing = [], [], []
    for sid in dict.fromkeys(ids):
        service = session.get(Service, sid)
        if service is None:
            missing.append(sid)
        elif service.source != "user":
            refused.append(sid)
        else:
            session.delete(service)
            deleted.append(sid)
    session.commit()
    if deleted:
        print(f"Видалено: {', '.join(map(str, deleted))}")
    if refused:
        print(f"Пропущено (не є сервісами користувачів, видалення заборонено): {', '.join(map(str, refused))}")
    if missing:
        print(f"Не знайдено: {', '.join(map(str, missing))}")
    return 0 if deleted and not (refused or missing) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сервіси, додані користувачами")
    parser.add_argument("--database-url", default=DATABASE_URL)
    sub = parser.add_subparsers(dest="command", required=True)
    lst = sub.add_parser("list", help="показати сервіси користувачів (спочатку на перевірці)")
    lst.add_argument("--pending", action="store_true", help="лише сервіси на перевірці")
    approve = sub.add_parser("approve", help="схвалити сервіси користувачів за id (стануть видимими)")
    approve.add_argument("ids", nargs="+", type=int)
    delete = sub.add_parser("delete", help="видалити (відхилити) сервіси користувачів за id")
    delete.add_argument("ids", nargs="+", type=int)
    args = parser.parse_args(argv)

    engine = make_engine(args.database_url)
    init_db(engine)
    try:
        with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
            if args.command == "list":
                return _list(session, args.pending)
            if args.command == "approve":
                return _approve(session, args.ids)
            return _delete(session, args.ids)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
