# Початкові дані (seed)

Файли генеруються командами `python -m scripts.import_osm` (автосервіси, види послуг) і
`python -m scripts.import_geonames` (населені пункти); межі міст — командою
`python -m scripts.import_boundaries`; вручну не редагувати.

## Автосервіси (`services.json`, `service_types.json`)

Дані © учасники OpenStreetMap (OpenStreetMap contributors), ліцензія ODbL 1.0:
https://www.openstreetmap.org/copyright

- Дата експорту (стан бази OSM): 2026-11-23T16:12:00Z
- Джерело: Overpass API, область `area["ISO3166-2"="UA-46"]` (Львівська область)
- Відповідність тегів OSM видам послуг: `app/services/osm_mapping.py`

Запит:

```
[out:json][timeout:120];area["ISO3166-2"="UA-46"]->.a;(nwr["shop"="car_repair"](area.a);nwr["shop"="tyres"](area.a);nwr["amenity"="car_wash"](area.a););out center tags qt;
```

## Населені пункти (`settlements.json`)

Дані GeoNames (https://www.geonames.org/), ліцензія CC BY 4.0:
https://creativecommons.org/licenses/by/4.0/

- Дата даних GeoNames (найпізніша дата зміни записів області): 2026-11-17
- Дата обробки: 2026-11-23
- Вибірка: клас `P`, `admin1 = 15` (Львівська область); у довідник входять PPLA (обласний
  центр), PPLA2 (районні центри), PPLA3 (центри громад) і PPL із населенням не менше 5000.
- Українські назви — з таблиці alternateNames GeoNames; офіційні перейменування після 2016 р.
  задано переліком у `scripts/import_geonames.py`.
- Населений пункт сервісу без `addr:city` визначається так: місто, в межах якого лежить
  сервіс (межі нижче), інакше найближчий пункт із повного переліку пунктів області
  (`data/raw/geonames_places.json`).

## Межі міст (`data/reference/city_boundaries.json`)

Межі міст © учасники OpenStreetMap (OpenStreetMap contributors), ліцензія ODbL 1.0:
https://www.openstreetmap.org/copyright. Отримані через Nominatim
(https://nominatim.openstreetmap.org/) командою `python -m scripts.import_boundaries`;
координати спрощено до 5 знаків після коми.
