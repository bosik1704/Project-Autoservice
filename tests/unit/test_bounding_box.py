"""Модульні тести bounding_box та in_lviv_oblast."""
import json
from math import asin, atan2, cos, degrees, radians, sin
from pathlib import Path

import pytest

from app.services.geo import EARTH_RADIUS_KM, bounding_box, haversine_km, in_lviv_oblast

LVIV = (49.8397, 24.0297)


@pytest.mark.parametrize("radius", [1, 10, 50, 100])
def test_bbox_contains_points_at_radius_in_all_directions(radius: float) -> None:
    lat, lon = LVIV
    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, radius)
    delta = radius / EARTH_RADIUS_KM  # кутова відстань
    phi1, lmb1 = radians(lat), radians(lon)
    for bearing in range(0, 360, 5):
        theta = radians(bearing)
        # точне призначення на сфері (велике коло), рівно на відстані radius
        phi2 = asin(sin(phi1) * cos(delta) + cos(phi1) * sin(delta) * cos(theta))
        lmb2 = lmb1 + atan2(sin(theta) * sin(delta) * cos(phi1), cos(delta) - sin(phi1) * sin(phi2))
        plat, plon = degrees(phi2), degrees(lmb2)
        assert haversine_km(lat, lon, plat, plon) == pytest.approx(radius)
        assert min_lat <= plat <= max_lat
        assert min_lon <= plon <= max_lon


def test_bbox_is_symmetric_and_tight() -> None:
    lat, lon = LVIV
    min_lat, max_lat, min_lon, max_lon = bounding_box(lat, lon, 10)
    assert lat - min_lat == pytest.approx(max_lat - lat)
    assert lon - min_lon == pytest.approx(max_lon - lon)
    # 10 км ≈ 0.0899° за широтою, ≈ 0.1397° за довготою на 49.84° пн. ш.
    assert max_lat - lat == pytest.approx(0.0899, abs=1e-3)
    assert max_lon - lon == pytest.approx(0.1397, abs=2e-3)


def test_bbox_clamps_latitude() -> None:
    min_lat, max_lat, _, _ = bounding_box(89.99, 0, 50)
    assert max_lat == 90.0
    assert min_lat < 89.99
    min_lat, _, _, _ = bounding_box(-89.99, 0, 50)
    assert min_lat == -90.0


def test_bbox_near_pole_covers_all_longitudes() -> None:
    _, _, min_lon, max_lon = bounding_box(89.99, 10, 50)
    assert (min_lon, max_lon) == (-180.0, 180.0)


def test_bbox_at_pole_exactly() -> None:
    assert bounding_box(90, 0, 10)[2:] == (-180.0, 180.0)


def test_bbox_huge_radius_covers_all_longitudes() -> None:
    assert bounding_box(80, 0, 5000)[2:] == (-180.0, 180.0)


@pytest.mark.parametrize(
    ("lat", "lon", "expected"),
    [
        (49.8397, 24.0297, True),  # Львів
        (49.35, 23.5, True),  # Дрогобич
        (50.4501, 30.5234, False),  # Київ
        (48.4647, 35.0462, False),  # Дніпро
        (49.8397, 21.0, False),  # на заході, поза межами
        (51.5, 24.0, False),  # на півночі
    ],
)
def test_in_lviv_oblast(lat: float, lon: float, expected: bool) -> None:
    assert in_lviv_oblast(lat, lon) is expected


def test_all_seed_services_inside_oblast_bbox() -> None:
    seed = Path(__file__).resolve().parents[2] / "data" / "seed" / "services.json"
    if not seed.exists():
        pytest.skip("немає seed-файлу")
    services = json.loads(seed.read_text(encoding="utf-8"))
    outside = [s["osm_id"] for s in services if not in_lviv_oblast(s["lat"], s["lon"])]
    assert outside == []
