"""Обмеження частоти додавання сервісів: ковзне вікно в пам'яті, окремо для кожного ключа (IP)."""
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable


class SlidingWindowLimiter:
    """Не більше `limit` подій на ключ за `window` секунд. Потокобезпечний, дані лише в пам'яті."""

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit = limit
        self.window = window
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        events = self._events[key]
        while events and events[0] <= now - self.window:
            events.popleft()
        if not events:
            self._events.pop(key, None)
            return deque()
        return events

    def retry_after(self, key: str) -> int:
        """0, якщо подію дозволено; інакше кількість секунд до звільнення місця (>= 1)."""
        with self._lock:
            now = self._clock()
            events = self._prune(key, now)
            if len(events) < self.limit:
                return 0
            return max(1, int(events[0] + self.window - now) + 1)

    def record(self, key: str) -> None:
        """Фіксує успішну подію."""
        with self._lock:
            self._events[key].append(self._clock())

    def reset(self) -> None:
        """Очищає всі лічильники (для тестів)."""
        with self._lock:
            self._events.clear()


CREATE_LIMIT = 5
CREATE_WINDOW_SECONDS = 3600

create_limiter = SlidingWindowLimiter(CREATE_LIMIT, CREATE_WINDOW_SECONDS)


def get_create_limiter() -> SlidingWindowLimiter:
    """FastAPI-залежність; у тестах підміняється через dependency_overrides."""
    return create_limiter
