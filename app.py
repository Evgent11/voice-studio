import importlib.util
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Dict, Optional

import requests
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from audio_utils import (
    get_duration,
    load_audio_mono,
    save_wav,
    transcribe_audio,
    trim_silence,
)
from config import (
    DEFAULT_SAMPLE_RATE,
    LABS_URL,
    OLLAMA_MODEL,
    OLLAMA_URL,
    ORB_THEMES,
    OUTPUTS_DIR,
    PROFILES_DIR,
    STATIC_DIR,
    UPLOADS_DIR,
    WHISPER_MODEL_SIZE,
)
from engines import get_engines_status
from engines.heavy_engine import (
    get_heavy_backend_info,
    is_xtts_available,
    synthesize_by_engine,
    synthesize_heavy,
)
from engines.light_engine import is_f5_available, synthesize_light
from engines.timbre_adapter import finetune_profile_adapter
from engines.voice_changer import replace_voice
from engines.voice_design_engine import generate_designed_voice, is_parler_available
from llm_assistant import analyze_request
from storage import (
    add_history,
    create_profile,
    delete_history,
    delete_profile,
    get_profile,
    init_db,
    list_history,
    list_model_stats,
    list_profiles,
    record_model_stat,
    update_profile_params,
)

app = FastAPI(title="Voice Studio", version="1.0.0")

# Thread-safe in-memory progress tracking for synthesis / cloning / voice-change jobs
_progress_store: Dict[str, dict] = {}
_progress_lock = threading.Lock()


def _set_progress(task_id: Optional[str], percent: int, stage: str, done: bool = False) -> None:
    if not task_id:
        return
    with _progress_lock:
        _progress_store[task_id] = {
            "percent": max(0, min(100, int(percent))),
            "stage": stage,
            "done": done,
            "updated_at": time.time(),
        }


def _make_progress_cb(task_id: Optional[str]):
    if not task_id:
        return None
    return lambda pct, stage: _set_progress(task_id, pct, stage, done=False)


@app.get("/api/progress/{task_id}")
def api_get_progress(task_id: str):
    with _progress_lock:
        entry = _progress_store.get(task_id)
    if not entry:
        return {"percent": 0, "stage": "Подготовка...", "done": False}
    return entry


def _to_media_url(abs_path: str) -> str:
    p = Path(abs_path).resolve()
    for mount_name, base in (
        ("outputs", OUTPUTS_DIR.resolve()),
        ("profiles", PROFILES_DIR.resolve()),
        ("uploads", UPLOADS_DIR.resolve()),
    ):
        try:
            rel = p.relative_to(base)
            return f"/media/{mount_name}/{rel.as_posix()}"
        except ValueError:
            continue
    return ""


def _enrich_profile(p: dict) -> dict:
    out = dict(p)
    out["audio_url"] = _to_media_url(p["ref_audio_path"]) if p.get("ref_audio_path") else ""
    idx = sum(ord(ch) for ch in p["id"]) % len(ORB_THEMES)
    out["accent_color"] = ORB_THEMES[idx]["accent"]
    out["orb_colors"] = ORB_THEMES[idx]["colors"]
    if not out.get("gradient"):
        out["gradient"] = ORB_THEMES[idx]["gradient"]
    return out


def _enrich_history(h: dict) -> dict:
    out = dict(h)
    out["audio_url"] = _to_media_url(h["audio_path"]) if h.get("audio_path") else ""
    return out


def _seed_default_profiles() -> None:
    if list_profiles():
        return
    defaults = [
        {
            "id": "demo_narrator",
            "name": "Артём — Диктор",
            "description": "Спокойный, глубокий мужской голос для презентаций и озвучки",
            "params": {
                "gender": "male",
                "pitch_semitones": -1.5,
                "warmth": 0.35,
                "speed": 0.98,
            },
            "sample_text": "Здравствуйте! Я Артём, базовый дикторский профиль студии VoxLab.",
        },
        {
            "id": "demo_soft",
            "name": "Алина — Мягкий тембр",
            "description": "Тёплый, выразительный женский голос для ассистента и подкастов",
            "params": {
                "gender": "female",
                "pitch_semitones": 1.8,
                "warmth": 0.25,
                "speed": 1.02,
            },
            "sample_text": "Привет! Я Алина. Вы можете использовать мой голос или создать собственный.",
        },
    ]
    for item in defaults:
        wav_path = str(PROFILES_DIR / f"{item['id']}.wav")
        try:
            generate_designed_voice(
                item["description"],
                item["params"],
                wav_path,
                preview_text=item["sample_text"],
            )
        except Exception:
            pass
        create_profile(
            profile_id=item["id"],
            name=item["name"],
            description=item["description"],
            source_type="design",
            ref_audio_path=wav_path,
            ref_text=item["sample_text"],
            params=item["params"],
        )


init_db()
_seed_default_profiles()

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/media/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")
app.mount("/media/profiles", StaticFiles(directory=str(PROFILES_DIR)), name="profiles")
app.mount("/media/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")


# ---------- Pydantic Schemas ----------
class TranscribeReq(BaseModel):
    audio_id: str
    language: Optional[str] = None


class CloneProfileReq(BaseModel):
    audio_id: str
    name: str = Field("Профиль", min_length=1, max_length=80)
    description: str = ""
    ref_text: str = ""
    engine: str = "heavy"
    preview_only: bool = False
    preview_text: Optional[str] = None
    task_id: Optional[str] = None


class DesignProfileReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    prompt: str = ""
    gender: str = "neutral"
    pitch_semitones: float = 0.0
    warmth: float = 0.15
    speed: float = 1.0
    engine: str = "parametric"
    preview_only: bool = False
    preview_text: Optional[str] = None
    task_id: Optional[str] = None


class TTSReq(BaseModel):
    profile_id: str
    text: str = Field(..., min_length=1)
    engine: str = "heavy"
    stability: float = 0.65
    similarity: float = 0.78
    speed: float = 1.0
    language: str = "ru"
    task_id: Optional[str] = None


class VoiceChangeReq(BaseModel):
    source_audio_id: str
    profile_id: str
    engine: str = "heavy"
    mode: str = "asr_tts"
    stability: float = 0.65
    similarity: float = 0.78
    speed: float = 1.0
    language: str = "ru"
    task_id: Optional[str] = None


class DiscardDraftReq(BaseModel):
    draft_url: str


class AssistantReq(BaseModel):
    message: str = Field(..., min_length=1)
    attached_audio_id: Optional[str] = None
    attached_audio_name: Optional[str] = None


def _resolve_upload(file_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{8,32}", file_id or ""):
        raise HTTPException(status_code=400, detail="Некорректный идентификатор файла")
    matches = list(UPLOADS_DIR.glob(f"{file_id}.*"))
    if not matches:
        raise HTTPException(status_code=404, detail="Загруженный файл не найден")
    return matches[0]


# ---------- Routes ----------
@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


def _probe_http(url: str, timeout: float = 1.2):
    t0 = time.perf_counter()
    try:
        r = requests.get(url, timeout=timeout)
        ms = int((time.perf_counter() - t0) * 1000)
        return True, r.status_code, ms, r.json() if "json" in r.headers.get("content-type", "") else None
    except requests.exceptions.ConnectionError:
        ms = int((time.perf_counter() - t0) * 1000)
        return False, None, ms, "Connection refused"
    except requests.exceptions.Timeout:
        ms = int((time.perf_counter() - t0) * 1000)
        return False, None, ms, "Timeout"
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return False, None, ms, str(exc)[:60]


@app.get("/api/status")
def api_status():
    ollama_ok, ollama_code, ollama_ms, ollama_body = _probe_http(f"{OLLAMA_URL}/api/tags")
    if ollama_ok and ollama_code == 200:
        models_found = [m.get("name", "") for m in (ollama_body or {}).get("models", [])]
        has_target = any(OLLAMA_MODEL in m for m in models_found)
        ollama_detail = (
            f"HTTP {ollama_code} • {OLLAMA_MODEL} ({ollama_ms} мс)"
            if has_target
            else f"HTTP {ollama_code} • нет {OLLAMA_MODEL} ({ollama_ms} мс)"
        )
        ollama_ready = has_target
    else:
        ollama_ready = False
        ollama_detail = f"Нет ответа :11434 ({ollama_body})"

    heavy_info = get_heavy_backend_info()
    xtts_ready = is_xtts_available()
    f5_ready = is_f5_available()
    parler_ready = is_parler_available()
    whisper_spec = importlib.util.find_spec("faster_whisper") is not None

    models_list = [
        {
            "id": "heavy",
            "group": "Голосовые модели (TTS)",
            "name": "Spectral-VC HD",
            "ok": True,
            "state": "Готов",
            "detail": heavy_info["detail"],
        },
        {
            "id": "light",
            "group": "Голосовые модели (TTS)",
            "name": "Fast Local DSP",
            "ok": True,
            "state": "Готов",
            "detail": "Silero v4 + DSP активен",
        },
        {
            "id": "xtts_v2",
            "group": "Голосовые модели (TTS)",
            "name": "Coqui XTTS-v2",
            "ok": xtts_ready,
            "state": "Готов" if xtts_ready else "Не уст.",
            "detail": "Neural Zero-Shot" if xtts_ready else "Пакет coqui-tts не установлен",
        },
        {
            "id": "f5_tts",
            "group": "Голосовые модели (TTS)",
            "name": "F5-TTS Flow (RU)",
            "ok": f5_ready,
            "state": "Готов" if f5_ready else "Не уст.",
            "detail": "Misha24-10/F5-TTS_RUSSIAN" if f5_ready else "Пакет f5-tts не установлен",
        },
        {
            "id": "ollama",
            "group": "AI и распознавание",
            "name": "Gemma AI",
            "ok": ollama_ready,
            "state": "Онлайн" if ollama_ready else "Оффлайн",
            "detail": ollama_detail,
        },
        {
            "id": "voice_design",
            "group": "AI и распознавание",
            "name": "Дизайн (Parler-TTS)",
            "ok": True,
            "state": "Готов",
            "detail": "Parler-TTS" if parler_ready else "Parametric F0 + тембр",
        },
        {
            "id": "whisper",
            "group": "AI и распознавание",
            "name": "Whisper STT",
            "ok": whisper_spec,
            "state": "Готов" if whisper_spec else "Оффлайн",
            "detail": f"faster-whisper ({WHISPER_MODEL_SIZE})" if whisper_spec else "Не установлен",
        },
    ]

    stats = list_model_stats()
    for m in models_list:
        s = stats.get(m["id"], {})
        m["runs"] = s.get("runs", 0)
        m["avg_tps"] = s.get("avg_tps", 0.0)
        m["avg_sec_per_run"] = s.get("avg_sec_per_run", 0.0)

    return {
        "engines": get_engines_status(),
        "ollama": {"available": ollama_ready, "model": OLLAMA_MODEL, "detail": ollama_detail},
        "models": models_list,
        "model_stats": stats,
        "profiles_count": len(list_profiles()),
        "labs_url": LABS_URL,
    }


@app.post("/api/upload")
def api_upload(file: UploadFile = File(...)):
    file_id = uuid.uuid4().hex[:12]
    ext = Path(file.filename or "audio.wav").suffix.lower() or ".wav"
    raw_path = UPLOADS_DIR / f"{file_id}_raw{ext}"
    wav_path = UPLOADS_DIR / f"{file_id}.wav"

    with open(raw_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    try:
        audio, sr = load_audio_mono(raw_path, target_sr=DEFAULT_SAMPLE_RATE)
        if audio.size == 0:
            raise ValueError("Аудиофайл пуст или не содержит аудиоданных")
        save_wav(wav_path, audio, sr=sr)
        if raw_path.exists():
            raw_path.unlink()
    except Exception as exc:
        for leftover in (raw_path, wav_path):
            if leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass
        raise HTTPException(
            status_code=400, detail=f"Не удалось декодировать аудио: {exc}"
        )

    return {
        "file_id": file_id,
        "filename": file.filename or f"{file_id}.wav",
        "url": _to_media_url(str(wav_path)),
        "duration_sec": get_duration(wav_path),
    }


def _calc_text_metrics(text: str, elapsed_sec: float, audio_dur: float = 0.0) -> dict:
    approx_tokens = max(1, round(len(text.strip()) / 3.5)) if text.strip() else 0
    tps = round(approx_tokens / elapsed_sec, 1) if elapsed_sec > 0 and approx_tokens > 0 else None
    rtf = round(elapsed_sec / audio_dur, 2) if audio_dur > 0 else None
    return {
        "elapsed_sec": round(elapsed_sec, 2),
        "tokens_per_sec": tps,
        "tokens": approx_tokens,
        "rtf": rtf,
    }


@app.post("/api/transcribe")
def api_transcribe(req: TranscribeReq):
    src = _resolve_upload(req.audio_id)
    t0 = time.perf_counter()
    try:
        text = transcribe_audio(src, language=req.language)
        elapsed = time.perf_counter() - t0
        m = _calc_text_metrics(text, elapsed)
        record_model_stat("whisper", elapsed, m["tokens"])
        return {"text": text, "metrics": m}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ошибка распознавания: {exc}")


@app.get("/api/profiles")
def api_list_profiles():
    return {"profiles": [_enrich_profile(p) for p in list_profiles()]}


@app.post("/api/profiles/clone")
def api_clone_profile(req: CloneProfileReq):
    src = _resolve_upload(req.audio_id)
    t0 = time.perf_counter()

    if req.preview_only:
        preview_wav = OUTPUTS_DIR / f"clone_preview_{uuid.uuid4().hex[:10]}.wav"
        sample_text = (
            req.preview_text
            or "Здравствуйте! Это предпрослушивание клонированного голосового профиля."
        )
        _set_progress(req.task_id, 10, "Анализ эталонной записи...")
        ref_text = req.ref_text.strip()
        if not ref_text:
            _set_progress(req.task_id, 18, "Автотранскрибация (Whisper)...")
            try:
                ref_text = transcribe_audio(src, language="ru")
            except Exception:
                ref_text = ""
        pseudo_profile = {
            "id": "preview",
            "name": req.name or "Предпрослушивание",
            "source_type": "audio",
            "ref_audio_path": str(src),
            "ref_text": ref_text,
            "params": {},
        }
        try:
            synthesize_by_engine(
                req.engine,
                sample_text,
                pseudo_profile,
                str(preview_wav),
                {"speed": 1.0, "similarity": 0.85},
                progress_cb=_make_progress_cb(req.task_id),
            )
        except RuntimeError as exc:
            _set_progress(req.task_id, 100, "Ошибка", done=True)
            raise HTTPException(status_code=503, detail=str(exc))
        _set_progress(req.task_id, 100, "Готово", done=True)
        elapsed = time.perf_counter() - t0
        dur = get_duration(preview_wav)
        m = _calc_text_metrics(sample_text, elapsed, dur)
        record_model_stat(req.engine, elapsed, m["tokens"])
        return {
            "preview_url": _to_media_url(str(preview_wav)),
            "duration_sec": dur,
            "ref_text": ref_text,
            "metrics": m,
        }

    pid = uuid.uuid4().hex[:12]
    dst_wav = PROFILES_DIR / f"{pid}.wav"

    audio, sr = load_audio_mono(src, target_sr=DEFAULT_SAMPLE_RATE)
    audio = trim_silence(audio, sr=sr)
    save_wav(dst_wav, audio, sr=sr)

    ref_text = req.ref_text.strip()
    if not ref_text:
        try:
            ref_text = transcribe_audio(dst_wav, language="ru")
        except Exception:
            ref_text = ""

    profile = create_profile(
        profile_id=pid,
        name=req.name,
        description=req.description or "Клонированный голосовой профиль",
        source_type="audio",
        ref_audio_path=str(dst_wav),
        ref_text=ref_text,
        params={"duration_sec": get_duration(dst_wav)},
    )
    try:
        ft = _run_profile_finetune(profile)
        profile = ft["profile"]
    except Exception:
        profile = _enrich_profile(profile)
    if src.exists():
        try:
            src.unlink()
        except OSError:
            pass
    return {"profile": profile}


@app.post("/api/profiles/design")
def api_design_profile(req: DesignProfileReq):
    t0 = time.perf_counter()
    params = {
        "gender": req.gender,
        "pitch_semitones": float(req.pitch_semitones),
        "warmth": float(req.warmth),
        "speed": float(req.speed),
        "prompt": req.prompt,
    }
    sample_text = (
        req.preview_text
        or "Здравствуйте! Это образец нового голоса, созданного по текстовому описанию."
    )

    if req.engine == "parler_tts" and not is_parler_available():
        raise HTTPException(
            status_code=503,
            detail="Модель Parler-TTS не установлена. Выберите Parametric F0 + тембр.",
        )

    if req.preview_only:
        out_id = f"preview_{uuid.uuid4().hex[:10]}"
        out_wav = OUTPUTS_DIR / f"{out_id}.wav"
        _set_progress(req.task_id, 25, "Синтез образца голоса...")
        generate_designed_voice(
            req.prompt, params, str(out_wav), preview_text=sample_text, engine=req.engine
        )
        _set_progress(req.task_id, 100, "Готово", done=True)
        elapsed = time.perf_counter() - t0
        dur = get_duration(out_wav)
        m = _calc_text_metrics(sample_text, elapsed, dur)
        record_model_stat("voice_design", elapsed, m["tokens"])
        return {
            "preview_url": _to_media_url(str(out_wav)),
            "duration_sec": dur,
            "metrics": m,
        }

    pid = uuid.uuid4().hex[:12]
    dst_wav = PROFILES_DIR / f"{pid}.wav"
    generate_designed_voice(
        req.prompt, params, str(dst_wav), preview_text=sample_text, engine=req.engine
    )

    profile = create_profile(
        profile_id=pid,
        name=req.name,
        description=req.prompt,
        source_type="design",
        ref_audio_path=str(dst_wav),
        ref_text=sample_text,
        params=params,
    )
    return {"profile": _enrich_profile(profile)}


def _run_profile_finetune(profile: dict) -> dict:
    ref_audio = profile.get("ref_audio_path") or ""
    if not ref_audio or not os.path.exists(ref_audio):
        raise RuntimeError("У профиля отсутствует эталонная аудиозапись для дообучения.")
    base_text = (
        profile.get("ref_text")
        or "Здравствуйте! Это калибровочный образец речи для дообучения нейронного адаптера тембра."
    )
    tmp_base = OUTPUTS_DIR / f"ft_base_{uuid.uuid4().hex[:10]}.wav"
    adapter_path = PROFILES_DIR / f"{profile['id']}_adapter.pt"
    try:
        synthesize_light(base_text, profile, str(tmp_base), {"speed": 1.0})
        res = finetune_profile_adapter(
            ref_audio_path=ref_audio,
            base_audio_path=str(tmp_base),
            save_path=str(adapter_path),
            sr=DEFAULT_SAMPLE_RATE,
            epochs=80,
            lr=1e-2,
        )
    finally:
        if tmp_base.exists():
            try:
                tmp_base.unlink()
            except OSError:
                pass
    updated = update_profile_params(
        profile["id"],
        {
            "adapter_path": str(adapter_path),
            "adapter_loss": res["final_loss"],
            "adapter_initial_loss": res["initial_loss"],
            "adapter_epochs": res["epochs"],
        },
    )
    record_model_stat("timbre_adapter", float(res["elapsed_sec"]), float(res["epochs"]))
    return {"metrics": res, "profile": _enrich_profile(updated or profile)}


@app.post("/api/profiles/{profile_id}/finetune")
def api_finetune_profile(profile_id: str):
    profile = get_profile(profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Профиль не найден")
    try:
        return _run_profile_finetune(profile)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ошибка дообучения адаптера: {exc}")


@app.post("/api/profiles/discard-draft")
def api_discard_draft(req: DiscardDraftReq):
    prefix = "/media/outputs/"
    if req.draft_url.startswith(prefix):
        fname = Path(req.draft_url[len(prefix):]).name
        target = (OUTPUTS_DIR / fname).resolve()
        if target.parent == OUTPUTS_DIR.resolve() and target.exists():
            try:
                target.unlink()
            except OSError:
                pass
    return {"ok": True}


@app.delete("/api/profiles/{profile_id}")
def api_delete_profile(profile_id: str):
    p = get_profile(profile_id)
    if not p:
        raise HTTPException(status_code=404, detail="Профиль не найден")
    delete_profile(profile_id)
    for fpath in (
        p.get("ref_audio_path"),
        (p.get("params") or {}).get("adapter_path"),
    ):
        if fpath and os.path.exists(fpath):
            try:
                os.remove(fpath)
            except OSError:
                pass
    return {"ok": True}


@app.post("/api/tts")
def api_tts(req: TTSReq):
    profile = get_profile(req.profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Выбранный профиль голоса не найден")

    out_wav = OUTPUTS_DIR / f"tts_{uuid.uuid4().hex[:12]}.wav"
    settings = {
        "stability": req.stability,
        "similarity": req.similarity,
        "speed": req.speed,
        "language": req.language,
    }

    t0 = time.perf_counter()
    _set_progress(req.task_id, 5, "Подготовка синтеза...")
    try:
        synthesize_by_engine(
            req.engine,
            req.text,
            profile,
            str(out_wav),
            settings,
            progress_cb=_make_progress_cb(req.task_id),
        )
    except RuntimeError as exc:
        _set_progress(req.task_id, 100, "Ошибка", done=True)
        raise HTTPException(status_code=503, detail=str(exc))
    except Exception as exc:
        _set_progress(req.task_id, 100, "Ошибка", done=True)
        raise HTTPException(status_code=500, detail=f"Ошибка синтеза речи: {exc}")
    _set_progress(req.task_id, 100, "Готово", done=True)

    elapsed = time.perf_counter() - t0
    dur = get_duration(out_wav)
    m = _calc_text_metrics(req.text, elapsed, dur)
    record_model_stat(req.engine, elapsed, m["tokens"])
    item = add_history(
        task_type="tts",
        profile_id=profile["id"],
        profile_name=profile["name"],
        engine=req.engine,
        text=req.text,
        audio_path=str(out_wav),
        duration_sec=dur,
    )
    return {
        "item": _enrich_history(item),
        "metrics": m,
    }


@app.post("/api/voice-change")
def api_voice_change(req: VoiceChangeReq):
    src = _resolve_upload(req.source_audio_id)
    profile = get_profile(req.profile_id)
    if not profile:
        raise HTTPException(status_code=404, detail="Целевой профиль голоса не найден")

    out_wav = OUTPUTS_DIR / f"vc_{uuid.uuid4().hex[:12]}.wav"
    settings = {
        "stability": req.stability,
        "similarity": req.similarity,
        "speed": req.speed,
        "language": req.language,
    }

    t0 = time.perf_counter()
    _set_progress(req.task_id, 5, "Подготовка переозвучки...")
    try:
        res = replace_voice(
            source_audio_path=str(src),
            profile=profile,
            engine_id=req.engine,
            mode=req.mode,
            settings=settings,
            out_path=str(out_wav),
            progress_cb=_make_progress_cb(req.task_id),
        )
    except RuntimeError as exc:
        _set_progress(req.task_id, 100, "Ошибка", done=True)
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        _set_progress(req.task_id, 100, "Ошибка", done=True)
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        _set_progress(req.task_id, 100, "Ошибка", done=True)
        raise HTTPException(status_code=500, detail=f"Ошибка переозвучки: {exc}")
    _set_progress(req.task_id, 100, "Готово", done=True)

    elapsed = time.perf_counter() - t0
    dur = get_duration(out_wav)
    m = _calc_text_metrics(res["transcript"], elapsed, dur)
    record_model_stat(req.engine, elapsed, m["tokens"])
    item = add_history(
        task_type="voice_change",
        profile_id=profile["id"],
        profile_name=profile["name"],
        engine=req.engine,
        text=res["transcript"],
        audio_path=str(out_wav),
        duration_sec=dur,
    )
    return {
        "item": _enrich_history(item),
        "transcript": res["transcript"],
        "segments_count": res["segments_count"],
        "original_url": _to_media_url(str(src)),
        "metrics": m,
    }


@app.get("/api/history")
def api_list_history():
    return {"items": [_enrich_history(h) for h in list_history()]}


@app.delete("/api/history/{history_id}")
def api_delete_history(history_id: str):
    audio_path = delete_history(history_id)
    if audio_path is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    if audio_path and os.path.exists(audio_path):
        try:
            p = Path(audio_path).resolve()
            if p.parent == OUTPUTS_DIR.resolve():
                p.unlink()
        except OSError:
            pass
    return {"ok": True}


@app.post("/api/assistant")
def api_assistant(req: AssistantReq):
    profiles = list_profiles()
    res = analyze_request(
        message=req.message,
        attached_audio_id=req.attached_audio_id,
        attached_audio_name=req.attached_audio_name,
        profiles=profiles,
    )
    m = res.get("metrics") or {}
    if res.get("assistant_backend", "").startswith("ollama") and m.get("elapsed_sec"):
        record_model_stat("ollama", float(m["elapsed_sec"]), float(m.get("tokens") or 0))
    return res
