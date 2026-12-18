"""Тести належності точки багатокутнику."""
from app.services.polygons import point_in_geometry, point_in_polygon

OUTER = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
HOLE = [[4, 4], [6, 4], [6, 6], [4, 6], [4, 4]]


def test_inside_and_outside() -> None:
    assert point_in_polygon(1, 1, [OUTER])
    assert not point_in_polygon(11, 5, [OUTER])
    assert not point_in_polygon(5, -1, [OUTER])


def test_hole() -> None:
    assert not point_in_polygon(5, 5, [OUTER, HOLE])
    assert point_in_polygon(2, 2, [OUTER, HOLE])


def test_boundary_points() -> None:
    assert point_in_polygon(0, 5, [OUTER])  # на межі зовнішнього кільця
    assert point_in_polygon(4, 5, [OUTER, HOLE])  # на межі отвору - межа області


def test_empty_and_unknown_geometry() -> None:
    assert not point_in_polygon(1, 1, [])
    assert not point_in_geometry(1, 1, {"type": "Point", "coordinates": [1, 1]})


def test_multipolygon() -> None:
    geometry = {"type": "MultiPolygon", "coordinates": [
        [OUTER, HOLE],
        [[[20, 20], [30, 20], [30, 30], [20, 30], [20, 20]]],
    ]}
    assert point_in_geometry(1, 1, geometry)
    assert point_in_geometry(25, 25, geometry)
    assert not point_in_geometry(5, 5, geometry)
    assert not point_in_geometry(15, 15, geometry)


def test_polygon_geometry() -> None:
    assert point_in_geometry(1, 1, {"type": "Polygon", "coordinates": [OUTER]})
