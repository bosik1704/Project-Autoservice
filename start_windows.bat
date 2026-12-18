@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem --- 1. Пошук Python 3.12+ ---
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info>=(3,12) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info>=(3,12) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Не знайдено Python 3.12 або новішого.
  echo Завантажте його з https://www.python.org/downloads/windows/ ^(позначте «Add python.exe to PATH»^) і запустіть файл ще раз.
  pause
  exit /b 1
)

rem --- 2. Віртуальне середовище ---
if not exist ".venv\Scripts\python.exe" (
  if exist ".venv" rmdir /s /q ".venv"
  echo Створюю віртуальне середовище .venv ...
  %PY% -m venv .venv
  if errorlevel 1 (
    echo Не вдалося створити .venv.
    pause
    exit /b 1
  )
)
set "VPY=.venv\Scripts\python.exe"

rem --- 3. Залежності (лише коли змінився requirements.txt) ---
set "REQ_HASH="
for /f "skip=1 tokens=*" %%h in ('certutil -hashfile requirements.txt SHA256') do (
  if not defined REQ_HASH set "REQ_HASH=%%h"
)
set "OLD_HASH="
if exist ".venv\.req_hash" set /p OLD_HASH=<".venv\.req_hash"
if not "%REQ_HASH%"=="%OLD_HASH%" (
  echo Встановлюю залежності...
  "%VPY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo Не вдалося встановити залежності. Перевірте Інтернет.
    pause
    exit /b 1
  )
  >".venv\.req_hash" echo %REQ_HASH%
)

rem --- 4. База даних ---
if not exist "data\app.db" (
  echo Створюю базу даних...
  "%VPY%" -m scripts.init_db
  if errorlevel 1 (
    echo Не вдалося створити базу даних.
    pause
    exit /b 1
  )
)

rem --- 5. Порт ---
set "PORT=8000"
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo Порт 8000 зайнятий, використовую 8001.
  set "PORT=8001"
)

rem --- 6. Запуск ---
echo.
echo Сайт: http://127.0.0.1:%PORT%
echo Щоб зупинити сервер, закрийте це вікно або натисніть Ctrl+C.
echo.
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:%PORT%"
"%VPY%" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
pause
