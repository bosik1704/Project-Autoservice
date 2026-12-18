"""Конфігурація застосунку."""
import os
from pathlib import Path

# Корінь проєкту (каталог, що містить пакет app)
BASE_DIR: Path = Path(__file__).resolve().parent.parent

# Часовий пояс для визначення статусу «відчинено зараз»
TIMEZONE: str = "Europe/Kyiv"


def get_database_url() -> str:
    """Повертає URL БД: з APP_DATABASE_URL або SQLite у data/app.db (абсолютний шлях)."""
    url = os.environ.get("APP_DATABASE_URL")
    if url:
        return url
    return f"sqlite:///{(BASE_DIR / 'data' / 'app.db').as_posix()}"


DATABASE_URL: str = get_database_url()

# Застосунок працює за зворотним проксі (тунель Cloudflare): IP клієнта береться з першого
# значення заголовка X-Forwarded-For, але ЛИШЕ коли безпосередній з'єднувач — loopback
# (127.0.0.1 / ::1), бо cloudflared підключається з localhost. З'єднання з інших адрес (LAN)
# заголовок не впливає. Без проксі вимкніть: APP_TRUST_PROXY=0 (ФВ-28).
TRUST_PROXY: bool = os.environ.get("APP_TRUST_PROXY", "1").lower() not in ("0", "false", "no", "")

# Межі міст (GeoJSON) для визначення населеного пункту нових сервісів
CITY_BOUNDARIES_PATH: Path = BASE_DIR / "data" / "reference" / "city_boundaries.json"
