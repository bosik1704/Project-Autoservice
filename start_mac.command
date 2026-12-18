#!/bin/bash
# Запуск застосунку «Пошук найближчого автосервісу» на macOS (подвійний клік у Finder).

cd "$(dirname "$0")" || exit 1

pause_exit() {
  echo
  read -r -p "Натисніть Enter, щоб закрити вікно... " _
  exit "${1:-1}"
}

# --- 1. Пошук Python >= 3.12 ---
PY=""
candidates=(python3.13 python3.12 python3)
for f in /Library/Frameworks/Python.framework/Versions/*/bin/python3; do
  [ -x "$f" ] && candidates+=("$f")
done
for cand in "${candidates[@]}"; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
      PY="$(command -v "$cand")"
      break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "Не знайдено Python 3.12 або новішого."
  echo
  echo "Завантажте Python 3.13 («macOS 64-bit universal2 installer») зі сторінки"
  echo "  https://www.python.org/downloads/macos/"
  echo "встановіть його (потім запустіть «Install Certificates.command» із папки"
  echo "/Applications/Python 3.13) і запустіть цей файл ще раз."
  pause_exit 1
fi
echo "Використовую Python: $PY ($("$PY" --version 2>&1))"

# --- 2. Віртуальне середовище ---
# Якщо .venv створено в Windows (немає .venv/bin/python) — перестворюємо.
if [ -d .venv ] && [ ! -x .venv/bin/python ]; then
  echo "Знайдено .venv, створене в іншій ОС. Видаляю й створюю наново..."
  rm -rf .venv
fi
if [ ! -x .venv/bin/python ]; then
  echo "Створюю віртуальне середовище .venv ..."
  "$PY" -m venv .venv || { echo "Не вдалося створити .venv."; pause_exit 1; }
fi
VPY="$PWD/.venv/bin/python"

# --- 3. Залежності (лише коли змінився requirements.txt) ---
REQ_HASH="$(shasum -a 256 requirements.txt | awk '{print $1}')"
OLD_HASH="$(cat .venv/.req_hash 2>/dev/null)"
if [ "$REQ_HASH" != "$OLD_HASH" ]; then
  echo "Встановлюю залежності (потрібен Інтернет, може тривати хвилину)..."
  if "$VPY" -m pip install --quiet --disable-pip-version-check -r requirements.txt; then
    echo "$REQ_HASH" > .venv/.req_hash
  else
    echo "Не вдалося встановити залежності. Перевірте Інтернет;"
    echo "якщо помилка SSL — запустіть «Install Certificates.command» із папки /Applications/Python 3.13."
    pause_exit 1
  fi
fi

# --- 4. База даних ---
if [ ! -f data/app.db ]; then
  echo "Створюю базу даних..."
  "$VPY" -m scripts.init_db || { echo "Не вдалося створити базу даних."; pause_exit 1; }
fi

# --- 5. Порт ---
PORT=8000
if lsof -i :8000 >/dev/null 2>&1; then
  echo "Порт 8000 зайнятий, використовую 8001."
  PORT=8001
fi
URL="http://127.0.0.1:$PORT"

# --- 6. Запуск сервера ---
UV_PID=""
cleanup() {
  if [ -n "$UV_PID" ] && kill -0 "$UV_PID" 2>/dev/null; then
    kill "$UV_PID" 2>/dev/null
  fi
}
trap cleanup EXIT
trap 'exit 0' INT TERM HUP

"$VPY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" &
UV_PID=$!

echo "Чекаю на запуск сервера..."
ready=0
for _ in $(seq 1 30); do
  if ! kill -0 "$UV_PID" 2>/dev/null; then
    echo "Сервер завершився з помилкою (див. повідомлення вище)."
    UV_PID=""
    pause_exit 1
  fi
  if curl -s "$URL/api/health" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
if [ "$ready" -ne 1 ]; then
  echo "Сервер не відповів протягом 30 с."
  pause_exit 1
fi

open "$URL"
echo
echo "Сайт працює: $URL"
echo "Щоб зупинити сервер, закрийте це вікно або натисніть Ctrl+C."
echo

wait "$UV_PID"
