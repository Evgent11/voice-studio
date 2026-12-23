import json
import re
import time
from typing import Any, Dict, List, Optional

import requests

from config import OLLAMA_MODEL, OLLAMA_URL


def is_ollama_available() -> bool:
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=1.2)
        return r.status_code == 200
    except Exception:
        return False


def _extract_quoted_or_tail(msg: str) -> str:
    m = re.search(r"[\"«“](.+?)[\"»”]", msg)
    if m:
        return m.group(1).strip()
    m2 = re.search(
        r"(?:озвучь|скажи|прочитай|текст|фразу)\s*[:\-]?\s*(.+)$",
        msg,
        flags=re.IGNORECASE,
    )
    if m2:
        return m2.group(1).strip()
    return msg.strip()


def _match_profile(msg: str, profiles: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    low = msg.lower()
    for p in profiles:
        if p["name"].lower() in low:
            return p
    if any(w in low for w in ("мужск", "мужч", "парен", "мужик", "бас", "баритон")):
        for p in profiles:
            if str((p.get("params") or {}).get("gender", "")).lower() == "male":
                return p
    if any(w in low for w in ("женск", "женщ", "девуш", "мягк")):
        for p in profiles:
            if str((p.get("params") or {}).get("gender", "")).lower() == "female":
                return p
    return profiles[0] if profiles else None


def _heuristic_analyze(
    message: str,
    attached_audio_id: Optional[str],
    attached_audio_name: Optional[str],
    profiles: List[Dict[str, Any]],
) -> Dict[str, Any]:
    low = message.lower()
    matched = _match_profile(message, profiles)
    engine = "light" if any(w in low for w in ("лёгк", "легк", "быстр", "f5")) else "heavy"

    # 1. If audio is attached -> either voice_change or voice_clone
    if attached_audio_id:
        is_replace = any(
            w in low
            for w in ("замен", "переозвуч", "измен", "конверт", "налож", "своим голос")
        )
        if is_replace:
            mode = "timbre_dsp" if any(w in low for w in ("тембр", "интонац", "dsp")) else "asr_tts"
            return {
                "intent": "voice_change",
                "reply": (
                    f"Понял! Подготовил форму «Замена голоса» для файла «{attached_audio_name or 'аудио'}»"
                    + (f" с профилем «{matched['name']}»." if matched else ".")
                    + " Проверьте параметры и нажмите «Переозвучить»."
                ),
                "form_data": {
                    "source_audio_id": attached_audio_id,
                    "source_audio_name": attached_audio_name or "audio.wav",
                    "profile_id": matched["id"] if matched else "",
                    "engine": engine,
                    "mode": mode,
                    "speed": 1.0,
                },
            }
        # Otherwise clone profile from the attached audio
        name = "Мой голос"
        m_name = re.search(r"(?:назови|имя|профиль)\s+[\"«]?([а-яa-z0-9 _-]{2,30})", message, re.IGNORECASE)
        if m_name:
            name = m_name.group(1).strip(" \"».,")
        return {
            "intent": "voice_clone",
            "reply": (
                f"Отлично! Загрузил файл «{attached_audio_name or 'аудио'}» в форму «Клонирование голоса». "
                "Можно сразу распознать текст и сохранить профиль."
            ),
            "form_data": {
                "audio_id": attached_audio_id,
                "audio_name": attached_audio_name or "sample.wav",
                "name": name,
                "description": message.strip(),
            },
        }

    # 2. Text-based Voice Design
    is_design = any(
        w in low
        for w in ("создай голос", "придумай голос", "дизайн голос", "сгенерируй голос", "профиль голос", "новый голос")
    )
    if is_design:
        gender = "female" if any(w in low for w in ("женск", "девуш", "женщ", "мягк", "высок")) else (
            "male" if any(w in low for w in ("мужск", "мужч", "баритон", "низк", "груб", "бас")) else "neutral"
        )
        pitch = -3.0 if any(w in low for w in ("низк", "бас", "глубок", "баритон")) else (
            2.5 if any(w in low for w in ("высок", "звонк", "тонк")) else 0.0
        )
        warmth = 0.45 if any(w in low for w in ("тёпл", "тепл", "мягк", "спокойн", "бархат")) else (
            -0.3 if any(w in low for w in ("резк", "четк", "робот", "ярк")) else 0.15
        )
        speed = 0.92 if any(w in low for w in ("медлен", "спокойн", "размерен")) else (
            1.12 if any(w in low for w in ("быстр", "энергич", "бодр")) else 1.0
        )
        return {
            "intent": "voice_design",
            "reply": "Я разобрал ваше описание и заполнил параметры в разделе «Дизайн голоса». Нажмите «Предпрослушать» или «Сохранить профиль».",
            "form_data": {
                "name": "Дизайнерский голос",
                "prompt": message.strip(),
                "gender": gender,
                "pitch_semitones": pitch,
                "warmth": warmth,
                "speed": speed,
            },
        }

    # 3. Voice Change intent mentioned without file yet
    if any(w in low for w in ("переозвуч", "заменить голос", "замена голоса")):
        return {
            "intent": "voice_change",
            "reply": "Открыл форму «Замена голоса». Прикрепите или запишите исходную аудиозапись и выберите целевой профиль.",
            "form_data": {
                "profile_id": matched["id"] if matched else "",
                "engine": engine,
                "mode": "asr_tts",
                "speed": 1.0,
            },
        }

    # 4. Multi-step: Create voice from description + speak text
    has_timbre_desc = any(
        w in low
        for w in ("низк", "бас", "баритон", "хрипл", "высок", "груб", "бархат", "дикторск", "мультяш", "робот")
    )
    wants_joke = any(w in low for w in ("анекдот", "шутк", "рассмеш", "смешн"))
    fallback_joke = (
        "Заходит как-то нейросеть в кофейню и просит двойной эспрессо. "
        "Бариста спрашивает: «Вам с собой?» А она отвечает: «Нет, мне в оперативную память!»"
    )
    text_to_speak = fallback_joke if wants_joke else _extract_quoted_or_tail(message)
    speed = 0.9 if "медлен" in low else (1.15 if "быстр" in low else 1.0)

    if has_timbre_desc:
        gender = "female" if any(w in low for w in ("женск", "девуш", "женщ")) else (
            "male" if any(w in low for w in ("мужск", "мужч", "парен", "баритон", "бас")) else "neutral"
        )
        pitch = -3.0 if any(w in low for w in ("низк", "бас", "глубок", "баритон")) else (
            2.5 if any(w in low for w in ("высок", "звонк", "тонк")) else 0.0
        )
        warmth = 0.4 if any(w in low for w in ("тёпл", "тепл", "мягк", "бархат")) else -0.1
        return {
            "intent": "design_and_tts",
            "reply": "Подготовил двухшаговый план: сначала создам новый профиль голоса по вашему описанию, затем сразу озвучу им текст.",
            "form_data": {
                "voice_name": "Мужской низкий" if gender == "male" and pitch < 0 else "Новый голос по запросу",
                "voice_prompt": message.strip(),
                "gender": gender,
                "pitch_semitones": pitch,
                "warmth": warmth,
                "text": text_to_speak,
                "engine": engine,
                "speed": speed,
                "language": "ru",
            },
        }

    # 5. Default: Text-to-Speech
    return {
        "intent": "tts",
        "reply": (
            "Заполнил форму «Синтез речи»"
            + (f" (профиль: «{matched['name']}», движок: {engine})" if matched else "")
            + ". Подтвердите параметры ниже для генерации."
        ),
        "form_data": {
            "text": text_to_speak,
            "profile_id": matched["id"] if matched else "",
            "engine": engine,
            "stability": 0.65,
            "similarity": 0.78,
            "speed": speed,
            "language": "ru",
        },
    }


def analyze_request(
    message: str,
    attached_audio_id: Optional[str],
    attached_audio_name: Optional[str],
    profiles: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Use Gemma via Ollama to classify user intent and auto-fill UI forms."""
    t0 = time.perf_counter()
    fallback = _heuristic_analyze(
        message, attached_audio_id, attached_audio_name, profiles
    )

    if not is_ollama_available():
        elapsed = round(time.perf_counter() - t0, 3)
        fallback["assistant_backend"] = "rule-fallback"
        fallback["metrics"] = {"elapsed_sec": elapsed, "tokens_per_sec": None, "tokens": 0}
        return fallback

    profiles_summary = [
        {
            "id": p["id"],
            "name": p["name"],
            "gender": (p.get("params") or {}).get("gender", "unknown"),
            "description": p.get("description", ""),
        }
        for p in profiles
    ]

    system_prompt = (
        "Ты — AI-ассистент голосовой студии. Пойми запрос пользователя, выбери 1 из 5 сценариев (intent) "
        "и верни СТРОГО валидный JSON без текста вне JSON.\n"
        "КРИТИЧЕСКИ ВАЖНЫЕ ПРАВИЛА:\n"
        "1) Если пользователь просит ПРИДУМАТЬ/СГЕНЕРИРОВАТЬ текст (анекдот, шутку, историю, поздравление, речь и т.п.) и озвучить его — "
        "ТЫ ОБЯЗАН СНАЧАЛА САМ НАПИСАТЬ этот готовый смешной/красивый текст и поместить в `form_data.text` ТОЛЬКО сам готовый текст для озвучки! "
        "НИКОГДА не копируй в `form_data.text` инструкцию пользователя вроде 'сгенерируй анекдот'.\n"
        "2) Если пользователь просит озвучить текст И одновременно описывает тембр/характер голоса которого ещё нет (например «мужским низким», «хриплым», «высоким женским», «роботом») — "
        "выбирай сценарий \"design_and_tts\", чтобы за 2 шага сначала создать такой голос, а потом сразу озвучить им текст!\n"
        "3) Если нужен просто существующий профиль, подбери подходящий `profile_id` из списка по полу/описанию.\n\n"
        "Допустимые intent:\n"
        "1) \"tts\" — озвучка текста готовым профилем. Поля form_data: text, profile_id, engine ('heavy'|'light'), stability (0..1), similarity (0..1), speed (0.7..1.4), language ('ru'|'en'|'auto').\n"
        "2) \"design_and_tts\" — двухшаговый сценарий: создать новый голос по описанию И сразу озвучить им текст. Поля form_data: voice_name, voice_prompt, gender ('male'|'female'|'neutral'), pitch_semitones (-6..6), warmth (-1..1), text, engine ('heavy'|'light'), speed (0.7..1.4).\n"
        "3) \"voice_clone\" — создание профиля из прикреплённого аудио. Поля form_data: audio_id, name, description.\n"
        "4) \"voice_design\" — только создание профиля по текстовому описанию (если озвучивать ничего не просят). Поля form_data: name, prompt, gender ('male'|'female'|'neutral'), pitch_semitones (-6..6), warmth (-1..1), speed (0.75..1.35).\n"
        "5) \"voice_change\" — замена голоса на прикреплённом аудио. Поля form_data: source_audio_id, profile_id, engine ('heavy'|'light'), mode ('asr_tts'|'timbre_dsp'), speed (0.7..1.4).\n\n"
        f"Доступные профили: {json.dumps(profiles_summary, ensure_ascii=False)}\n"
        f"Прикреплённый файл: id={attached_audio_id or 'нет'}, name={attached_audio_name or 'нет'}\n"
        "Верни JSON вида: {\"intent\": \"...\", \"reply\": \"короткий комментарий на русском (1 предложение)\", \"form_data\": {...}}"
    )

    try:
        r = requests.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": OLLAMA_MODEL,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": message},
                ],
                "stream": False,
                "format": "json",
                "options": {"temperature": 0.65, "num_ctx": 2048},
            },
            timeout=90,
        )
        r.raise_for_status()
        resp_json = r.json()
        content = resp_json["message"]["content"]
        parsed = json.loads(content)
        intent = parsed.get("intent")
        elapsed = round(time.perf_counter() - t0, 2)
        eval_count = int(resp_json.get("eval_count") or 0)
        eval_ns = int(resp_json.get("eval_duration") or 0)
        tps = round(eval_count / (eval_ns / 1e9), 1) if eval_count > 0 and eval_ns > 0 else None
        metrics = {"elapsed_sec": elapsed, "tokens_per_sec": tps, "tokens": eval_count}

        if intent not in ("tts", "voice_clone", "voice_design", "voice_change", "design_and_tts"):
            fallback["metrics"] = metrics
            return fallback
        merged_form = {**fallback.get("form_data", {}), **(parsed.get("form_data") or {})}
        if attached_audio_id:
            if intent == "voice_change":
                merged_form["source_audio_id"] = attached_audio_id
                merged_form["source_audio_name"] = attached_audio_name or "audio.wav"
            elif intent == "voice_clone":
                merged_form["audio_id"] = attached_audio_id
                merged_form["audio_name"] = attached_audio_name or "sample.wav"
        return {
            "intent": intent,
            "reply": parsed.get("reply") or fallback["reply"],
            "form_data": merged_form,
            "assistant_backend": f"ollama:{OLLAMA_MODEL}",
            "metrics": metrics,
        }
    except Exception:
        elapsed = round(time.perf_counter() - t0, 2)
        fallback["assistant_backend"] = "rule-fallback"
        fallback["metrics"] = {"elapsed_sec": elapsed, "tokens_per_sec": None, "tokens": 0}
        return fallback
