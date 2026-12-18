"""Імпорт населених пунктів Львівської області з GeoNames (ТЗ v1.3, ФВ-5).

Запуск: python -m scripts.import_geonames [--geonames-zip PATH] [--alt-zip PATH]
Вхід: дампи GeoNames (UA.zip та alternateNames/UA.zip), завантажені заздалегідь.
Результат:
  data/raw/geonames_places.json  - усі придатні для іменування населені пункти області
                                   (використовує scripts.import_osm для найближчого пункту);
  data/raw/geonames_meta.json    - дати даних (для README);
  data/seed/settlements.json     - довідник для інтерфейсу (ФВ-5).
Дані GeoNames (CC BY 4.0, https://www.geonames.org/) читаються лише як текст.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from app.config import BASE_DIR

RAW_DIR = BASE_DIR / "data" / "raw"
SEED_DIR = BASE_DIR / "data" / "seed"
GEONAMES_ZIP = RAW_DIR / "geonames" / "UA.zip"
ALT_ZIP = RAW_DIR / "geonames" / "alt" / "UA.zip"

ADMIN1_LVIV = "15"
POPULATION_THRESHOLD = 5000

# Типи пунктів, непридатні для іменування сервісів: частини міст, покинуті, історичні тощо.
EXCLUDED_FEATURE_CODES = frozenset({"PPLX", "PPLQ", "PPLH", "PPLW", "PPLCH", "PPLF", "PPLR", "PPLS"})

KIND_BY_CODE = {
    "PPLA": "обласний центр",
    "PPLA2": "районний центр",
    "PPLA3": "центр громади",
}
DEFAULT_KIND = "населений пункт"

# Офіційні перейменування після 2016 р., яких GeoNames може ще не відображати
# або відображати як непріоритетну назву. Ключ - geonameid.
RENAME_OVERRIDES: dict[int, str] = {
    710554: "Шептицький",  # Червоноград -> Шептицький (2024)
    695205: "Рудне",  # GeoNames uk: «Рудно»; офіційна назва смт - Рудне (Львівська міськрада)
}

_CYRILLIC = re.compile("[Ѐ-ӿ]")
_UK_LETTERS = re.compile("[іїєґІЇЄҐ']")
_RU_ONLY_LETTERS = re.compile("[ыэъёЫЭЪЁ]")
_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'", "‘": "'", "`": "'", "´": "'"})


def normalize_name(name: str) -> str:
    """Типографські апострофи -> ASCII ', зайві пробіли прибрано."""
    return " ".join(name.translate(_APOSTROPHES).split())


def has_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC.search(text))


# ---------------------------------------------------------------- читання дампів

def _read_table(zip_path: Path) -> list[list[str]]:
    """Рядки UA.txt з архіву, розбиті за табуляцією (дані лише парсяться)."""
    with zipfile.ZipFile(zip_path) as archive:
        text = archive.read("UA.txt").decode("utf-8")
    return [line.split("\t") for line in text.splitlines() if line.strip()]


def read_places(zip_path: Path) -> list[dict[str, Any]]:
    """Населені пункти (клас P) Львівської області з потрібними полями."""
    result = []
    for row in _read_table(zip_path):
        if len(row) < 19 or row[6] != "P" or row[10] != ADMIN1_LVIV:
            continue
        result.append(
            {
                "geonameid": int(row[0]),
                "name": row[1],
                "alternatenames": row[3].split(",") if row[3] else [],
                "feature_code": row[7],
                "population": int(row[14] or 0),
                "lat": float(row[4]),
                "lon": float(row[5]),
                "modified": row[18],
            }
        )
    return result


def read_alternates(zip_path: Path, ids: set[int]) -> dict[int, list[dict[str, Any]]]:
    """Альтернативні назви (таблиця alternateNames) для заданих geonameid."""
    result: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in _read_table(zip_path):
        if len(row) < 8:
            continue
        try:
            geoname_id = int(row[1])
        except ValueError:
            continue
        if geoname_id not in ids:
            continue
        flags = [f == "1" for f in (row + [""] * 8)[4:8]]
        result[geoname_id].append(
            {
                "order": int(row[0]) if row[0].isdigit() else 0,
                "lang": row[2],
                "name": row[3],
                "preferred": flags[0],
                "short": flags[1],
                "colloquial": flags[2],
                "historic": flags[3],
            }
        )
    return result


# ---------------------------------------------------------------- українські назви

def resolve_name(
    place: dict[str, Any], alternates: list[dict[str, Any]]
) -> tuple[str, str]:
    """Українська назва пункту та спосіб її отримання.

    Порядок: перевизначення -> uk-рядок alternateNames (кирилиця, не історична/розмовна,
    пріоритет isPreferredName) -> кириличний варіант зі стовпця alternatenames з
    українськими літерами (і ї є ґ ') -> історичний/розмовний uk-рядок -> єдиний кириличний
    варіант без російських літер, якого немає серед ru-назв -> латинська назва.
    """
    override = RENAME_OVERRIDES.get(place["geonameid"])
    if override:
        return override, "override"

    uk_rows = [a for a in alternates if a["lang"] == "uk" and has_cyrillic(a["name"])]
    good = [a for a in uk_rows if not a["historic"] and not a["colloquial"]]
    if good:
        best = min(good, key=lambda a: (not a["preferred"], a["short"], a["order"]))
        return normalize_name(best["name"]), "uk"

    ru_names = {normalize_name(a["name"]) for a in alternates if a["lang"] == "ru"}
    column = [normalize_name(n) for n in place["alternatenames"] if has_cyrillic(n)]
    with_uk_letters = [
        n for n in column if _UK_LETTERS.search(n) and not _RU_ONLY_LETTERS.search(n)
    ]
    if with_uk_letters:
        not_ru = [n for n in with_uk_letters if n not in ru_names]
        return (not_ru or with_uk_letters)[0], "alternatenames"

    if uk_rows:
        best = min(uk_rows, key=lambda a: (a["historic"], a["colloquial"], a["order"]))
        return normalize_name(best["name"]), "uk-historic"

    neutral = {n for n in column if not _RU_ONLY_LETTERS.search(n) and n not in ru_names}
    if len(neutral) == 1:
        return next(iter(neutral)), "alternatenames-neutral"

    return place["name"], "latin"


# ---------------------------------------------------------------- вибірки

def build_places(
    raw_places: list[dict[str, Any]], alternates: dict[int, list[dict[str, Any]]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Список пунктів для іменування (без PPLX/PPLQ/PPLH тощо) і статистика джерел назв."""
    places = []
    sources: dict[str, int] = defaultdict(int)
    for raw in sorted(raw_places, key=lambda p: p["geonameid"]):
        if raw["feature_code"] in EXCLUDED_FEATURE_CODES:
            continue
        name, source = resolve_name(raw, alternates.get(raw["geonameid"], []))
        sources[source] += 1
        places.append(
            {
                "geonameid": raw["geonameid"],
                "name": name,
                "feature_code": raw["feature_code"],
                "population": raw["population"],
                "lat": raw["lat"],
                "lon": raw["lon"],
            }
        )
    return places, dict(sources)


def settlement_kind(place: dict[str, Any]) -> str | None:
    """Вид пункту для довідника; None, якщо пункт до довідника не входить (ФВ-5)."""
    kind = KIND_BY_CODE.get(place["feature_code"])
    if kind:
        return kind
    if place["feature_code"] == "PPL" and place["population"] >= POPULATION_THRESHOLD:
        return DEFAULT_KIND
    return None


def build_settlements(
    places: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Довідник (name, kind, lat, lon) та відкинуті пункти (без кирилиці або дублі)."""
    chosen: dict[tuple[str, str], dict[str, Any]] = {}
    excluded: list[dict[str, Any]] = []
    for place in places:
        kind = settlement_kind(place)
        if kind is None:
            continue
        if not has_cyrillic(place["name"]):
            excluded.append(place)
            continue
        key = (place["name"], kind)
        current = chosen.get(key)
        if current is not None:
            # однакові назва й вид: лишаємо більший пункт, менший відкидаємо
            if place["population"] <= current["population"]:
                excluded.append(place)
                continue
            excluded.append(current)
        chosen[key] = place
    settlements = [
        {"name": p["name"], "kind": kind, "lat": p["lat"], "lon": p["lon"]}
        for (_, kind), p in chosen.items()
    ]
    settlements.sort(key=lambda s: (s["name"].casefold(), s["kind"]))
    return settlements, excluded


# ---------------------------------------------------------------- файли

def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(
    geonames_zip: Path = GEONAMES_ZIP,
    alt_zip: Path = ALT_ZIP,
    raw_dir: Path = RAW_DIR,
    seed_dir: Path = SEED_DIR,
    today: date | None = None,
) -> dict[str, Any]:
    """Читає дампи GeoNames і записує geonames_places.json та settlements.json."""
    raw_places = read_places(geonames_zip)
    alternates = read_alternates(alt_zip, {p["geonameid"] for p in raw_places})
    places, sources = build_places(raw_places, alternates)
    settlements, excluded = build_settlements(places)

    _write_json(raw_dir / "geonames_places.json", places)
    _write_json(seed_dir / "settlements.json", settlements)
    data_date = max((p["modified"] for p in raw_places), default="невідомо")
    _write_json(
        raw_dir / "geonames_meta.json",
        {"data_date": data_date, "processed": (today or date.today()).isoformat()},
    )
    # README seed-каталогу залежить від обох джерел; імпорт локальний, щоб уникнути циклу
    from scripts.import_osm import refresh_seed_readme

    refresh_seed_readme(raw_dir, seed_dir)

    cyrillic = sum(1 for p in places if has_cyrillic(p["name"]))
    return {
        "places": len(places),
        "cyrillic": cyrillic,
        "latin_only": len(places) - cyrillic,
        "sources": sources,
        "settlements": settlements,
        "excluded": excluded,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Імпорт населених пунктів з GeoNames")
    parser.add_argument("--geonames-zip", type=Path, default=GEONAMES_ZIP)
    parser.add_argument("--alt-zip", type=Path, default=ALT_ZIP)
    args = parser.parse_args(argv)
    try:
        stats = run(args.geonames_zip, args.alt_zip)
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as exc:
        print(f"ПОМИЛКА: не вдалося прочитати дані GeoNames: {exc}", file=sys.stderr)
        return 1
    kinds: dict[str, int] = defaultdict(int)
    for item in stats["settlements"]:
        kinds[item["kind"]] += 1
    print(
        f"Пунктів для іменування: {stats['places']} (кирилицею {stats['cyrillic']}, "
        f"лише латиницею {stats['latin_only']}); джерела назв: {stats['sources']}"
    )
    print(f"Довідник: {len(stats['settlements'])}; за видами: {dict(kinds)}")
    for place in stats["excluded"]:
        print(f"Виключено з довідника: {place['name']} ({place['feature_code']}, "
              f"{place['population']}, geonameid {place['geonameid']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
