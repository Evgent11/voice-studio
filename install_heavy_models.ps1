Set-Location $PSScriptRoot
$py = "..\labs\venv\Scripts\python.exe"
Write-Host "Установка тяжёлых нейросетевых моделей (XTTS-v2 / F5-TTS / Parler-TTS)..." -ForegroundColor Cyan
& $py -m pip install --default-timeout=120 coqui-tts f5-tts parler-tts
