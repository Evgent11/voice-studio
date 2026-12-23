Set-Location $PSScriptRoot
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  VoxLab — Студия персонализированного голоса" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

$url = "http://127.0.0.1:8090"

if (Test-Path "..\labs\venv\Scripts\python.exe") {
    Write-Host "Найден локальный venv (..\labs\venv). Запуск..." -ForegroundColor Green
    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process $using:url } | Out-Null
    & "..\labs\venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8090
    exit $LASTEXITCODE
}

if (Test-Path ".venv\Scripts\python.exe") {
    Write-Host "Найден локальный venv (.venv). Запуск..." -ForegroundColor Green
    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process $using:url } | Out-Null
    & ".venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8090
    exit $LASTEXITCODE
}

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host "Запуск через Docker Compose (модели докачаются автоматически)..." -ForegroundColor Yellow
    docker compose up --build -d
    Start-Sleep -Seconds 4
    Start-Process $url
    Write-Host "Сервис запущен: $url (остановка: docker compose down)" -ForegroundColor Green
    exit 0
}

Write-Host "Ошибка: не найдены ни локальный Python venv, ни Docker." -ForegroundColor Red
exit 1
