"""Тести відповідності тегів OSM -> види послуг."""
from app.services.osm_mapping import SERVICE_TYPES, VEHICLE_SERVICE_TO_TYPE, map_tags_to_types


def test_primary_tags() -> None:
    assert map_tags_to_types({"shop": "car_repair"}) == ["repair"]
    assert map_tags_to_types({"shop": "tyres"}) == ["tyres"]
    assert map_tags_to_types({"amenity": "car_wash"}) == ["car_wash"]


def test_vehicle_service_tags_add_types() -> None:
    tags = {
        "shop": "car_repair",
        "service:vehicle:diagnostics": "yes",
        "service:vehicle:tyres": "yes",
    }
    assert map_tags_to_types(tags) == ["diagnostics", "repair", "tyres"]


def test_car_wash_yes_tags() -> None:
    assert map_tags_to_types({"shop": "car_repair", "car_wash": "yes"}) == ["car_wash", "repair"]
    assert map_tags_to_types({"service:vehicle:car_wash": "yes"}) == ["car_wash"]


def test_no_value_and_unknown_ignored() -> None:
    tags = {"service:vehicle:brakes": "no", "service:vehicle:xyz": "yes", "name": "x"}
    assert map_tags_to_types(tags) == []


def test_mapping_targets_exist_in_vocabulary() -> None:
    codes = {code for code, _ in SERVICE_TYPES}
    assert set(VEHICLE_SERVICE_TO_TYPE.values()) <= codes
    assert len(codes) == len(SERVICE_TYPES)
