"""Геометричні допоміжні функції."""
from math import asin, cos, degrees, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Відстань між двома точками на сфері (формула гаверсинуса), км."""
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = phi2 - phi1
    dlmb = radians(lon2 - lon1)
    a = sin(dphi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(min(1.0, sqrt(a)))


# Приблизний обмежувальний прямокутник Львівської області (min_lat, max_lat, min_lon, max_lon).
# Використовується лише для попередження «точка поза областю» (ФВ-18), не для відсікання результатів.
# Східна межа 25.40 (а не 25.25): сервіси з seed сягають lon 25.31.
LVIV_OBLAST_BBOX: tuple[float, float, float, float] = (48.70, 50.65, 22.55, 25.40)


def bounding_box(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """Обмежувальний прямокутник навколо точки: (min_lat, max_lat, min_lon, max_lon).

    Різниця довгот коригується за cos(широти); широта обмежується [-90, 90].
    Біля полюсів (де cos ≈ 0) довгота береться на весь діапазон [-180, 180].
    """
    radius_km = radius_km * (1 + 1e-6)  # запас проти похибок округлення на межі
    dlat = degrees(radius_km / EARTH_RADIUS_KM)
    min_lat = max(-90.0, lat - dlat)
    max_lat = min(90.0, lat + dlat)
    # Найгірший випадок за довготою — найвища за модулем широта в прямокутнику.
    worst_lat = max(abs(min_lat), abs(max_lat))
    cos_lat = cos(radians(worst_lat))
    if worst_lat >= 90.0 or cos_lat < 1e-9:
        return min_lat, max_lat, -180.0, 180.0
    dlon = degrees(radius_km / (EARTH_RADIUS_KM * cos_lat))
    if dlon >= 180.0:
        return min_lat, max_lat, -180.0, 180.0
    return min_lat, max_lat, lon - dlon, lon + dlon


def in_lviv_oblast(lat: float, lon: float) -> bool:
    """Чи потрапляє точка в наближений прямокутник Львівської області."""
    min_lat, max_lat, min_lon, max_lon = LVIV_OBLAST_BBOX
    return min_lat <= lat <= max_lat and min_lon <= lon <= max_lon
