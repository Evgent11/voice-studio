Set-Location $PSScriptRoot

$py = $null
foreach ($candidate in @("..\labs\venv\Scripts\python.exe", ".venv\Scripts\python.exe")) {
    if (Test-Path $candidate) {
        $py = $candidate
        break
    }
}
if (-not $py) {
    $py = "python"
}

Write-Host "Используемый Python: $py" -ForegroundColor Cyan

# Install packages separately so a failure in one (e.g. coqui-tts) does not abort f5-tts
foreach ($pkg in @("f5-tts", "parler-tts", "coqui-tts")) {
    Write-Host "`nУстановка $pkg ..." -ForegroundColor Yellow
    & $py -m pip install --default-timeout=180 --retries=5 $pkg
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Предупреждение: не удалось установить $pkg (код $LASTEXITCODE). Продолжаем..." -ForegroundColor Red
    } else {
        Write-Host "Установлен: $pkg" -ForegroundColor Green
    }
}

# Pre-download Russian F5-TTS checkpoint so first synthesis does not hang downloading ~1.35 GB
Write-Host "`nПредзагрузка русскоязычных весов Misha24-10/F5-TTS_RUSSIAN ..." -ForegroundColor Cyan
& $py -c "
from huggingface_hub import hf_hub_download
for fn in ('F5TTS_v1_Base_v2/model_last_inference.safetensors', 'F5TTS_v1_Base/vocab.txt'):
    p = hf_hub_download(repo_id='Misha24-10/F5-TTS_RUSSIAN', filename=fn)
    print('OK:', p)
"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Не удалось предзагрузить веса F5-TTS (RU). Они скачаются при первом запуске синтеза." -ForegroundColor Red
}
