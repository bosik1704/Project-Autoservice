"""Український алфавітний ключ сортування."""
ALPHABET = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"
_ORDER = {ch: i for i, ch in enumerate(ALPHABET)}
_IGNORED = "'’ʼ`"


def uk_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Ключ для сортування за українським алфавітом (регістр і апостроф ігноруються).

    Літери українського алфавіту йдуть у його порядку (А Б В Г Ґ Д Е Є Ж З И І Ї Й …),
    решта символів (цифри, латиниця, розділові) — перед ними, за кодом символу.
    """
    key: list[tuple[int, int | str]] = []
    for ch in text.casefold():
        if ch in _IGNORED:
            continue
        if ch in _ORDER:
            key.append((1, _ORDER[ch]))
        else:
            key.append((0, ch))
    return tuple(key)
