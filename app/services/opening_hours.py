"""Розбір поля `opening_hours` (практична підмножина формату OSM) і статус «відчинено зараз».

Підтримувана граматика (рядок = правила, розділені ``;``)::

    правило    := "24/7"
                | [дні] інтервали          -- напр. "Mo-Fr 09:00-18:00"
                | [дні] ("off" | "closed")
    дні        := день_або_діапазон ("," день_або_діапазон)*   -- "Mo,We,Fr", "Mo-We,Fr", "Fr-Mo"
    інтервали  := HH:MM-HH:MM ("," HH:MM-HH:MM)*              -- "09:00-13:00, 14:00-18:00"

* Правило без днів діє щодо всіх днів тижня (``09:00-18:00``).
* Діапазон днів може «обертатися» через неділю (``Fr-Mo``).
* Інтервал через північ (``22:00-06:00``) заходить у наступну добу; кінець ``24:00`` дозволений.
* Пізніші правила перекривають попередні для тих самих днів (семантика OSM);
  день, якого не охоплює жодне правило, вважається зачиненим.
* Правила з ``PH`` (свята) / ``SH`` ігноруються (не застосовуються).

Неоднозначність коми. Кома після часового інтервалу (чи ``off``):
  - якщо далі йде час (``HH:MM``) — це продовження списку інтервалів того ж правила
    (``Mo-Sa 09:00-13:00, 14:00-18:00``);
  - якщо далі йде день тижня (``Sa``) — це початок нового правила
    (``Mo-Fr 10:00-22:00,Sa 10:00-15:00``);
  кома у «селекторі днів» (до появи часу, ``Mo,We,Fr 09:00-18:00``) — це перелік днів.

Усе, що не розпізнано (довільний текст, місяці, ``sunrise``, дати тощо) → «unknown»; винятків не кидається.
"""
import re
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from app.config import TIMEZONE

OpenStatus = Literal["open", "closed", "unknown"]

_DAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
_DAY_INDEX = {d: i for i, d in enumerate(_DAYS)}
_DAY_TOKEN = re.compile(r"^(Mo|Tu|We|Th|Fr|Sa|Su|PH|SH)\b")
_INTERVAL = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")
_DAY_ITEM = re.compile(r"^(Mo|Tu|We|Th|Fr|Sa|Su)(?:\s*-\s*(Mo|Tu|We|Th|Fr|Sa|Su))?$")

_MINUTES_IN_DAY = 1440
# Розклад: для кожного дня тижня — інтервали (початок, кінець) у хвилинах від 00:00 цього дня;
# кінець може перевищувати 1440 (заходить у наступну добу).
_Schedule = list[list[tuple[int, int]]]


class _ParseError(ValueError):
    """Рядок не вкладається в підтримувану підмножину."""


def _split_rules(text: str) -> list[str]:
    """Ділить рядок на правила за ';' та за комою перед днем тижня (після вже наявного часу/off)."""
    rules: list[str] = []
    for chunk in text.split(";"):
        current = ""
        for part in chunk.split(","):
            stripped = part.strip()
            if not stripped:
                raise _ParseError("порожня частина")
            has_body = bool(re.search(r"\d|off|closed", current, re.IGNORECASE))
            if current and has_body and _DAY_TOKEN.match(stripped):
                rules.append(current)
                current = stripped
            else:
                current = f"{current},{stripped}" if current else stripped
        if current:
            rules.append(current)
    return rules


def _parse_days(selector: str) -> tuple[set[int], bool]:
    """Повертає (множина днів, чи є в селекторі PH/SH)."""
    days: set[int] = set()
    holiday = False
    for item in selector.split(","):
        item = item.strip()
        if item in ("PH", "SH"):
            holiday = True
            continue
        m = _DAY_ITEM.match(item)
        if not m:
            raise _ParseError(f"день: {item!r}")
        start = _DAY_INDEX[m.group(1)]
        end = _DAY_INDEX[m.group(2)] if m.group(2) else start
        i = start
        while True:
            days.add(i)
            if i == end:
                break
            i = (i + 1) % 7
    return days, holiday


def _parse_intervals(body: str) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for part in body.split(","):
        m = _INTERVAL.match(part.strip())
        if not m:
            raise _ParseError(f"інтервал: {part!r}")
        h1, m1, h2, m2 = (int(g) for g in m.groups())
        if h1 > 23 or m1 > 59 or m2 > 59 or h2 > 24 or (h2 == 24 and m2 != 0):
            raise _ParseError("некоректний час")
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if start == end:
            raise _ParseError("порожній інтервал")
        if end < start:  # через північ
            end += _MINUTES_IN_DAY
        result.append((start, end))
    return result


def _parse(text: str) -> _Schedule:
    """Будує тижневий розклад; кидає _ParseError, якщо формат не підтримується."""
    schedule: _Schedule = [[] for _ in range(7)]
    for rule in _split_rules(text):
        if rule == "24/7":
            for d in range(7):
                schedule[d] = [(0, _MINUTES_IN_DAY)]
            continue
        m = re.search(r"\d|\boff\b|\bclosed\b", rule, re.IGNORECASE)
        if not m:
            raise _ParseError(f"немає часу: {rule!r}")
        selector = rule[: m.start()].strip().rstrip(",").strip()
        body = rule[m.start():].strip()
        if selector:
            days, holiday = _parse_days(selector)
        else:
            days, holiday = set(range(7)), False
        if body.lower() in ("off", "closed"):
            intervals: list[tuple[int, int]] = []
        elif body == "24/7":
            intervals = [(0, _MINUTES_IN_DAY)]
        else:
            intervals = _parse_intervals(body)
        if holiday:
            if days:
                raise _ParseError("PH змішано зі звичайними днями")
            continue  # правила для свят ігноруються
        for d in days:
            schedule[d] = list(intervals)  # перекриття попередніх правил
    return schedule


def _is_open(schedule: _Schedule, weekday: int, minute: int) -> bool:
    for start, end in schedule[weekday]:
        if start <= minute < end:
            return True
    # інтервали попередньої доби, що заходять за північ
    for start, end in schedule[(weekday - 1) % 7]:
        if end > _MINUTES_IN_DAY and minute < end - _MINUTES_IN_DAY:
            return True
    return False


def open_status(opening_hours: str | None, now: datetime) -> OpenStatus:
    """Статус «відчинено зараз» за часом `now` (aware; переводиться в Europe/Kyiv).

    Повертає "open" / "closed" / "unknown" (порожньо, None або нерозпізнано). Не кидає винятків.
    """
    if not opening_hours or not opening_hours.strip():
        return "unknown"
    try:
        schedule = _parse(opening_hours.strip())
        local = now.astimezone(ZoneInfo(TIMEZONE))
        return "open" if _is_open(schedule, local.weekday(), local.hour * 60 + local.minute) else "closed"
    except Exception:
        return "unknown"
