"""НФВ-1: час відповіді /api/services/nearest при 2000 сервісів < 300 мс."""
import random
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Service, ServiceType

# Приблизні межі області
LAT_RANGE = (48.8, 50.6)
LON_RANGE = (22.8, 25.3)


@pytest.mark.perf
def test_nearest_under_300ms_with_2000_services(db_session: Session, client: TestClient) -> None:
    rng = random.Random(42)
    types = [ServiceType(code=c, name_uk=c) for c in ("tyres", "repair", "diagnostics", "car_wash")]
    db_session.add_all(types)
    db_session.add_all(
        Service(
            osm_id=f"node/{i}",
            name=f"Сервіс {i}",
            address=f"вул. Тестова, {i}",
            settlement="Тест",
            lat=rng.uniform(*LAT_RANGE),
            lon=rng.uniform(*LON_RANGE),
            opening_hours=rng.choice(["24/7", "Mo-Fr 09:00-18:00; Sa 10:00-14:00", None, "Mo-Su 08:00-22:00"]),
            types=rng.sample(types, k=rng.randint(1, 3)),
        )
        for i in range(2000)
    )
    db_session.commit()

    query = {"lat": 49.8397, "lon": 24.0297, "radius_km": 100, "limit": 100}
    warmup = client.get("/api/services/nearest", params=query)  # прогрів
    assert warmup.status_code == 200
    assert warmup.json()["count"] == 100

    runs = 5
    started = time.perf_counter()
    for _ in range(runs):
        assert client.get("/api/services/nearest", params=query).status_code == 200
    average_ms = (time.perf_counter() - started) / runs * 1000
    print(f"\nnearest: середній час {average_ms:.1f} мс (2000 сервісів, radius=100, limit=100)")
    assert average_ms < 300
