import os
import tempfile
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from audio_utils import (
    apply_voice_dsp,
    load_audio_mono,
    save_wav,
    transcribe_segments,
)
from config import DEFAULT_SAMPLE_RATE
from engines.heavy_engine import synthesize_by_engine
from engines.light_engine import _estimate_profile_dsp


def _synthesize_segment(
    text: str,
    profile: Dict[str, Any],
    engine_id: str,
    out_path: str,
    settings: Dict[str, Any],
) -> str:
    return synthesize_by_engine(engine_id, text, profile, out_path, settings)


def replace_voice(
    source_audio_path: str,
    profile: Dict[str, Any],
    engine_id: str,
    mode: str,
    settings: Optional[Dict[str, Any]],
    out_path: str,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Dict[str, Any]:
    """Re-voice an existing audio recording using the selected voice profile."""
    cfg = settings or {}
    sr = DEFAULT_SAMPLE_RATE
    if progress_cb:
        progress_cb(8, "Загрузка исходной аудиозаписи...")
    src_audio, _ = load_audio_mono(source_audio_path, target_sr=sr)
    total_samples = src_audio.size

    if mode == "timbre_dsp":
        if progress_cb:
            progress_cb(40, "Оценка частоты основного тона F0...")
        from engines.heavy_engine import _estimate_f0_hz

        target_dsp = _estimate_profile_dsp(profile)
        ref_audio_path = profile.get("ref_audio_path") or ""
        if ref_audio_path and os.path.exists(ref_audio_path):
            ref_audio, _ = load_audio_mono(ref_audio_path, target_sr=sr)
            src_f0 = _estimate_f0_hz(src_audio, sr)
            ref_f0 = _estimate_f0_hz(ref_audio, sr)
            ratio = float(np.clip(ref_f0 / max(src_f0, 60.0), 0.70, 1.42))
            delta_pitch = float(np.clip(12.0 * np.log2(ratio), -6.0, 6.0))
        else:
            delta_pitch = float(np.clip(target_dsp["pitch_semitones"], -6.0, 6.0))

        if progress_cb:
            progress_cb(72, "Преобразование тембра (WSOLA)...")
        converted = apply_voice_dsp(
            src_audio,
            sr=sr,
            pitch_semitones=delta_pitch,
            speed=float(cfg.get("speed", 1.0)),
            warmth=float(target_dsp["warmth"]),
        )
        save_wav(out_path, converted, sr=sr)
        return {
            "audio_path": out_path,
            "transcript": "(Прямая конвертация тембра без пересинтеза текста)",
            "segments_count": 1,
        }

    # Default mode: ASR -> TTS with timeline alignment
    lang = cfg.get("language")
    if progress_cb:
        progress_cb(18, "Распознавание сегментов (Whisper)...")
    segments = transcribe_segments(source_audio_path, language=lang)
    if not segments:
        raise ValueError(
            "На исходной записи не удалось распознать речь. Попробуйте режим «Прямая замена тембра»."
        )

    timeline = np.zeros(max(total_samples, sr), dtype=np.float32)
    transcript_parts: List[str] = []
    cursor = 0
    total_seg = max(1, len(segments))

    for idx, seg in enumerate(segments):
        if progress_cb:
            pct = 32 + int((idx / total_seg) * 58)
            progress_cb(pct, f"Переозвучка сегмента {idx + 1}/{total_seg}...")
        transcript_parts.append(seg["text"])
        start_sample = max(cursor, int(round(seg["start"] * sr)))
        fd, seg_wav = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            _synthesize_segment(seg["text"], profile, engine_id, seg_wav, cfg)
            seg_audio, _ = load_audio_mono(seg_wav, target_sr=sr)
        finally:
            if os.path.exists(seg_wav):
                os.remove(seg_wav)

        end_sample = start_sample + seg_audio.size
        if end_sample > timeline.size:
            padded = np.zeros(end_sample + int(0.2 * sr), dtype=np.float32)
            padded[: timeline.size] = timeline
            timeline = padded
        timeline[start_sample:end_sample] = seg_audio
        cursor = end_sample + int(0.04 * sr)

    if progress_cb:
        progress_cb(94, "Сборка таймлайна и сохранение WAV...")
    # Trim trailing silence
    nz = np.where(np.abs(timeline) > 0.005)[0]
    if nz.size > 0:
        timeline = timeline[: min(timeline.size, int(nz[-1]) + int(0.15 * sr))]

    save_wav(out_path, timeline, sr=sr)
    return {
        "audio_path": out_path,
        "transcript": " ".join(transcript_parts),
        "segments_count": len(segments),
    }
