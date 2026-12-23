import importlib.util
import threading
from typing import Any, Dict, Optional

import numpy as np

from audio_utils import load_audio_mono, save_wav
from config import DEFAULT_SAMPLE_RATE
from engines.light_engine import design_voice_sample

_parler_model = None
_parler_tokenizer = None
_parler_lock = threading.Lock()


def is_parler_available() -> bool:
    return importlib.util.find_spec("parler_tts") is not None


def _build_parler_description(prompt: str, params: Dict[str, Any]) -> str:
    gender = str(params.get("gender", "neutral")).lower()
    pitch = float(params.get("pitch_semitones", 0.0))
    speed = float(params.get("speed", 1.0))
    warmth = float(params.get("warmth", 0.0))

    voice_word = "A female speaker" if gender == "female" else (
        "A male speaker" if gender == "male" else "A speaker"
    )
    pitch_word = "deep low-pitched" if pitch <= -1.5 else (
        "high-pitched bright" if pitch >= 1.5 else "moderate-pitched"
    )
    pace_word = "slow measured" if speed <= 0.92 else (
        "fast energetic" if speed >= 1.1 else "steady natural"
    )
    tone_word = "warm smooth" if warmth >= 0.2 else (
        "crisp clear" if warmth <= -0.2 else "balanced expressive"
    )
    return (
        f"{voice_word} with a {pitch_word}, {tone_word} voice speaks at a {pace_word} pace "
        f"in a clean studio recording with very close, clear audio. Style hint: {prompt}"
    )


def generate_designed_voice(
    prompt: str,
    params: Dict[str, Any],
    out_path: str,
    preview_text: Optional[str] = None,
    engine: str = "parametric",
) -> str:
    """Dedicated Voice Design synthesis.

    Uses Parler-TTS ONLY when engine == 'parler_tts'; defaults to fast local parametric F0/formant.
    """
    sample_text = (
        preview_text
        or "Здравствуйте! Это образец нового персонализированного голоса, созданного по описанию."
    )

    if engine == "parler_tts" and is_parler_available():
        global _parler_model, _parler_tokenizer
        import torch
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer

        if _parler_model is None or _parler_tokenizer is None:
            with _parler_lock:
                if _parler_model is None or _parler_tokenizer is None:
                    model_id = "parler-tts/parler-tts-mini-v1"
                    _parler_model = ParlerTTSForConditionalGeneration.from_pretrained(model_id).to("cpu")
                    _parler_tokenizer = AutoTokenizer.from_pretrained(model_id)

        desc = _build_parler_description(prompt, params)
        input_ids = _parler_tokenizer(desc, return_tensors="pt").input_ids
        prompt_input_ids = _parler_tokenizer(sample_text, return_tensors="pt").input_ids
        with torch.no_grad():
            generation = _parler_model.generate(
                input_ids=input_ids, prompt_input_ids=prompt_input_ids
            )
        audio_arr = generation.cpu().numpy().squeeze().astype(np.float32)
        sr = int(_parler_model.config.sampling_rate)
        save_wav(out_path, audio_arr, sr=sr)
        if sr != DEFAULT_SAMPLE_RATE:
            resampled, _ = load_audio_mono(out_path, target_sr=DEFAULT_SAMPLE_RATE)
            save_wav(out_path, resampled, sr=DEFAULT_SAMPLE_RATE)
        return out_path

    return design_voice_sample(prompt, params, out_path, preview_text=sample_text)
