# VoxLab — Студия синтезирования персонализированного голоса

Курсовая работа по дисциплине **«Машинное обучение»**  
Тема: **«Синтезирование персонализированного голоса»**

## Возможности
- **Клонирование голоса по аудиозаписи** (загрузка файла / Drag&Drop / запись с микрофона + автотранскрибация `faster-whisper` + двухшаговое предпрослушивание).
- **Дизайн голоса по текстовому описанию** (`Parametric F0 + форманты` / `Parler-TTS Mini`).
- **Синтез речи (TTS)** с выбором профиля, параметров (`Стабильность`, `Схожесть`, `Скорость`, `Язык`) и движка:
  - `Spectral-VC HD` — гибридный перенос `F0` и 24-полосной огибающей STFT поверх `Silero v4_ru` (с поддержкой **дообученного PyTorch-адаптера тембра**).
  - `F5-TTS Flow (RU)` — русскоязычный чекпоинт `Misha24-10/F5-TTS_RUSSIAN` с автотранскрибацией эталона.
  - `Coqui XTTS-v2` — опциональное многоязычное zero-shot клонирование.
  - `Fast Local DSP` — быстрый синтез с минимальной задержкой.
- **Дообучение нейросетевого адаптера тембра (`SpectralTimbreAdapter`)**: компактная Residual MLP-сеть (PyTorch, AdamW, `L1 + MSE`), адаптирующая 24-полосную огибающую под конкретный голосовой профиль прямо из интерфейса (кнопка **«Дообучить»**) и автоматически при клонировании.
- **Замена голоса на записи (Voice Changer)**: `Whisper → TTS` с синхронизацией таймкодов без наложения фраз или прямая замена тембра (`timbre_dsp`).
- **AI-ассистент (Ollama `gemma4:e4b`)**: понимает текстовый запрос и прикреплённое аудио, поддерживает 5 интентов включая двухшаговый `design_and_tts`, и имеет резервный эвристический классификатор.
- **Кнопка перехода к лабораторным работам (4 лабы)** в боковом меню (`LABS_URL`, по умолчанию `http://127.0.0.1:7860`).

## Технологический стек
- **Backend:** Python 3.11, FastAPI, Uvicorn, Pydantic
- **ML & Audio:** PyTorch, Silero TTS v4_ru, Faster-Whisper (`small`, `int8`), SciPy/NumPy, SoundFile, PyAV, Parler-TTS, F5-TTS (RU), Ollama (`gemma4:e4b`)
- **Database:** SQLite (`profiles`, `history`, `model_stats`)
- **Frontend:** HTML5, CSS3, Vanilla JS (SPA, Canvas Mesh-Orbs, MediaRecorder API, кастомный аудиоплеер)
- **Deploy:** Docker & Docker Compose

## Структура проекта
```text
voice_studio/
├── app.py                    # FastAPI-приложение, REST API, статика и медиа
├── config.py                 # Настройки, URL сервисов, LABS_URL, темы
├── storage.py                # SQLite: profiles, history, model_stats
├── audio_utils.py            # Декодирование (PyAV), 24 кГц mono, WSOLA, Whisper STT
├── llm_assistant.py          # AI-ассистент Gemma 4 + эвристический fallback
├── engines/
│   ├── __init__.py           # Реестр 4 TTS-движков и статус
│   ├── light_engine.py       # Silero v4_ru -> Edge-TTS -> SAPI; F5-TTS (RU)
│   ├── heavy_engine.py       # Маршрутизация движков и Spectral-VC HD
│   ├── timbre_adapter.py     # Дообучаемый PyTorch SpectralTimbreAdapter
│   ├── voice_design_engine.py# Parler-TTS Mini и параметрический дизайн
│   └── voice_changer.py      # Переозвучка (asr_tts / timbre_dsp)
├── static/                   # Клиентское SPA-приложение
├── Dockerfile                # Сборка образа студии
├── docker-compose.yml        # Запуск студии, Edge-TTS и Ollama с автоподкачкой моделей
├── requirements.txt          # Python-зависимости
├── start.bat / start.ps1     # Запуск одной кнопкой
├── install_heavy_models.ps1  # Опциональная установка Coqui TTS, F5-TTS, Parler-TTS
├── make_qr.py                # Генератор QR-кода на GitHub-репозиторий
└── qr_github.png             # QR-код со ссылкой на репозиторий
```

## Запуск одной кнопкой

### Вариант 1: Автоматический (`start.bat` или `start.ps1`)
Дважды кликните **`start.bat`** (или запустите `.\start.ps1`). Скрипт автоматически:
1. Если найден локальный Python venv — запускает сервер FastAPI напрямую и открывает браузер.
2. Иначе запускает **`docker compose up --build -d`** (поднимает `voice-studio`, `edge-tts`, `ollama` и автоматически подкачивает модель `gemma4:e4b`).

После запуска откройте: **http://127.0.0.1:8090**

### Вариант 2: Вручную через Docker Compose
```bash
docker compose up --build -d
```
Все необходимые веса моделей (`Silero v4_ru`, `Faster-Whisper`, `Ollama gemma4:e4b`) кэшируются в именованных Docker volumes (`torch_cache`, `hf_cache`, `ollama_data`).

### Вариант 3: Локальная установка Python
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8090
```

## QR-код на репозиторий
Для обновления QR-кода под реальный URL вашего GitHub-репозитория выполните:
```bash
python make_qr.py https://github.com/<username>/<repo>
```
