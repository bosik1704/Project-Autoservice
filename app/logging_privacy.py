"""Приватність журналу запитів (НФВ-10): координати не потрапляють у access-лог.

Uvicorn пише в логер `uvicorn.access` повний рядок запиту разом із query-рядком, тобто
`GET /api/services/nearest?lat=49.83826&lon=24.02324 ...`. Фільтр `CoordinateMaskFilter`
замінює значення параметрів `lat` і `lon` на `***` для будь-якого шляху; решта параметрів
лишається. IP-адреса клієнта в журналі зберігається свідомо: вона потрібна для діагностики
зловживань (ліміт додавань, ФВ-28) і сама по собі не визначає місцезнаходження користувача.
"""
import logging
import re

ACCESS_LOGGER = "uvicorn.access"
MASK = "***"
# `lat=`/`lon=` на початку query-рядка або після `?`/`&` (регістр імені не важливий)
_COORD_PARAM = re.compile(r"(?i)(?<=[?&])(lat|lon)=[^&\s#]*")


def mask_coordinates(path: str) -> str:
    """Замінює значення `lat`/`lon` у query-рядку шляху на `***`."""
    if "?" not in path:
        return path
    return _COORD_PARAM.sub(lambda m: f"{m.group(1)}={MASK}", path)


class CoordinateMaskFilter(logging.Filter):
    """Перезаписує аргументи запису access-логу uvicorn: (client, method, full_path, ...)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(mask_coordinates(a) if isinstance(a, str) else a for a in args)
        if isinstance(record.msg, str):
            record.msg = mask_coordinates(record.msg)
        return True


def install_access_log_filter() -> None:
    """Додає фільтр до `uvicorn.access` (ідемпотентно)."""
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(f, CoordinateMaskFilter) for f in logger.filters):
        logger.addFilter(CoordinateMaskFilter())
