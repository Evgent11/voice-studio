import importlib.util
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import requests
import torch

from audio_utils import apply_voice_dsp, load_audio_mono, save_wav, trim_silence
from config import DEFAULT_SAMPLE_RATE, EDGE_TTS_KEY, EDGE_TTS_URL, EDGE_TTS_VOICES

_f5_model = None
_f5_lock = threading.Lock()
_silero_model = None
_silero_lock = threading.Lock()


def is_f5_available() -> bool:
    return importlib.util.find_spec("f5_tts") is not None


def _get_f5_model():
    global _f5_model
    if _f5_model is None:
        with _f5_lock:
            if _f5_model is None:
                from f5_tts.api import F5TTS

                # Use Russian fine-tuned checkpoint so Cyrillic text does not fall back to Chinese
                try:
                    from huggingface_hub import hf_hub_download

                    ckpt_file = hf_hub_download(
                        repo_id="Misha24-10/F5-TTS_RUSSIAN",
                        filename="F5TTS_v1_Base_v2/model_last_inference.safetensors",
                    )
                    vocab_file = hf_hub_download(
                        repo_id="Misha24-10/F5-TTS_RUSSIAN",
                        filename="F5TTS_v1_Base/vocab.txt",
                    )
                    _f5_model = F5TTS(
                        ckpt_file=ckpt_file,
                        vocab_file=vocab_file,
                        device="cpu",
                    )
                except Exception:
                    _f5_model = F5TTS(device="cpu")
    return _f5_model


def _estimate_profile_dsp(profile: Dict[str, Any]) -> Dict[str, float]:
    """Derive acoustic parameters from Voice Design params or reference audio."""
    params = profile.get("params") or {}
    pitch = float(params.get("pitch_semitones", 0.0))
    warmth = float(params.get("warmth", 0.0))
    gender = str(params.get("gender", "neutral")).lower()

    ref_path = profile.get("ref_audio_path")
    if (
        profile.get("source_type") == "audio"
        and abs(pitch) < 0.05
        and ref_path
        and os.path.exists(ref_path)
    ):
        try:
            audio, sr = load_audio_mono(ref_path, target_sr=DEFAULT_SAMPLE_RATE)
            if audio.size > sr // 4:
                spectrum = np.abs(np.fft.rfft(audio[: min(audio.size, sr * 3)]))
                freqs = np.fft.rfftfreq(
                    min(audio.size, sr * 3), d=1.0 / sr
                )
                energy = spectrum.sum() + 1e-8
                centroid = float((freqs * spectrum).sum() / energy)
                # Map spectral centroid (~900..2600 Hz) into subtle semitone shift
                pitch = float(np.clip((centroid - 1650.0) / 220.0, -4.5, 4.5))
                warmth = float(np.clip((1650.0 - centroid) / 900.0, -0.6, 0.7))
        except Exception:
            pass

    return {"pitch_semitones": pitch, "warmth": warmth, "gender": gender}


def _synthesize_sapi_wav(
    text: str, out_wav: str, gender: str = "neutral", speed: float = 1.0
) -> bool:
    """Synthesize speech using Windows System.Speech (offline, Cyrillic-safe)."""
    rate = int(np.clip(round((speed - 1.0) * 6.0), -5, 5))
    fd, txt_path = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    try:
        Path(txt_path).write_text(text, encoding="utf-8")
        gender_hint = (
            "Female"
            if gender == "female"
            else ("Male" if gender == "male" else "")
        )
        ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $synth.GetInstalledVoices() | Where-Object {{ $_.Enabled }}
$ru = $voices | Where-Object {{ $_.VoiceInfo.Culture.Name -like 'ru*' }}
$pool = if ($ru) {{ $ru }} else {{ $voices }}
if ('{gender_hint}' -ne '') {{
    $match = $pool | Where-Object {{ $_.VoiceInfo.Gender.ToString() -eq '{gender_hint}' }} | Select-Object -First 1
    if ($match) {{ $synth.SelectVoice($match.VoiceInfo.Name) }}
    elseif ($pool) {{ $synth.SelectVoice(($pool | Select-Object -First 1).VoiceInfo.Name) }}
}} elseif ($pool) {{
    $synth.SelectVoice(($pool | Select-Object -First 1).VoiceInfo.Name)
}}
$synth.Rate = {rate}
$synth.SetOutputToWaveFile('{out_wav.replace("'", "''")}')
$text = Get-Content -Raw -Encoding UTF8 '{txt_path.replace("'", "''")}'
$synth.Speak($text)
$synth.Dispose()
"""
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return res.returncode == 0 and os.path.exists(out_wav) and os.path.getsize(out_wav) > 100
    except Exception:
        return False
    finally:
        if os.path.exists(txt_path):
            os.remove(txt_path)


def _get_silero():
    global _silero_model
    if _silero_model is None:
        with _silero_lock:
            if _silero_model is None:
                model, _ = torch.hub.load(
                    repo_or_dir="snakers4/silero-models",
                    model="silero_tts",
                    language="ru",
                    speaker="v4_ru",
                    trust_repo=True,
                )
                _silero_model = model
    return _silero_model


def _split_chunks(text: str, max_len: int = 450) -> List[str]:
    sentences = re.split(r"(?<=[.!?…])\s+", text.strip())
    chunks: List[str] = []
    cur = ""
    for s in sentences:
        if not s:
            continue
        if len(cur) + len(s) + 1 <= max_len:
            cur = f"{cur} {s}".strip()
        else:
            if cur:
                chunks.append(cur)
            cur = s[:max_len]
    if cur:
        chunks.append(cur)
    return chunks or [text[:max_len]]


def _int_to_ru_words(n: int) -> str:
    """Convert non-negative integer (0..999999) into Russian words."""
    if n == 0:
        return "ноль"
    units_m = ["", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
    units_f = ["", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
    teens = [
        "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
        "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
    ]
    tens = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто"]
    hundreds = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот", "девятьсот"]

    def _triplet(val: int, female: bool = False) -> List[str]:
        out: List[str] = []
        h, rem = divmod(val, 100)
        if h:
            out.append(hundreds[h])
        if 10 <= rem <= 19:
            out.append(teens[rem - 10])
        else:
            t, u = divmod(rem, 10)
            if t:
                out.append(tens[t])
            if u:
                out.append((units_f if female else units_m)[u])
        return out

    words: List[str] = []
    th, rem = divmod(n, 1000)
    if th:
        words.extend(_triplet(th, female=True))
        th_mod100 = th % 100
        th_mod10 = th % 10
        if 11 <= th_mod100 <= 19 or th_mod10 == 0 or th_mod10 >= 5:
            words.append("тысяч")
        elif th_mod10 == 1:
            words.append("тысяча")
        else:
            words.append("тысячи")
    if rem:
        words.extend(_triplet(rem, female=False))
    return " ".join(words)


def _normalize_ru_numbers(text: str) -> str:
    """Replace percentages and integers (up to 6 digits) with Russian words for Silero v4_ru."""
    if not re.search(r"[а-яА-ЯёЁ]", text):
        return text
    s = re.sub(r"(\d+)\s*%", lambda m: f"{m.group(1)} процентов", text)

    def _repl(m: re.Match) -> str:
        raw = m.group(0)
        if len(raw) <= 6:
            return _int_to_ru_words(int(raw))
        return " ".join(_int_to_ru_words(int(ch)) for ch in raw)

    return re.sub(r"\d+", _repl, s)


def _synthesize_silero_wav(
    text: str,
    out_wav: str,
    gender: str = "neutral",
    pitch_hint: float = 0.0,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> bool:
    """Offline neural Russian TTS via Silero v4_ru (natural prosody, zero robotic SAPI)."""
    text = _normalize_ru_numbers(text)
    # Only use Silero ru when text is predominantly Cyrillic (no raw digits/Latin unsupported chars)
    if not re.search(r"[а-яА-ЯёЁ]", text):
        return False
    if re.search(r"[A-Za-z0-9]", text):
        return False
    if gender == "female":
        speaker = "xenia" if pitch_hint >= 0 else "baya"
    elif gender == "male":
        speaker = "eugene" if pitch_hint < -1.0 else "aidar"
    else:
        speaker = "aidar"
    try:
        if progress_cb:
            progress_cb(12, "Загрузка модели Silero TTS v4...")
        model = _get_silero()
        parts: List[np.ndarray] = []
        chunks = _split_chunks(text)
        total = max(1, len(chunks))
        pause = np.zeros(int(0.18 * DEFAULT_SAMPLE_RATE), dtype=np.float32)
        for idx, chunk in enumerate(chunks):
            if progress_cb:
                pct = 20 + int((idx / total) * 45)
                progress_cb(pct, f"Синтез речи (фрагмент {idx + 1}/{total})...")
            audio_t = model.apply_tts(
                text=chunk,
                speaker=speaker,
                sample_rate=DEFAULT_SAMPLE_RATE,
                put_accent=True,
                put_yo=True,
            )
            arr = audio_t.detach().cpu().numpy().astype(np.float32)
            if arr.size:
                parts.append(arr)
                parts.append(pause)
        if not parts:
            return False
        full = np.concatenate(parts[:-1]) if len(parts) > 1 else parts[0]
        save_wav(out_wav, full, sr=DEFAULT_SAMPLE_RATE)
        if progress_cb:
            progress_cb(68, "Базовая речь синтезирована")
        return True
    except Exception:
        return False


def _synthesize_edge_tts_wav(
    text: str, out_wav: str, gender: str = "neutral"
) -> bool:
    """Synthesize natural Russian neural speech via local Edge-TTS container (:5050)."""
    voice = EDGE_TTS_VOICES.get(gender, EDGE_TTS_VOICES["neutral"])
    fd, mp3_tmp = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        r = requests.post(
            EDGE_TTS_URL,
            json={"model": "tts-1", "input": text, "voice": voice},
            headers={"Authorization": f"Bearer {EDGE_TTS_KEY}"},
            timeout=25,
        )
        if r.status_code >= 400 or len(r.content) < 200:
            return False
        with open(mp3_tmp, "wb") as f:
            f.write(r.content)
        audio, sr = load_audio_mono(mp3_tmp, target_sr=DEFAULT_SAMPLE_RATE)
        if audio.size < 200:
            return False
        save_wav(out_wav, audio, sr=sr)
        return True
    except Exception:
        return False
    finally:
        if os.path.exists(mp3_tmp):
            os.remove(mp3_tmp)


def _synthesize_clean_fallback(text: str, sr: int = DEFAULT_SAMPLE_RATE) -> np.ndarray:
    """Guaranteed last-resort syllable-cadence waveform if OS SAPI is unavailable."""
    dur = float(np.clip(max(1.2, len(text) * 0.065), 1.2, 12.0))
    t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    f0 = 155.0 + 18.0 * np.sin(2.0 * np.pi * 1.4 * t)
    env = 0.5 + 0.5 * np.sin(2.0 * np.pi * 3.8 * t)
    sig = (
        0.55 * np.sin(2.0 * np.pi * f0 * t)
        + 0.25 * np.sin(2.0 * np.pi * 2.0 * f0 * t)
        + 0.12 * np.sin(2.0 * np.pi * 3.0 * f0 * t)
    ) * (0.2 + 0.8 * env)
    return (0.25 * sig).astype(np.float32)


def synthesize_f5(
    text: str,
    profile: Dict[str, Any],
    out_path: str,
    settings: Optional[Dict[str, Any]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    """Explicit F5-TTS Flow synthesis using the shared F5TTS singleton."""
    if not is_f5_available():
        raise RuntimeError("Модель F5-TTS Flow не установлена.")
    cfg = settings or {}
    speed = float(cfg.get("speed", 1.0))
    stability = float(cfg.get("stability", 0.65))
    ref_audio = profile.get("ref_audio_path") or ""
    ref_text = profile.get("ref_text") or ""
    if not (ref_audio and os.path.exists(ref_audio)):
        raise RuntimeError("У выбранного профиля отсутствует референсное аудио для F5-TTS.")

    # Trim long reference audio to <= 12s so F5-TTS attention stays stable
    max_ref_sec = 12.0
    tmp_ref_wav: Optional[str] = None
    effective_ref = ref_audio
    try:
        ref_arr, ref_sr = load_audio_mono(ref_audio, target_sr=DEFAULT_SAMPLE_RATE)
        ref_trimmed = trim_silence(ref_arr, sr=ref_sr)
        if ref_trimmed.size > int(max_ref_sec * ref_sr):
            ref_trimmed = ref_trimmed[: int(max_ref_sec * ref_sr)]
            fd, tmp_ref_wav = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            save_wav(tmp_ref_wav, ref_trimmed, sr=ref_sr)
            effective_ref = tmp_ref_wav
            ref_text = ""  # Re-transcribe the exact trimmed clip so ref_text matches audio

        if not ref_text.strip():
            if progress_cb:
                progress_cb(15, "Распознавание эталонного аудио (Whisper)...")
            try:
                from audio_utils import transcribe_audio

                ref_text = transcribe_audio(effective_ref, language="ru")
            except Exception:
                ref_text = ""
        if progress_cb:
            progress_cb(30, "Загрузка F5-TTS (RU)...")
        model = _get_f5_model()
        nfe_step = int(16 + round(stability * 16))
        if progress_cb:
            progress_cb(50, f"Диффузионный синтез F5-TTS ({nfe_step} шагов)...")
        wav, sr, _ = model.infer(
            ref_file=effective_ref,
            ref_text=ref_text,
            gen_text=text,
            speed=speed,
            nfe_step=nfe_step,
        )
        if progress_cb:
            progress_cb(90, "Нормализация и сохранение WAV...")
        audio = np.asarray(wav, dtype=np.float32)
        if sr != DEFAULT_SAMPLE_RATE:
            save_wav(out_path, audio, sr=sr)
            audio, _ = load_audio_mono(out_path, DEFAULT_SAMPLE_RATE)
        return save_wav(out_path, audio, sr=DEFAULT_SAMPLE_RATE)
    finally:
        if tmp_ref_wav and os.path.exists(tmp_ref_wav):
            try:
                os.remove(tmp_ref_wav)
            except OSError:
                pass


def synthesize_light(
    text: str,
    profile: Dict[str, Any],
    out_path: str,
    settings: Optional[Dict[str, Any]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    """Fast Local DSP synthesis (always runs fast SAPI + profile DSP)."""
    cfg = settings or {}
    speed = float(cfg.get("speed", 1.0))
    dsp = _estimate_profile_dsp(profile)
    fd, raw_wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        ok = _synthesize_silero_wav(
            text,
            raw_wav,
            gender=str(dsp["gender"]),
            pitch_hint=float(dsp["pitch_semitones"]),
            progress_cb=progress_cb,
        )
        if not ok:
            if progress_cb:
                progress_cb(35, "Синтез через Edge-TTS...")
            ok = _synthesize_edge_tts_wav(text, raw_wav, gender=str(dsp["gender"]))
        if not ok:
            if progress_cb:
                progress_cb(45, "Синтез через системный SAPI...")
            ok = _synthesize_sapi_wav(
                text, raw_wav, gender=str(dsp["gender"]), speed=1.0
            )
        if ok:
            audio, sr = load_audio_mono(raw_wav, DEFAULT_SAMPLE_RATE)
        else:
            sr = DEFAULT_SAMPLE_RATE
            audio = _synthesize_clean_fallback(text, sr=sr)

        if progress_cb:
            progress_cb(80, "Применение DSP (тон, скорость, теплота)...")
        profile_speed = float((profile.get("params") or {}).get("speed", 1.0))
        final_speed = float(np.clip(speed * profile_speed, 0.7, 1.45))
        styled = apply_voice_dsp(
            audio,
            sr=DEFAULT_SAMPLE_RATE,
            pitch_semitones=float(dsp["pitch_semitones"]),
            speed=final_speed,
            warmth=float(dsp["warmth"]),
        )
        if progress_cb:
            progress_cb(94, "Сохранение аудиофайла...")
        return save_wav(out_path, styled, sr=DEFAULT_SAMPLE_RATE)
    finally:
        if os.path.exists(raw_wav):
            os.remove(raw_wav)


def design_voice_sample(
    prompt: str,
    params: Dict[str, Any],
    out_path: str,
    preview_text: Optional[str] = None,
) -> str:
    """Create a 5-8s reference WAV sample matching a text-designed voice profile."""
    sample_text = (
        preview_text
        or "Привет! Это тестовый образец моего нового персонализированного голоса, созданного по вашему описанию."
    )
    pseudo_profile = {
        "source_type": "design",
        "ref_audio_path": "",
        "ref_text": sample_text,
        "params": params,
    }
    return synthesize_light(
        text=sample_text,
        profile=pseudo_profile,
        out_path=out_path,
        settings={"speed": float(params.get("speed", 1.0))},
    )
