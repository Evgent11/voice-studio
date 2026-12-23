from typing import Any, Dict

from engines.heavy_engine import (
    get_heavy_backend_info,
    is_heavy_available,
    is_xtts_available,
)
from engines.light_engine import is_f5_available

ENGINE_REGISTRY: Dict[str, Dict[str, Any]] = {
    "heavy": {
        "id": "heavy",
        "name": "Spectral-VC HD",
        "short_name": "Spectral-VC",
        "badge": "F0 + Тембр",
        "description": "Локальный перенос F0 и 24-полосной огибающей тембра (с дообучаемым адаптером).",
    },
    "xtts_v2": {
        "id": "xtts_v2",
        "name": "Coqui XTTS-v2",
        "short_name": "XTTS-v2",
        "badge": "Neural Clone",
        "description": "Многоязычное zero-shot клонирование голоса.",
    },
    "f5_tts": {
        "id": "f5_tts",
        "name": "F5-TTS Flow (RU)",
        "short_name": "F5-TTS",
        "badge": "Flow-Matching",
        "description": "Русскоязычный диффузионный синтез речи по короткому референсу.",
    },
    "light": {
        "id": "light",
        "name": "Fast Local DSP",
        "short_name": "Fast DSP",
        "badge": "Fast • CPU",
        "description": "Быстрый синтез с минимальной задержкой.",
    },
}


def get_engines_status() -> Dict[str, Dict[str, Any]]:
    f5_ready = is_f5_available()
    xtts_ready = is_xtts_available()
    heavy_info = get_heavy_backend_info()
    return {
        "heavy": {
            **ENGINE_REGISTRY["heavy"],
            "available": is_heavy_available(),
            "backend": heavy_info["backend"],
            "status_text": heavy_info["detail"],
        },
        "xtts_v2": {
            **ENGINE_REGISTRY["xtts_v2"],
            "available": xtts_ready,
            "backend": "xtts-v2" if xtts_ready else "missing",
            "status_text": "Готов" if xtts_ready else "Не установлен",
        },
        "f5_tts": {
            **ENGINE_REGISTRY["f5_tts"],
            "available": f5_ready,
            "backend": "f5-tts" if f5_ready else "missing",
            "status_text": "Готов (RU)" if f5_ready else "Не установлен",
        },
        "light": {
            **ENGINE_REGISTRY["light"],
            "available": True,
            "backend": "sapi-dsp",
            "status_text": "Готов",
        },
    }
