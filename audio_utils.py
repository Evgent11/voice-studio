import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf
from scipy.signal import butter, lfilter, resample_poly

from config import DEFAULT_SAMPLE_RATE, WHISPER_MODEL_SIZE

_whisper_model = None
_whisper_lock = threading.Lock()


def _get_whisper():
    global _whisper_model
    if _whisper_model is None:
        with _whisper_lock:
            if _whisper_model is None:
                from faster_whisper import WhisperModel

                _whisper_model = WhisperModel(
                    WHISPER_MODEL_SIZE, device="cpu", compute_type="int8"
                )
    return _whisper_model


def _decode_with_pyav(path: str) -> Tuple[np.ndarray, int]:
    import av

    container = av.open(path)
    stream = next((s for s in container.streams if s.type == "audio"), None)
    if stream is None:
        raise ValueError(f"В файле {path} не найдена аудиодорожка")
    resampler = av.audio.resampler.AudioResampler(
        format="flt", layout="mono", rate=DEFAULT_SAMPLE_RATE
    )
    chunks: List[np.ndarray] = []
    for frame in container.decode(stream):
        resampled = resampler.resample(frame)
        if not isinstance(resampled, list):
            resampled = [resampled]
        for rf in resampled:
            arr = rf.to_ndarray().reshape(-1).astype(np.float32)
            if arr.size:
                chunks.append(arr)
    container.close()
    if not chunks:
        return np.zeros(0, dtype=np.float32), DEFAULT_SAMPLE_RATE
    return np.concatenate(chunks), DEFAULT_SAMPLE_RATE


def _decode_with_ffmpeg(path: str, target_sr: int) -> Tuple[np.ndarray, int]:
    fd, tmp_wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                path,
                "-ac",
                "1",
                "-ar",
                str(target_sr),
                tmp_wav,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        data, sr = sf.read(tmp_wav, dtype="float32", always_2d=False)
        return np.asarray(data, dtype=np.float32), int(sr)
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)


def _resample(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    if orig_sr == target_sr or audio.size == 0:
        return audio.astype(np.float32)
    gcd = int(np.gcd(orig_sr, target_sr))
    up = target_sr // gcd
    down = orig_sr // gcd
    return resample_poly(audio, up, down).astype(np.float32)


def load_audio_mono(
    path: str | Path, target_sr: int = DEFAULT_SAMPLE_RATE
) -> Tuple[np.ndarray, int]:
    """Load audio from wav/mp3/webm/ogg/m4a as mono float32 at target_sr."""
    p = str(path)
    try:
        data, sr = sf.read(p, dtype="float32", always_2d=True)
        mono = data.mean(axis=1).astype(np.float32)
        return _resample(mono, int(sr), target_sr), target_sr
    except Exception:
        try:
            mono, sr = _decode_with_pyav(p)
            return _resample(mono, sr, target_sr), target_sr
        except Exception:
            mono, sr = _decode_with_ffmpeg(p, target_sr)
            return _resample(mono, sr, target_sr), target_sr


def normalize_audio(audio: np.ndarray, peak: float = 0.92) -> np.ndarray:
    if audio.size == 0:
        return audio
    audio = np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0).astype(np.float32)
    # Remove DC offset (prevents constant bias from SAPI/other backends)
    audio = audio - float(np.mean(audio))
    max_val = float(np.max(np.abs(audio)))
    if max_val > 1e-6:
        audio = audio * (peak / max_val)
    return np.clip(audio, -1.0, 1.0).astype(np.float32)


def trim_silence(
    audio: np.ndarray, sr: int = DEFAULT_SAMPLE_RATE, threshold: float = 0.012
) -> np.ndarray:
    if audio.size == 0:
        return audio
    idx = np.where(np.abs(audio) > threshold)[0]
    if idx.size == 0:
        return audio
    pad = int(0.08 * sr)
    start = max(0, int(idx[0]) - pad)
    end = min(audio.size, int(idx[-1]) + pad)
    return audio[start:end]


def save_wav(
    path: str | Path, audio: np.ndarray, sr: int = DEFAULT_SAMPLE_RATE
) -> str:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = normalize_audio(np.asarray(audio, dtype=np.float32))
    sf.write(str(p), clean, sr, subtype="PCM_16")
    return str(p)


def get_duration(path: str | Path) -> float:
    try:
        info = sf.info(str(path))
        return round(float(info.duration), 2)
    except Exception:
        audio, sr = load_audio_mono(path)
        return round(float(audio.size) / float(sr), 2) if sr else 0.0


def transcribe_audio(path: str | Path, language: Optional[str] = None) -> str:
    model = _get_whisper()
    kwargs: Dict[str, Any] = {"beam_size": 3}
    if language and language != "auto":
        kwargs["language"] = language
    segments, _ = model.transcribe(str(path), **kwargs)
    return " ".join(s.text.strip() for s in segments if s.text.strip())


def transcribe_segments(
    path: str | Path, language: Optional[str] = None
) -> List[Dict[str, Any]]:
    model = _get_whisper()
    kwargs: Dict[str, Any] = {"beam_size": 3}
    if language and language != "auto":
        kwargs["language"] = language
    segments, _ = model.transcribe(str(path), **kwargs)
    out: List[Dict[str, Any]] = []
    for s in segments:
        txt = s.text.strip()
        if txt:
            out.append(
                {
                    "start": float(s.start),
                    "end": float(s.end),
                    "text": txt,
                }
            )
    return out


def _ola_time_stretch(audio: np.ndarray, rate: float, sr: int) -> np.ndarray:
    """Simple phase-preserving WSOLA-like overlap-add time stretch."""
    if abs(rate - 1.0) < 1e-3 or audio.size < 2048:
        return audio
    win_len = int(0.032 * sr)
    if win_len % 2 != 0:
        win_len += 1
    hop_out = win_len // 2
    hop_in = max(1, int(round(hop_out * rate)))
    window = np.hanning(win_len).astype(np.float32)

    n_frames = max(1, (audio.size - win_len) // hop_in + 1)
    out_len = (n_frames - 1) * hop_out + win_len
    out = np.zeros(out_len, dtype=np.float32)
    norm = np.zeros(out_len, dtype=np.float32)

    for i in range(n_frames):
        in_pos = i * hop_in
        out_pos = i * hop_out
        if in_pos + win_len > audio.size:
            break
        frame = audio[in_pos : in_pos + win_len] * window
        out[out_pos : out_pos + win_len] += frame
        norm[out_pos : out_pos + win_len] += window

    valid = norm > 1e-4
    out[valid] /= norm[valid]
    return out


def apply_voice_dsp(
    audio: np.ndarray,
    sr: int = DEFAULT_SAMPLE_RATE,
    pitch_semitones: float = 0.0,
    speed: float = 1.0,
    warmth: float = 0.0,
) -> np.ndarray:
    """Apply pitch shifting, speed scaling, and warmth/brightness EQ."""
    if audio.size == 0:
        return audio
    y = audio.astype(np.float32)

    # 1. Pitch shift via time-stretch + resample so duration stays governed by speed
    if abs(pitch_semitones) > 0.05:
        pitch_factor = float(2.0 ** (pitch_semitones / 12.0))
        stretched = _ola_time_stretch(y, 1.0 / pitch_factor, sr)
        target_len = max(1, int(round(stretched.size / pitch_factor)))
        x_old = np.linspace(0.0, 1.0, num=stretched.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        y = np.interp(x_new, x_old, stretched).astype(np.float32)

    # 2. Speed adjustment
    speed = float(np.clip(speed, 0.65, 1.5))
    if abs(speed - 1.0) > 0.02:
        y = _ola_time_stretch(y, speed, sr)

    # 3. Spectral warmth/brightness tilt (-1 = crisp/bright, +1 = warm/deep)
    warmth = float(np.clip(warmth, -1.0, 1.0))
    if abs(warmth) > 0.05 and sr > 4000:
        if warmth > 0:
            # Boost low-mid body and soften harsh highs
            b, a = butter(2, min(0.45, 2400.0 / (sr * 0.5)), btype="low")
            low = lfilter(b, a, y).astype(np.float32)
            y = (1.0 - 0.35 * warmth) * y + (0.45 * warmth) * low
        else:
            # Airy / bright presence
            b, a = butter(2, min(0.45, 1800.0 / (sr * 0.5)), btype="high")
            high = lfilter(b, a, y).astype(np.float32)
            y = y + (0.35 * abs(warmth)) * high

    return normalize_audio(y)


def _patch_torchaudio() -> None:
    """Bypass broken torchcodec backend in torchaudio >=2.10 on Windows without FFmpeg DLLs."""
    try:
        import torch
        import torchaudio
    except Exception:
        return

    if getattr(torchaudio, "_voxlab_patched", False):
        return

    def _safe_load(
        uri,
        frame_offset: int = 0,
        num_frames: int = -1,
        normalize: bool = True,
        channels_first: bool = True,
        format=None,
        buffer_size: int = 4096,
        backend=None,
    ):
        try:
            data, sr = sf.read(str(uri), dtype="float32", always_2d=True)
        except Exception:
            mono, sr = load_audio_mono(str(uri), target_sr=DEFAULT_SAMPLE_RATE)
            data = mono[:, None]

        if frame_offset > 0:
            data = data[frame_offset:]
        if num_frames > 0:
            data = data[:num_frames]

        tensor = torch.from_numpy(np.ascontiguousarray(data))
        if channels_first:
            tensor = tensor.t()
        return tensor, int(sr)

    def _safe_save(
        uri,
        src,
        sample_rate: int,
        channels_first: bool = True,
        format=None,
        encoding=None,
        bits_per_sample=None,
        buffer_size: int = 4096,
        backend=None,
        compression=None,
    ):
        arr = src.detach().cpu().numpy()
        if arr.ndim == 2 and channels_first:
            arr = arr.T
        sf.write(str(uri), arr, int(sample_rate))

    torchaudio.load = _safe_load
    torchaudio.save = _safe_save
    torchaudio._voxlab_patched = True


_patch_torchaudio()
