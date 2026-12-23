"""Compact neural timbre adapter (PyTorch Residual MLP) for per-profile fine-tuning.

Learns a residual mapping over 24-band log-magnitude STFT spectral envelopes
so that synthesized speech matches the target speaker's tonal balance.
"""

import os
import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch
import torch.nn as nn
from scipy.signal import stft


class SpectralTimbreAdapter(nn.Module):
    """Residual MLP predicting a 24-band spectral gain delta."""

    def __init__(self, n_bands: int = 24, hidden_dim: int = 64):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(n_bands, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(hidden_dim, hidden_dim),
            nn.GELU(),
            nn.Linear(hidden_dim, n_bands),
        )

    def forward(self, src_env: torch.Tensor) -> torch.Tensor:
        return src_env + 0.65 * torch.tanh(self.net(src_env))


def extract_band_envelopes(
    audio: np.ndarray, sr: int, n_fft: int = 1024, n_bands: int = 24
) -> np.ndarray:
    """Extract per-frame voiced 24-band log-magnitude spectral envelopes (shape: [T, n_bands])."""
    if audio.size < n_fft:
        audio = np.pad(audio, (0, n_fft - audio.size))
    _, _, zxx = stft(audio, fs=sr, nperseg=n_fft, noverlap=n_fft // 2)
    mag = np.abs(zxx)
    energy = np.mean(mag, axis=0)
    if mag.shape[1] > 4:
        mask_frames = energy > np.percentile(energy, 30)
        voiced = mag[:, mask_frames] if np.any(mask_frames) else mag
    else:
        voiced = mag

    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    band_edges = np.geomspace(80.0, min(10000.0, sr * 0.48), n_bands + 1)
    envs = np.zeros((voiced.shape[1], n_bands), dtype=np.float32)
    for i in range(n_bands):
        mask = (freqs >= band_edges[i]) & (freqs < band_edges[i + 1])
        if np.any(mask):
            envs[:, i] = np.log(np.mean(voiced[mask, :], axis=0) + 1e-6)
        else:
            envs[:, i] = np.log(1e-5)
    return envs


def _build_training_pairs(
    base_audio: np.ndarray, ref_audio: np.ndarray, sr: int, n_bands: int = 24
) -> Tuple[np.ndarray, np.ndarray]:
    src_frames = extract_band_envelopes(base_audio, sr, n_bands=n_bands)
    ref_frames = extract_band_envelopes(ref_audio, sr, n_bands=n_bands)

    # Frame-dependent distribution alignment (mean + per-band variance ratio)
    # so the adapter learns non-constant spectral shaping across voiced frames.
    ref_mean = np.mean(ref_frames, axis=0, keepdims=True)
    ref_std = np.std(ref_frames, axis=0, keepdims=True)
    src_mean = np.mean(src_frames, axis=0, keepdims=True)
    src_std = np.std(src_frames, axis=0, keepdims=True)

    scale = np.clip(ref_std / np.maximum(src_std, 1e-3), 0.65, 1.5)
    aligned = (src_frames - src_mean) * scale + ref_mean
    delta = np.clip(aligned - src_frames, -0.65, 0.65)
    target_frames = src_frames + delta
    return src_frames.astype(np.float32), target_frames.astype(np.float32)


def finetune_profile_adapter(
    ref_audio_path: str,
    base_audio_path: str,
    save_path: str,
    sr: int = 24000,
    epochs: int = 80,
    lr: float = 1e-2,
) -> Dict[str, object]:
    """Fine-tune a SpectralTimbreAdapter on the given speaker reference and base TTS audio."""
    from audio_utils import load_audio_mono

    t0 = time.perf_counter()
    torch.manual_seed(42)

    ref_audio, _ = load_audio_mono(ref_audio_path, target_sr=sr)
    base_audio, _ = load_audio_mono(base_audio_path, target_sr=sr)

    x_np, y_np = _build_training_pairs(base_audio, ref_audio, sr=sr, n_bands=24)
    if x_np.shape[0] < 4:
        x_np = np.repeat(x_np, 4, axis=0)
        y_np = np.repeat(y_np, 4, axis=0)

    x_t = torch.from_numpy(x_np)
    y_t = torch.from_numpy(y_np)

    # Normalize features around source mean/std for fast, stable convergence
    feat_mean = x_t.mean(dim=0, keepdim=True)
    feat_std = x_t.std(dim=0, keepdim=True).clamp_min(1e-4)
    x_norm = (x_t - feat_mean) / feat_std
    y_delta_target = (y_t - x_t).clamp(-0.65, 0.65)

    model = SpectralTimbreAdapter(n_bands=24, hidden_dim=64)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    l1_loss = nn.L1Loss()
    mse_loss = nn.MSELoss()

    history: List[float] = []
    model.train()
    for _ in range(epochs):
        optimizer.zero_grad()
        pred_env = model(x_norm)
        pred_delta = pred_env - x_norm
        loss = 0.6 * l1_loss(pred_delta, y_delta_target) + 0.4 * mse_loss(pred_delta, y_delta_target)
        loss.backward()
        optimizer.step()
        history.append(round(float(loss.item()), 5))

    model.eval()
    Path(save_path).parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "feat_mean": feat_mean,
            "feat_std": feat_std,
            "n_bands": 24,
            "hidden_dim": 64,
            "epochs": epochs,
            "initial_loss": history[0],
            "final_loss": history[-1],
        },
        save_path,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "adapter_path": str(save_path),
        "epochs": epochs,
        "frames_used": int(x_np.shape[0]),
        "initial_loss": history[0],
        "final_loss": history[-1],
        "loss_history": history,
        "elapsed_sec": elapsed,
    }


def predict_adapter_delta(adapter_path: str, src_env: np.ndarray) -> np.ndarray:
    """Predict a 24-band spectral gain delta using a fine-tuned SpectralTimbreAdapter."""
    if not adapter_path or not os.path.exists(adapter_path):
        raise FileNotFoundError(adapter_path)
    ckpt = torch.load(adapter_path, map_location="cpu", weights_only=True)
    model = SpectralTimbreAdapter(
        n_bands=int(ckpt.get("n_bands", 24)),
        hidden_dim=int(ckpt.get("hidden_dim", 64)),
    )
    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    feat_mean = ckpt["feat_mean"]
    feat_std = ckpt["feat_std"]
    x_t = torch.from_numpy(src_env.astype(np.float32)).unsqueeze(0)
    x_norm = (x_t - feat_mean) / feat_std
    with torch.no_grad():
        pred_delta = (model(x_norm) - x_norm).squeeze(0).numpy()
    return np.clip(pred_delta, -0.65, 0.65).astype(np.float32)
