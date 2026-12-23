@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   VoxLab — Студия персонализированного голоса
echo ============================================

if exist "..\labs\venv\Scripts\python.exe" (
    echo [1/2] Найден локальный Python venv, запуск сервера...
    start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8090"
    ..\labs\venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8090
    goto :eof
)

if exist ".venv\Scripts\python.exe" (
    echo [1/2] Найден локальный .venv, запуск сервера...
    start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8090"
    .venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8090
    goto :eof
)

where docker >nul 2>nul
if %errorlevel%==0 (
    echo [1/2] Локальный venv не найден. Запуск через Docker Compose...
    docker compose up --build -d
    echo [2/2] Открытие браузера http://127.0.0.1:8090 ...
    timeout /t 4 /nobreak >nul
    start http://127.0.0.1:8090
    echo Готово! Остановка: docker compose down
    pause
    goto :eof
)

echo [ОШИБКА] Не найдены ни Python venv, ни Docker Desktop.
echo Установите Docker Desktop или создайте окружение из requirements.txt.
pause
