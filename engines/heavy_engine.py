import base64
import importlib.util
import os
import tempfile
import threading
from typing import Any, Callable, Dict, Optional

import numpy as np
from scipy.signal import istft, stft

from audio_utils import apply_voice_dsp, load_audio_mono, normalize_audio, save_wav, trim_silence
from config import DEFAULT_SAMPLE_RATE
from engines.light_engine import (
    _synthesize_clean_fallback,
    _synthesize_edge_tts_wav,
    _synthesize_sapi_wav,
    _synthesize_silero_wav,
    is_f5_available,
    synthesize_f5,
    synthesize_light,
)
from engines.timbre_adapter import predict_adapter_delta

_xtts_model = None
_xtts_lock = threading.Lock()


def is_xtts_available() -> bool:
    return importlib.util.find_spec("TTS") is not None


def is_heavy_available() -> bool:
    return True


def get_heavy_backend_info() -> Dict[str, Any]:
    if is_xtts_available():
        return {"ok": True, "backend": "xtts-v2", "detail": "XTTS-v2 (Coqui) готов"}
    if is_f5_available():
        return {"ok": True, "backend": "f5-tts", "detail": "F5-TTS (RU) готов"}
    return {"ok": True, "backend": "spectral-vc", "detail": "Spectral-VC (F0 + тембр)"}


def _get_xtts():
    global _xtts_model
    if _xtts_model is None:
        with _xtts_lock:
            if _xtts_model is None:
                os.environ["COQUI_TOS_AGREED"] = "1"
                from TTS.api import TTS

                _xtts_model = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to("cpu")
    return _xtts_model


def _estimate_f0_hz(audio: np.ndarray, sr: int) -> float:
    """Autocorrelation pitch estimator over voiced frames (75-360 Hz)."""
    if audio.size < sr // 4:
        return 150.0
    frame_len = int(0.04 * sr)
    hop = int(0.02 * sr)
    min_lag = max(1, int(sr / 360.0))
    max_lag = min(frame_len - 1, int(sr / 75.0))
    f0s = []
    for start in range(0, min(audio.size, sr * 5) - frame_len, hop):
        frame = audio[start : start + frame_len]
        rms = float(np.sqrt(np.mean(frame * frame)))
        if rms < 0.02:
            continue
        frame = frame - np.mean(frame)
        ac = np.correlate(frame, frame, mode="full")[frame_len - 1 :]
        if ac[0] <= 1e-8:
            continue
        ac_norm = ac / ac[0]
        seg = ac_norm[min_lag:max_lag]
        if seg.size == 0:
            continue
        peak_idx = int(np.argmax(seg))
        if seg[peak_idx] > 0.35:
            f0s.append(float(sr) / float(min_lag + peak_idx))
    return float(np.median(f0s)) if f0s else 150.0


def _spectral_envelope(audio: np.ndarray, sr: int, n_fft: int = 1024, n_bands: int = 24) -> np.ndarray:
    """Compute mean log-magnitude spectral envelope across voiced frames."""
    _, _, zxx = stft(audio, fs=sr, nperseg=n_fft, noverlap=n_fft // 2)
    mag = np.abs(zxx)
    energy = np.mean(mag, axis=0)
    voiced = mag[:, energy > np.percentile(energy, 30)] if mag.shape[1] > 4 else mag
    mean_spec = np.mean(voiced, axis=1) + 1e-6
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    band_edges = np.geomspace(80.0, min(10000.0, sr * 0.48), n_bands + 1)
    env = np.zeros(n_bands, dtype=np.float32)
    for i in range(n_bands):
        mask = (freqs >= band_edges[i]) & (freqs < band_edges[i + 1])
        env[i] = float(np.mean(np.log(mean_spec[mask]))) if np.any(mask) else float(np.log(1e-5))
    return env


def _transfer_speaker_timbre(
    base_audio: np.ndarray,
    ref_audio: np.ndarray,
    sr: int,
    similarity: float = 0.8,
    speed: float = 1.0,
    adapter_path: Optional[str] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> np.ndarray:
    """Gentle F0 pitch and spectral-envelope transfer (uses fine-tuned neural adapter if available)."""
    if progress_cb:
        progress_cb(72, "Оценка частоты основного тона F0...")
    src_f0 = _estimate_f0_hz(base_audio, sr)
    ref_f0 = _estimate_f0_hz(ref_audio, sr)
    ratio = float(np.clip(ref_f0 / max(src_f0, 60.0), 0.72, 1.38))
    semitones = float(12.0 * np.log2(ratio)) * float(np.clip(similarity, 0.2, 1.0)) * 0.65
    semitones = float(np.clip(semitones, -3.5, 3.5))

    pitched = apply_voice_dsp(base_audio, sr=sr, pitch_semitones=semitones, speed=speed, warmth=0.0)

    n_fft = 1024
    src_env = _spectral_envelope(pitched, sr, n_fft=n_fft, n_bands=24)
    strength = float(np.clip(similarity, 0.15, 1.0)) * 0.52

    if adapter_path and os.path.exists(adapter_path):
        if progress_cb:
            progress_cb(82, "Применение дообученного адаптера тембра...")
        try:
            predicted_delta = predict_adapter_delta(adapter_path, src_env)
            diff_bands = np.clip(predicted_delta * (strength / 0.42), -0.65, 0.65)
        except Exception:
            ref_env = _spectral_envelope(ref_audio, sr, n_fft=n_fft, n_bands=24)
            diff_bands = np.clip((ref_env - src_env) * strength, -0.65, 0.65)
    else:
        if progress_cb:
            progress_cb(82, "Перенос 24-полосной огибающей спектра...")
        ref_env = _spectral_envelope(ref_audio, sr, n_fft=n_fft, n_bands=24)
        diff_bands = np.clip((ref_env - src_env) * strength, -0.65, 0.65)

    if progress_cb:
        progress_cb(90, "Обратное преобразование STFT (ISTFT)...")
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    band_edges = np.geomspace(80.0, min(10000.0, sr * 0.48), 25)
    centers = 0.5 * (band_edges[:-1] + band_edges[1:])
    gain_curve = np.exp(np.interp(freqs, centers, diff_bands)).astype(np.float32)

    _, _, zxx = stft(pitched, fs=sr, nperseg=n_fft, noverlap=n_fft // 2)
    zxx_mod = zxx * gain_curve[:, None]
    _, reconstructed = istft(zxx_mod, fs=sr, nperseg=n_fft, noverlap=n_fft // 2)
    return normalize_audio(reconstructed.astype(np.float32))


def _synthesize_xtts(
    text: str, profile: Dict[str, Any], out_path: str, cfg: Dict[str, Any]
) -> str:
    ref_audio = profile.get("ref_audio_path") or ""
    if not (ref_audio and os.path.exists(ref_audio)):
        raise RuntimeError("У выбранного профиля отсутствует референсное аудио для XTTS-v2.")
    speed = float(cfg.get("speed", 1.0))
    lang = str(cfg.get("language", "ru") or "ru")
    if lang == "auto":
        lang = "ru"
    model = _get_xtts()
    model.tts_to_file(
        text=text,
        speaker_wav=ref_audio,
        language=lang,
        file_path=out_path,
        speed=speed,
    )
    audio, _ = load_audio_mono(out_path, target_sr=DEFAULT_SAMPLE_RATE)
    # Trim trailing babble/silence tail occasionally produced by XTTS-v2
    audio = trim_silence(audio, sr=DEFAULT_SAMPLE_RATE, threshold=0.015)
    return save_wav(out_path, audio, sr=DEFAULT_SAMPLE_RATE)


def _synthesize_spectral_vc(
    text: str,
    profile: Dict[str, Any],
    out_path: str,
    cfg: Dict[str, Any],
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    similarity = float(cfg.get("similarity", 0.80))
    speed = float(cfg.get("speed", 1.0))
    ref_audio = profile.get("ref_audio_path") or ""
    params = profile.get("params") or {}
    gender = str(params.get("gender", "neutral")).lower()
    if ref_audio and os.path.exists(ref_audio) and gender == "neutral":
        ref_tmp, _ = load_audio_mono(ref_audio, DEFAULT_SAMPLE_RATE)
        ref_f0 = _estimate_f0_hz(ref_tmp, DEFAULT_SAMPLE_RATE)
        gender = "female" if ref_f0 >= 165.0 else "male"

    fd, raw_wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        ok = _synthesize_silero_wav(
            text,
            raw_wav,
            gender=gender,
            pitch_hint=float(params.get("pitch_semitones", 0.0)),
            progress_cb=progress_cb,
        )
        if not ok:
            if progress_cb:
                progress_cb(35, "Синтез через Edge-TTS...")
            ok = _synthesize_edge_tts_wav(text, raw_wav, gender=gender)
        if not ok:
            if progress_cb:
                progress_cb(45, "Синтез через системный SAPI...")
            ok = _synthesize_sapi_wav(text, raw_wav, gender=gender, speed=1.0)
        if ok:
            base_audio, _ = load_audio_mono(raw_wav, DEFAULT_SAMPLE_RATE)
        else:
            base_audio = _synthesize_clean_fallback(text, sr=DEFAULT_SAMPLE_RATE)

        profile_speed = float(params.get("speed", 1.0))
        final_speed = float(np.clip(speed * profile_speed, 0.7, 1.45))

        if ref_audio and os.path.exists(ref_audio):
            ref_audio_arr, _ = load_audio_mono(ref_audio, DEFAULT_SAMPLE_RATE)
            adapter_path = params.get("adapter_path") or ""
            styled = _transfer_speaker_timbre(
                base_audio,
                ref_audio_arr,
                sr=DEFAULT_SAMPLE_RATE,
                similarity=similarity,
                speed=final_speed,
                adapter_path=adapter_path if adapter_path and os.path.exists(adapter_path) else None,
                progress_cb=progress_cb,
            )
        else:
            if progress_cb:
                progress_cb(82, "Применение DSP (тон, скорость, теплота)...")
            styled = apply_voice_dsp(
                base_audio,
                sr=DEFAULT_SAMPLE_RATE,
                pitch_semitones=float(params.get("pitch_semitones", 0.0)),
                speed=final_speed,
                warmth=float(params.get("warmth", 0.0)),
            )
        if progress_cb:
            progress_cb(95, "Сохранение WAV...")
        return save_wav(out_path, styled, sr=DEFAULT_SAMPLE_RATE)
    finally:
        if os.path.exists(raw_wav):
            os.remove(raw_wav)


def synthesize_heavy(
    text: str,
    profile: Dict[str, Any],
    out_path: str,
    settings: Optional[Dict[str, Any]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    """High-quality speaker-matched synthesis (Spectral-VC HD directly)."""
    return _synthesize_spectral_vc(text, profile, out_path, settings or {}, progress_cb=progress_cb)


def synthesize_by_engine(
    engine_id: str,
    text: str,
    profile: Dict[str, Any],
    out_path: str,
    settings: Optional[Dict[str, Any]] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> str:
    """Dispatch synthesis strictly to the chosen TTS model without silent hijacking."""
    cfg = settings or {}
    if engine_id == "light":
        return synthesize_light(text, profile, out_path, cfg, progress_cb=progress_cb)

    if engine_id == "xtts_v2":
        if not is_xtts_available():
            raise RuntimeError(
                "Модель Coqui XTTS-v2 не установлена. Запустите install_heavy_models.ps1 или выберите Spectral-VC HD."
            )
        if progress_cb:
            progress_cb(40, "Синтез Coqui XTTS-v2...")
        return _synthesize_xtts(text, profile, out_path, cfg)

    if engine_id == "f5_tts":
        if not is_f5_available():
            raise RuntimeError(
                "Модель F5-TTS Flow не установлена. Запустите install_heavy_models.ps1 или выберите Spectral-VC HD."
            )
        return synthesize_f5(text, profile, out_path, cfg, progress_cb=progress_cb)

    return _synthesize_spectral_vc(text, profile, out_path, cfg, progress_cb=progress_cb)
