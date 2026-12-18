"""Модульні тести розбору opening_hours (ФВ-8)."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.opening_hours import open_status

KYIV = ZoneInfo("Europe/Kyiv")


def kyiv(y: int, mo: int, d: int, h: int, mi: int = 0) -> datetime:
    """Aware-момент (UTC), що відповідає київському локальному часові."""
    return datetime(y, mo, d, h, mi, tzinfo=KYIV).astimezone(timezone.utc)


# 2026-11-23 — понеділок (зима, UTC+2).
MON = (2026, 11, 23)
TUE = (2026, 11, 24)
WED = (2026, 11, 25)
THU = (2026, 11, 26)
FRI = (2026, 11, 27)
SAT = (2026, 11, 28)
SUN = (2026, 11, 29)


def test_calendar_assumptions() -> None:
    assert datetime(*MON).weekday() == 0
    assert datetime(2026, 6, 15).weekday() == 0


@pytest.mark.parametrize(
    ("hours", "moment", "expected"),
    [
        ("24/7", kyiv(*SUN, 3, 33), "open"),
        ("Mo-Sa 09:00-18:00", kyiv(*MON, 12), "open"),
        ("Mo-Sa 09:00-18:00", kyiv(*MON, 8, 59), "closed"),
        ("Mo-Sa 09:00-18:00", kyiv(*MON, 18, 0), "closed"),  # кінець не включно
        ("Mo-Sa 09:00-18:00", kyiv(*MON, 9, 0), "open"),  # початок включно
        ("Mo-Sa 09:00-18:00", kyiv(*SUN, 12), "closed"),  # неділі немає
        ("Mo-Fr 09:00-18:00", kyiv(*SAT, 12), "closed"),
        ("Mo-Su 09:00-22:00", kyiv(*SUN, 21, 59), "open"),
        ("Mo-Fr 09:00-19:00; Sa 09:00-15:00", kyiv(*SAT, 14), "open"),
        ("Mo-Fr 09:00-19:00; Sa 09:00-15:00", kyiv(*SAT, 16), "closed"),
        ("Mo-Fr 09:00-19:00; Sa 09:00-15:00", kyiv(*SUN, 10), "closed"),
        ("Mo-Fr 09:00-20:00;Sa 09:00-18:00", kyiv(*SAT, 17), "open"),  # без пробілу
        ("Mo-Fr 09:00-20:00;Sa 09:00-18:00", kyiv(*FRI, 19, 30), "open"),
        # кома між правилами (далі день тижня)
        ("Mo-Fr 10:00-22:00,Sa 10:00-15:00", kyiv(*SAT, 12), "open"),
        ("Mo-Fr 10:00-22:00,Sa 10:00-15:00", kyiv(*SAT, 16), "closed"),
        ("Mo-Fr 10:00-22:00,Sa 10:00-15:00", kyiv(*WED, 21), "open"),
        # кома між інтервалами (далі час)
        ("Mo-Sa 09:00-13:00, 14:00-18:00", kyiv(*MON, 13, 30), "closed"),
        ("Mo-Sa 09:00-13:00, 14:00-18:00", kyiv(*MON, 14, 30), "open"),
        ("Mo-Sa 09:00-13:00, 14:00-18:00", kyiv(*MON, 11), "open"),
        # без днів
        ("09:00-18:00", kyiv(*SUN, 10), "open"),
        ("10:00-20:00", kyiv(*SUN, 9), "closed"),
        # списки днів
        ("Mo,We,Fr 09:00-18:00", kyiv(*WED, 10), "open"),
        ("Mo,We,Fr 09:00-18:00", kyiv(*TUE, 10), "closed"),
        ("Mo-We,Fr 09:00-18:00", kyiv(*TUE, 10), "open"),
        ("Mo-We,Fr 09:00-18:00", kyiv(*THU, 10), "closed"),
        ("Mo-We,Fr 09:00-18:00", kyiv(*FRI, 10), "open"),
        # off / closed
        ("Mo-Su 09:00-18:00; Su off", kyiv(*SUN, 12), "closed"),
        ("Mo-Su 09:00-18:00; Su closed", kyiv(*SUN, 12), "closed"),
        ("Mo-Su 09:00-18:00; Su off", kyiv(*SAT, 12), "open"),
        ("Mo-Sa 09:00-18:00, Su off", kyiv(*SUN, 12), "closed"),
        # обертання діапазону днів
        ("Fr-Mo 10:00-14:00", kyiv(*SUN, 11), "open"),
        ("Fr-Mo 10:00-14:00", kyiv(*MON, 11), "open"),
        ("Fr-Mo 10:00-14:00", kyiv(*WED, 11), "closed"),
        # через північ
        ("22:00-06:00", kyiv(*SUN, 23), "open"),
        ("22:00-06:00", kyiv(*MON, 5, 59), "open"),
        ("22:00-06:00", kyiv(*MON, 6, 0), "closed"),
        ("22:00-06:00", kyiv(*MON, 12), "closed"),
        # після півночі діє правило ПОПЕРЕДНЬОГО дня
        ("Fr 22:00-06:00", kyiv(*SAT, 3), "open"),
        ("Fr 22:00-06:00", kyiv(*FRI, 3), "closed"),
        ("Fr 22:00-06:00", kyiv(*SUN, 3), "closed"),
        # 24:00
        ("Mo-Su 08:00-24:00", kyiv(*MON, 23, 59), "open"),
        ("Mo-Su 08:00-24:00", kyiv(*TUE, 0, 0), "closed"),
        ("Mo-Su 00:00-24:00", kyiv(*TUE, 0, 0), "open"),
        # пізніше правило перекриває раніше
        ("Mo-Fr 09:00-18:00; We 10:00-12:00", kyiv(*WED, 15), "closed"),
        ("Mo-Fr 09:00-18:00; We 10:00-12:00", kyiv(*WED, 11), "open"),
        ("Mo-Fr 09:00-18:00; We 10:00-12:00", kyiv(*TUE, 15), "open"),
        ("24/7; Su off", kyiv(*SUN, 12), "closed"),
        ("24/7; Su off", kyiv(*SAT, 12), "open"),
        # PH ігнорується
        ("Mo-Fr 09:00-18:00; PH off", kyiv(*MON, 12), "open"),
        ("Mo-Fr 09:00-18:00; PH 10:00-12:00", kyiv(*MON, 17), "open"),
        ("Mo-Fr 09:00-18:00, PH off", kyiv(*MON, 12), "open"),
        # відсутні/нерозпізнані
        (None, kyiv(*MON, 12), "unknown"),
        ("", kyiv(*MON, 12), "unknown"),
        ("   ", kyiv(*MON, 12), "unknown"),
        ('"за призначенням"', kyiv(*MON, 12), "unknown"),
        ("за призначенням", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr sunrise-sunset", kyiv(*MON, 12), "unknown"),
        ("Jan-Mar Mo-Fr 09:00-18:00", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr 25:00-26:00", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr 09:00-18:70", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr 09:00-18:00;", kyiv(*MON, 12), "unknown"),
        ("Xx-Fr 09:00-18:00", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr 09:00-09:00", kyiv(*MON, 12), "unknown"),
        ("Mo-Fr 09:00", kyiv(*MON, 12), "unknown"),
    ],
)
def test_open_status(hours: str | None, moment: datetime, expected: str) -> None:
    assert open_status(hours, moment) == expected


def test_never_raises_on_garbage() -> None:
    now = datetime(2026, 11, 23, 10, tzinfo=timezone.utc)
    for junk in ["\x00", "Mo-", "-", ",", ";;", "24/7,", ",24/7", "Mo-Fr 09:00-18:00 off", "((("]:
        assert open_status(junk, now) in ("open", "closed", "unknown")


# --- Часовий пояс та перехід на літній/зимовий час ---------------------------------------

def test_winter_utc_maps_to_kyiv_plus_2() -> None:
    # 2026-01-12 (пн) 07:30 UTC = 09:30 Київ (UTC+2)
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 1, 12, 7, 30, tzinfo=timezone.utc)) == "open"
    # 06:30 UTC = 08:30 Київ
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 1, 12, 6, 30, tzinfo=timezone.utc)) == "closed"
    # межа: 07:00 UTC = 09:00 Київ
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 1, 12, 7, 0, tzinfo=timezone.utc)) == "open"
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 1, 12, 6, 59, tzinfo=timezone.utc)) == "closed"


def test_summer_utc_maps_to_kyiv_plus_3() -> None:
    # межа: 06:00 UTC = 09:00 Київ (UTC+3); за зимового зсуву було б 08:00
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)) == "open"
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 7, 13, 5, 59, tzinfo=timezone.utc)) == "closed"
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 7, 13, 6, 59, tzinfo=timezone.utc)) == "open"
    assert open_status("Mo-Su 09:00-10:00", datetime(2026, 7, 13, 7, 0, tzinfo=timezone.utc)) == "closed"


def test_midnight_crossing_in_utc_changes_kyiv_weekday() -> None:
    # Нд 2026-11-22 22:30 UTC = Пн 2026-11-23 00:30 Київ
    now = datetime(2026, 11, 22, 22, 30, tzinfo=timezone.utc)
    assert open_status("Mo 00:00-01:00", now) == "open"
    assert open_status("Su 00:00-01:00", now) == "closed"


def test_dst_switch_days() -> None:
    # 2026-03-29: 03:00 -> 04:00 (01:00 UTC)
    assert open_status("Mo-Su 04:00-05:00", datetime(2026, 3, 29, 0, 59, tzinfo=timezone.utc)) == "closed"  # 02:59
    assert open_status("Mo-Su 04:00-05:00", datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc)) == "open"  # 04:00
    # 2026-10-25: 04:00 -> 03:00 (01:00 UTC); 00:30 UTC = 03:30 EEST, 01:10 UTC = 03:10 EET
    assert open_status("Mo-Su 03:00-03:35", datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)) == "open"
    assert open_status("Mo-Su 03:00-03:35", datetime(2026, 10, 25, 1, 10, tzinfo=timezone.utc)) == "open"
    assert open_status("Mo-Su 03:00-03:35", datetime(2026, 10, 25, 1, 40, tzinfo=timezone.utc)) == "closed"  # 03:40


def test_other_timezone_input_is_converted() -> None:
    ny = datetime(2026, 11, 23, 3, 0, tzinfo=ZoneInfo("America/New_York"))  # = 10:00 Київ
    assert open_status("Mo 09:30-10:30", ny) == "open"
