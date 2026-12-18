"""Належність точки багатокутнику (чистий Python, без зовнішніх бібліотек).

Геометрії — у форматі GeoJSON (Polygon / MultiPolygon), координати [lon, lat].
"""
from __future__ import annotations

from typing import Any, Sequence

Ring = Sequence[Sequence[float]]


def _on_segment(x: float, y: float, a: Sequence[float], b: Sequence[float]) -> bool:
    cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])
    if abs(cross) > 1e-12:
        return False
    return min(a[0], b[0]) - 1e-12 <= x <= max(a[0], b[0]) + 1e-12 and \
        min(a[1], b[1]) - 1e-12 <= y <= max(a[1], b[1]) + 1e-12


def _ring_state(x: float, y: float, ring: Ring) -> int:
    """0 — поза кільцем, 1 — всередині, 2 — на межі."""
    inside = False
    n = len(ring)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        if _on_segment(x, y, a, b):
            return 2
        if (a[1] > y) != (b[1] > y):
            x_cross = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < x_cross:
                inside = not inside
    return 1 if inside else 0


def point_in_polygon(lon: float, lat: float, rings: Sequence[Ring]) -> bool:
    """Polygon: перше кільце — зовнішнє, решта — отвори. Точка на межі зовнішнього
    кільця вважається всередині, на межі отвору — також всередині (це межа області)."""
    if not rings:
        return False
    outer = _ring_state(lon, lat, rings[0])
    if outer == 0:
        return False
    if outer == 2:
        return True
    for hole in rings[1:]:
        if _ring_state(lon, lat, hole) == 1:
            return False
    return True


def point_in_geometry(lon: float, lat: float, geometry: dict[str, Any]) -> bool:
    """Polygon або MultiPolygon у форматі GeoJSON."""
    kind = geometry.get("type")
    coords = geometry.get("coordinates", [])
    if kind == "Polygon":
        return point_in_polygon(lon, lat, coords)
    if kind == "MultiPolygon":
        return any(point_in_polygon(lon, lat, poly) for poly in coords)
    return False
