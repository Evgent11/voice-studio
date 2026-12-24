# VoiceLab

Локальная веб-студия для клонирования, дизайна, адаптации тембра и синтеза персонализированной речи с встроенным AI-ассистентом.

---

## Возможности

- **Клонирование голоса** — загрузка аудио (`wav`, `mp3`, `webm`, `ogg`, `m4a`) или запись с микрофона, автоподготовка (24 кГц, обрезка пауз) и расшифровка через локальный **Faster-Whisper (`small`)**.
- **Дизайн голоса** — создание профиля по текстовому описанию или ползункам (*пол*, *высота*, *теплота*, *темп*) в параметрическом режиме или через `Parler-TTS Mini`.
- **4 движка синтеза речи (TTS)** — `Spectral-VC HD` (по умолчанию), `F5-TTS Flow (RU)`, `Coqui XTTS-v2` и `Fast Local DSP`, с нормализацией чисел/`%` в русские слова и живым прогресс-баром этапов.
- **Дообучение тембра (`SpectralTimbreAdapter`)** — лёгкая PyTorch Residual MLP-модель, которая подстраивает частотную огибающую под голос конкретного профиля (`mean + std` выравнивание по фреймам). Запускается при клонировании и кнопкой **«Дообучить»** в библиотеке.
- **Замена голоса (Voice Changer)** — два режима переозвучки: посегментный `asr_tts` (с таймкодами без наложений) и прямой перенос тембра `timbre_dsp` (с точным сдвигом `F0`).
- **AI-ассистент (`Ollama gemma4:e4b`)** — выполняет свободные запросы на главной странице (включая двухшаговый сценарий *создать голос → сразу озвучить текст*); при недоступности Ollama работает встроенный `rule-fallback`.

---

## Стек

- **Backend:** Python 3.11, FastAPI, Uvicorn, SQLite (`data/voxlab.db`)
- **ML и аудио:** PyTorch, Silero TTS `v4_ru`, Faster-Whisper (`small`), `SpectralTimbreAdapter`, F5-TTS (RU), Parler-TTS Mini, Coqui XTTS-v2, NumPy, SciPy, SoundFile, PyAV
- **AI-ассистент:** Ollama (`gemma4:e4b`)
- **Frontend:** HTML5, CSS3, Vanilla JS (SPA без сборщиков)
- **Запуск:** Docker Compose (2 контейнера)

---

## Запуск

### 1. Через Docker Compose (рекомендуемый)

Поднимаются **2 контейнера**:
- `voice-studio` (`http://127.0.0.1:8090`) — веб-интерфейс, API, базовые модели и изолированный том `studio_data`;
- `voice-studio-ollama` (`http://127.0.0.1:11434`) — локальная модель `gemma4:e4b` (скачивается автоматически при первом старте).

```bash
docker compose up --build -d
```

После запуска откройте `http://127.0.0.1:8090`.

Остановка:
```bash
docker compose down
```

### 2. Одной кнопкой на Windows

Запустите `start.bat` (или `./start.ps1` в PowerShell). Скрипт сам найдёт локальный Python venv или запустит Docker Compose и откроет браузер.

### 3. Локально через Python

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8090
```

### Опциональные тяжёлые модели

Для `F5-TTS (RU)`, `Parler-TTS Mini` и `Coqui XTTS-v2` в локальном окружении запустите:

```powershell
.\install_heavy_models.ps1
```

---

## Структура проекта

```text
voice_studio/
├── app.py                   # FastAPI-сервер и REST API
├── config.py                # Пути и переменные окружения
├── storage.py               # SQLite БД (profiles, history, model_stats)
├── audio_utils.py           # Обработка аудио, нормализация, Whisper STT
├── llm_assistant.py         # Клиент Ollama (gemma4:e4b) и rule-fallback
├── engines/
│   ├── __init__.py          # Реестр и статусы 4 TTS-движков
│   ├── light_engine.py      # Silero v4_ru / Edge-TTS / SAPI и F5-TTS (RU)
│   ├── heavy_engine.py      # Spectral-VC HD и Coqui XTTS-v2
│   ├── timbre_adapter.py    # PyTorch Residual MLP адаптер тембра
│   ├── voice_design_engine.py # Дизайн голоса (Parametric / Parler-TTS)
│   └── voice_changer.py     # Переозвучка (asr_tts / timbre_dsp)
├── static/                  # SPA-интерфейс (index.html, styles.css, app.js)
├── Dockerfile
├── docker-compose.yml       # 2 контейнера: voice-studio + ollama
├── requirements.txt
├── install_heavy_models.ps1 # Установка тяжёлых моделей
├── start.bat / start.ps1    # Запуск одной кнопкой (Windows)
└── .gitignore / .dockerignore
```

> Личные голосовые профили, история записей и локальная БД хранятся в `data/` (папка исключена из Git и Docker-образа).

---

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Адрес сервера Ollama |
| `OLLAMA_MODEL` | `gemma4:e4b` | Модель AI-ассистента |
| `LABS_URL` | `http://127.0.0.1:7860` | Ссылка в боковом меню на внешний сервис |
| `EDGE_TTS_URL` | `http://127.0.0.1:5050/v1/audio/speech` | Опциональный внешний сервер Edge-TTS |
