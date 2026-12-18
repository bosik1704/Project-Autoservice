"""Модульні тести гаверсинуса."""
import pytest

from app.services.geo import haversine_km

LVIV = (49.8397, 24.0297)
KYIV = (50.4501, 30.5234)
DROHOBYCH = (49.3500, 23.5000)


def test_same_point_is_zero() -> None:
    assert haversine_km(*LVIV, *LVIV) == 0


def test_lviv_kyiv() -> None:
    assert haversine_km(*LVIV, *KYIV) == pytest.approx(467.5, abs=1.5)


def test_lviv_drohobych() -> None:
    assert haversine_km(*LVIV, *DROHOBYCH) == pytest.approx(67, abs=2)


def test_symmetry() -> None:
    assert haversine_km(*LVIV, *KYIV) == pytest.approx(haversine_km(*KYIV, *LVIV))


def test_one_degree_of_latitude() -> None:
    assert haversine_km(0, 0, 1, 0) == pytest.approx(111.19, abs=0.1)
