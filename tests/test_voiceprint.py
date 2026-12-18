import io
import math
import struct
import wave

import pytest

from opensky import voiceprint


def _synth_wav(freqs: tuple[float, ...], duration: float = 1.2, sr: int = 16000, amp: float = 0.4) -> bytes:
    """Synthesize a deterministic multi-harmonic speech-like WAV clip."""
    n = int(sr * duration)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            # Gentle amplitude modulation mimics syllabic speech envelope.
            env = 0.65 + 0.35 * math.sin(2.0 * math.pi * 3.0 * t)
            val = sum(math.sin(2.0 * math.pi * f * t) / (idx + 1) for idx, f in enumerate(freqs))
            sample = max(-1.0, min(1.0, val * amp * env / max(len(freqs), 1)))
            frames.extend(struct.pack("<h", int(sample * 32767)))
        w.writeframes(bytes(frames))
    return buf.getvalue()


def test_enroll_verify_and_clear_voiceprint(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))

    assert not voiceprint.is_enrolled()
    assert voiceprint.status()["sample_count"] == 0

    owner_sample_1 = _synth_wav((180.0, 540.0, 1260.0, 2340.0))
    owner_sample_2 = _synth_wav((185.0, 555.0, 1280.0, 2360.0), amp=0.25)
    other_speaker = _synth_wav((420.0, 1680.0, 3360.0, 5100.0))

    res1 = voiceprint.enroll_wav(owner_sample_1)
    assert res1["enrolled"] is True
    assert res1["sample_count"] == 1
    assert voiceprint.profile_path().is_file()

    res2 = voiceprint.enroll_wav(owner_sample_2)
    assert res2["sample_count"] == 2

    matched_owner, score_owner = voiceprint.verify_wav(owner_sample_2, threshold=0.65)
    matched_other, score_other = voiceprint.verify_wav(other_speaker, threshold=0.65)
    assert matched_owner is True
    assert score_owner > score_other
    assert matched_other is False

    assert voiceprint.clear_profile() is True
    assert not voiceprint.is_enrolled()
    assert voiceprint.clear_profile() is False


def test_silent_or_short_audio_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))
    silent = _synth_wav((200.0,), duration=1.0, amp=0.0)
    short = _synth_wav((200.0,), duration=0.1, amp=0.4)

    with pytest.raises(ValueError):
        voiceprint.enroll_wav(silent)
    with pytest.raises(ValueError):
        voiceprint.enroll_wav(short)
