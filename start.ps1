Set-Location $PSScriptRoot
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  VoxLab — Студия персонализированного голоса" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

$url = "http://127.0.0.1:8090"
$labsPort = 7860
$labsPy = Join-Path $PSScriptRoot "..\labs\venv\Scripts\python.exe"
$labsDir = Join-Path $PSScriptRoot "..\labs\NewUI"
$labsApp = Join-Path $labsDir "app.py"

function Test-PortOpen([int]$port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(300, $false)
        if ($ok -and $client.Connected) {
            $client.Close()
            return $true
        }
        $client.Close()
        return $false
    } catch {
        return $false
    }
}

if (Test-Path $labsPy) {
    # Start the 4-labs Gradio app together with Voice Studio if present and not already running
    if (Test-Path $labsApp) {
        if (-not (Test-PortOpen $labsPort)) {
            $labsDirAbs = (Resolve-Path $labsDir).Path
            $labsRunner = (Get-Command python -ErrorAction SilentlyContinue).Source
            if (-not $labsRunner) { $labsRunner = (Resolve-Path $labsPy).Path }
            Write-Host "Запуск сервера лабораторных (4 лабы) на http://127.0.0.1:$labsPort ..." -ForegroundColor Magenta
            Start-Process -FilePath $labsRunner -ArgumentList "app.py" -WorkingDirectory $labsDirAbs -WindowStyle Minimized | Out-Null
        } else {
            Write-Host "Сервер лабораторных уже работает на http://127.0.0.1:$labsPort" -ForegroundColor DarkGray
        }
    }

    Write-Host "Запуск VoxLab на $url ..." -ForegroundColor Green
    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process $using:url } | Out-Null
    & $labsPy -m uvicorn app:app --host 127.0.0.1 --port 8090
    exit $LASTEXITCODE
}

if (Test-Path ".venv\Scripts\python.exe") {
    Write-Host "Найден локальный venv (.venv). Запуск VoxLab на $url ..." -ForegroundColor Green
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
