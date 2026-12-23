import os
import tempfile
from typing import Any, Dict, List, Optional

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
) -> Dict[str, Any]:
    """Re-voice an existing audio recording using the selected voice profile."""
    cfg = settings or {}
    sr = DEFAULT_SAMPLE_RATE
    src_audio, _ = load_audio_mono(source_audio_path, target_sr=sr)
    total_samples = src_audio.size

    if mode == "timbre_dsp":
        target_dsp = _estimate_profile_dsp(profile)
        # Estimate source spectral tilt to shift relative timbre toward target profile
        src_spec = np.abs(np.fft.rfft(src_audio[: min(src_audio.size, sr * 3)]))
        src_freqs = np.fft.rfftfreq(min(src_audio.size, sr * 3), d=1.0 / sr)
        src_centroid = float((src_freqs * src_spec).sum() / (src_spec.sum() + 1e-8))
        src_pitch_offset = float(np.clip((src_centroid - 1650.0) / 220.0, -4.0, 4.0))
        delta_pitch = float(
            np.clip(target_dsp["pitch_semitones"] - src_pitch_offset, -7.0, 7.0)
        )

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
    segments = transcribe_segments(source_audio_path, language=lang)
    if not segments:
        raise ValueError(
            "На исходной записи не удалось распознать речь. Попробуйте режим «Прямая замена тембра»."
        )

    timeline = np.zeros(max(total_samples, sr), dtype=np.float32)
    transcript_parts: List[str] = []
    cursor = 0

    for seg in segments:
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
