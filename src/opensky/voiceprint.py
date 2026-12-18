"""Local acoustic voiceprint enrollment and speaker verification.

Runs 100% offline using pure NumPy (already installed with `opensky[voice]`):
- Extracts a 48-dimensional L2-normalized speaker embedding (20 MFCC means + 20 MFCC stds +
  8 spectral/dynamic statistics over voiced frames only, skipping c0 for volume invariance).
- Stores only compact numerical vectors in `~/.opensky/voiceprint.json` (never raw audio).
- Supports multi-sample enrollment (3-5 short utterances recommended) and cosine verification.
"""

from __future__ import annotations

import io
import json
import math
import time
import wave
from pathlib import Path
from typing import Any

from opensky.config import config_dir

SAMPLE_RATE = 16000
MAX_SAMPLES = 10
MIN_VOICED_FRAMES = 18  # ~0.2s of active speech
DEFAULT_THRESHOLD = 0.65
N_MELS = 24
N_MFCC = 20  # c1..c20 (c0 energy omitted for volume invariance)


def profile_path() -> Path:
    return config_dir() / "voiceprint.json"


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * math.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel: float) -> float:
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _mel_filterbank(n_fft: int, sr: int, n_mels: int = N_MELS, fmin: float = 80.0, fmax: float = 7600.0):
    import numpy as np

    fmax = min(fmax, sr / 2.0)
    mels = np.linspace(_hz_to_mel(fmin), _hz_to_mel(fmax), n_mels + 2)
    hz = np.array([_mel_to_hz(float(m)) for m in mels], dtype=np.float32)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for i in range(1, n_mels + 1):
        left, center, right = bins[i - 1], bins[i], bins[i + 1]
        if center <= left:
            center = left + 1
        if right <= center:
            right = center + 1
        for k in range(left, min(center, fb.shape[1])):
            fb[i - 1, k] = (k - left) / (center - left)
        for k in range(center, min(right, fb.shape[1])):
            fb[i - 1, k] = (right - k) / (right - center)
    return fb


def _dct_matrix(n_mfcc: int, n_mels: int):
    import numpy as np

    n = np.arange(n_mels, dtype=np.float32)
    k = np.arange(1, n_mfcc + 1, dtype=np.float32)[:, None]  # skip k=0
    return np.cos(math.pi * k * (2.0 * n + 1.0) / (2.0 * n_mels)) * math.sqrt(2.0 / n_mels)


def _read_wav(wav: bytes) -> tuple[int, Any]:
    import numpy as np

    with wave.open(io.BytesIO(wav), "rb") as w:
        sr = w.getframerate() or SAMPLE_RATE
        channels = w.getnchannels() or 1
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return sr, pcm


def extract_embedding(wav: bytes) -> tuple[list[float], float]:
    """Extract an L2-normalized speaker voiceprint vector and voiced duration (seconds) from WAV bytes."""
    import numpy as np

    sr, pcm = _read_wav(wav)
    duration = float(pcm.size) / float(sr) if sr > 0 else 0.0
    if pcm.size < int(sr * 0.35):
        raise ValueError("Recording is too short; please speak for at least 1 second")

    peak = float(np.max(np.abs(pcm)))
    if peak < 0.005:
        raise ValueError("No speech detected; please speak clearly into the microphone")
    pcm = pcm / peak

    # Pre-emphasis enhances higher-frequency vocal tract formants.
    emphasized = np.append(pcm[0], pcm[1:] - 0.97 * pcm[:-1]).astype(np.float32)

    frame_len = max(256, int(sr * 0.025))
    hop = max(128, int(sr * 0.010))
    n_fft = 1 << (frame_len - 1).bit_length()
    if emphasized.size < frame_len:
        raise ValueError("Recording is too short")

    num_frames = 1 + (emphasized.size - frame_len) // hop
    indices = np.arange(frame_len)[None, :] + (np.arange(num_frames) * hop)[:, None]
    frames = emphasized[indices]

    # Simple energy VAD: keep only voiced frames above adaptive floor.
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    threshold = max(0.03, float(np.percentile(rms, 75)) * 0.25)
    voiced = frames[rms >= threshold]
    if voiced.shape[0] < MIN_VOICED_FRAMES:
        raise ValueError("Not enough clear speech detected; please speak a short phrase")

    window = np.hamming(frame_len).astype(np.float32)
    spec = np.fft.rfft(voiced * window[None, :], n=n_fft, axis=1)
    mag = np.abs(spec) + 1e-8
    power = (mag * mag) / float(n_fft)

    fb = _mel_filterbank(n_fft, sr, N_MELS)
    mel_energy = np.dot(power, fb.T) + 1e-10
    log_mel = np.log(mel_energy)
    dct = _dct_matrix(N_MFCC, N_MELS)
    mfcc = np.dot(log_mel, dct.T)  # (T, 20)

    # Spectral shape & dynamic features (8 dims)
    freqs = np.linspace(0.0, sr / 2.0, mag.shape[1], dtype=np.float32)
    mag_sum = np.sum(mag, axis=1) + 1e-8
    centroid = np.sum(mag * freqs[None, :], axis=1) / mag_sum / (sr / 2.0)
    spread = np.sqrt(np.sum(mag * ((freqs[None, :] / (sr / 2.0) - centroid[:, None]) ** 2), axis=1) / mag_sum + 1e-10)
    geo_mean = np.exp(np.mean(np.log(mag), axis=1))
    flatness = geo_mean / (np.mean(mag, axis=1) + 1e-8)
    delta_mfcc = np.diff(mfcc, axis=0)
    delta_norm = np.linalg.norm(delta_mfcc, axis=1) if delta_mfcc.size else np.zeros(1, dtype=np.float32)

    extras = np.array(
        [
            float(np.mean(centroid)),
            float(np.std(centroid)),
            float(np.mean(spread)),
            float(np.std(spread)),
            float(np.mean(flatness)),
            float(np.std(flatness)),
            float(np.mean(delta_norm)),
            float(np.std(delta_norm)),
        ],
        dtype=np.float32,
    )

    vec = np.concatenate([np.mean(mfcc, axis=0), np.std(mfcc, axis=0), extras]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-8:
        raise ValueError("Could not extract a valid voiceprint from the recording")
    vec = vec / norm
    return [round(float(x), 6) for x in vec], round(duration, 2)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-8 or nb <= 1e-8:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _compute_centroid(vectors: list[list[float]]) -> list[float]:
    if not vectors:
        return []
    dim = len(vectors[0])
    mean = [sum(v[i] for v in vectors) / len(vectors) for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in mean))
    if norm <= 1e-8:
        return [0.0] * dim
    return [round(x / norm, 6) for x in mean]


def load_profile(path: Path | None = None) -> dict[str, Any]:
    target = path or profile_path()
    if not target.is_file():
        return {"version": 1, "samples": [], "centroid": []}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("samples"), list):
            return data
    except Exception:
        pass
    return {"version": 1, "samples": [], "centroid": []}


def save_profile(profile: dict[str, Any], path: Path | None = None) -> Path:
    target = path or profile_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    return target


def is_enrolled(path: Path | None = None) -> bool:
    prof = load_profile(path)
    return bool(prof.get("samples")) and bool(prof.get("centroid"))


def status(path: Path | None = None) -> dict[str, Any]:
    target = path or profile_path()
    prof = load_profile(target)
    samples = prof.get("samples") or []
    return {
        "enrolled": bool(samples) and bool(prof.get("centroid")),
        "sample_count": len(samples),
        "max_samples": MAX_SAMPLES,
        "path": str(target),
    }


def enroll_wav(wav: bytes, path: Path | None = None) -> dict[str, Any]:
    """Extract voiceprint from WAV audio and append it to the local profile."""
    vec, duration = extract_embedding(wav)
    prof = load_profile(path)
    samples = list(prof.get("samples") or [])
    samples.append({"vector": vec, "created_at": round(time.time(), 2), "duration": duration})
    if len(samples) > MAX_SAMPLES:
        samples = samples[-MAX_SAMPLES:]
    vectors = [s["vector"] for s in samples if isinstance(s.get("vector"), list)]
    prof = {
        "version": 1,
        "samples": samples,
        "centroid": _compute_centroid(vectors),
    }
    saved_path = save_profile(prof, path)
    return {
        "enrolled": True,
        "sample_count": len(samples),
        "max_samples": MAX_SAMPLES,
        "duration": duration,
        "path": str(saved_path),
    }


def clear_profile(path: Path | None = None) -> bool:
    target = path or profile_path()
    if target.is_file():
        target.unlink(missing_ok=True)
        return True
    return False


def verify_wav(wav: bytes, threshold: float = DEFAULT_THRESHOLD, path: Path | None = None) -> tuple[bool, float]:
    """Return (matched, similarity_score) against the locally saved voiceprint profile."""
    prof = load_profile(path)
    centroid = prof.get("centroid") or []
    samples = [s["vector"] for s in (prof.get("samples") or []) if isinstance(s.get("vector"), list)]
    if not centroid or not samples:
        return True, 1.0
    try:
        vec, _ = extract_embedding(wav)
    except ValueError:
        return False, 0.0
    centroid_sim = cosine_similarity(vec, centroid)
    best_sample = max(cosine_similarity(vec, s) for s in samples)
    score = 0.6 * centroid_sim + 0.4 * best_sample
    return score >= threshold, round(score, 4)
