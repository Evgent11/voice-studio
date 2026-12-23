import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PROFILES_DIR = DATA_DIR / "profiles"
OUTPUTS_DIR = DATA_DIR / "outputs"
UPLOADS_DIR = DATA_DIR / "uploads"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "voxlab.db"

for _d in (DATA_DIR, PROFILES_DIR, OUTPUTS_DIR, UPLOADS_DIR, STATIC_DIR):
    _d.mkdir(parents=True, exist_ok=True)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "gemma4:e4b")
EDGE_TTS_URL = os.getenv("EDGE_TTS_URL", "http://127.0.0.1:5050/v1/audio/speech")
EDGE_TTS_KEY = os.getenv("EDGE_TTS_KEY", "your_api_key_here")
LABS_URL = os.getenv("LABS_URL", "http://127.0.0.1:7860")
EDGE_TTS_VOICES = {
    "male": "ru-RU-DmitryNeural",
    "female": "ru-RU-SvetlanaNeural",
    "neutral": "ru-RU-DmitryNeural",
}

DEFAULT_SAMPLE_RATE = 24000
WHISPER_MODEL_SIZE = "small"

ORB_THEMES = [
    {
        "gradient": "radial-gradient(circle at 30% 30%, #a855f7, #3b82f6 55%, #111111 100%)",
        "accent": "#a855f7",
        "colors": ["#a855f7", "#3b82f6", "#6366f1"],
    },
    {
        "gradient": "radial-gradient(circle at 35% 25%, #06b6d4, #2563eb 60%, #111111 100%)",
        "accent": "#06b6d4",
        "colors": ["#06b6d4", "#2563eb", "#38bdf8"],
    },
    {
        "gradient": "radial-gradient(circle at 30% 35%, #f59e0b, #ef4444 55%, #111111 100%)",
        "accent": "#f59e0b",
        "colors": ["#f59e0b", "#ef4444", "#fb923c"],
    },
    {
        "gradient": "radial-gradient(circle at 40% 30%, #10b981, #0ea5e9 60%, #111111 100%)",
        "accent": "#10b981",
        "colors": ["#10b981", "#0ea5e9", "#34d399"],
    },
    {
        "gradient": "radial-gradient(circle at 30% 30%, #ec4899, #8b5cf6 60%, #111111 100%)",
        "accent": "#ec4899",
        "colors": ["#ec4899", "#8b5cf6", "#f472b6"],
    },
    {
        "gradient": "radial-gradient(circle at 35% 30%, #38bdf8, #818cf8 55%, #111111 100%)",
        "accent": "#38bdf8",
        "colors": ["#38bdf8", "#818cf8", "#2dd4bf"],
    },
]

ORB_GRADIENTS = [t["gradient"] for t in ORB_THEMES]
