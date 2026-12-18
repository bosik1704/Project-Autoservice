"""Єдина таблиця відповідностей «теги OSM → види послуг» (ФВ-4)."""
from typing import Iterable, Mapping

# Довідник видів послуг: (код, назва українською)
SERVICE_TYPES: list[tuple[str, str]] = [
    ("repair", "Ремонт авто (СТО)"),
    ("tyres", "Шиномонтаж"),
    ("car_wash", "Автомийка"),
    ("diagnostics", "Діагностика"),
    ("oil_change", "Заміна мастила"),
    ("body_repair", "Кузовний ремонт"),
    ("electrical", "Автоелектрик"),
    ("air_conditioning", "Автокондиціонери"),
    ("glass", "Автоскло"),
    ("brakes", "Гальмівна система"),
    ("transmission", "Трансмісія/КПП"),
]

# Основні теги: (ключ, значення) → код
PRIMARY_TAG_TO_TYPE: dict[tuple[str, str], str] = {
    ("shop", "car_repair"): "repair",
    ("shop", "tyres"): "tyres",
    ("amenity", "car_wash"): "car_wash",
}

# Суфікс ключа service:vehicle:<x> → код
VEHICLE_SERVICE_TO_TYPE: dict[str, str] = {
    "car_repair": "repair",
    "repair": "repair",
    "truck_repair": "repair",
    "tyres": "tyres",
    "tyres_repair": "tyres",
    "tyre_services": "tyres",
    "wheels": "tyres",
    "car_wash": "car_wash",
    "diagnostics": "diagnostics",
    "inspection": "diagnostics",
    "oil_change": "oil_change",
    "body_repair": "body_repair",
    "painting": "body_repair",
    "electrical": "electrical",
    "batteries": "electrical",
    "air_conditioning": "air_conditioning",
    "glass": "glass",
    "glass_repair": "glass",
    "windshields": "glass",
    "brakes": "brakes",
    "transmission": "transmission",
}

_VEHICLE_PREFIX = "service:vehicle:"

# Назви закладу за основними видами послуг (фіксований порядок)
_KIND_LABELS: dict[str, str] = {
    "repair": "СТО",
    "tyres": "Шиномонтаж",
    "car_wash": "Автомийка",
}
_DEFAULT_FALLBACK_NAME = "Автосервіс"


def fallback_name(type_codes: Iterable[str]) -> str:
    """Назва для сервісу, у якого в OSM немає назви, за його основним видом послуг (ФВ-4)."""
    kinds = _KIND_LABELS.keys() & set(type_codes)
    if len(kinds) == 1:
        return _KIND_LABELS[next(iter(kinds))]
    return _DEFAULT_FALLBACK_NAME


def map_tags_to_types(tags: Mapping[str, str]) -> list[str]:
    """Повертає відсортований список кодів видів послуг за тегами елемента OSM."""
    codes: set[str] = set()
    for (key, value), code in PRIMARY_TAG_TO_TYPE.items():
        if tags.get(key) == value:
            codes.add(code)
    if tags.get("car_wash") == "yes":
        codes.add("car_wash")
    for key, value in tags.items():
        if key.startswith(_VEHICLE_PREFIX) and value == "yes":
            code = VEHICLE_SERVICE_TO_TYPE.get(key[len(_VEHICLE_PREFIX):])
            if code:
                codes.add(code)
    return sorted(codes)
