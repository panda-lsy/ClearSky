"""Voice input: record from the microphone, stop when the speaker goes quiet, transcribe.

Transcription runs on this PC with Parakeet (parakeet.py), or with Whisper (faster-whisper,
base.en) until Parakeet is fetched: about 0.55 s for a short command on a laptop CPU, measured. It starts while the speaker is
still pausing, so most of that time is gone by the moment the sentence ends. Without it, a speech-to-text API.
Needs the optional extra: pip install "opensky[voice]".
"""

from __future__ import annotations

import importlib.util
import io
import logging
import os
import threading
import time
import wave
from typing import Callable

SAMPLE_RATE = 16000
SPEECH_LEVEL = 0.02  # RMS of a chunk, 0..1: never call anything quieter speech
QUIET_LEVEL = 0.012
SPEECH_OVER_NOISE = 2.5  # speech is this many times louder than the room
QUIET_OVER_NOISE = 1.6  # and quiet is anything this close to the room's own noise
QUIET_SECONDS = 0.85  # default quiet after speech ends a sentence
SENTENCE_QUIET_SECONDS = 1.35  # patient end-of-sentence pause so natural mid-sentence breaths are not cut off
EARLY_SECONDS = 0.3  # this much quiet is a pause: start transcribing in case the sentence is over
BARGE_IN_LEVEL = 0.055  # sustained level above echo to interrupt TTS and start listening
BARGE_IN_FRAMES = 3  # ~150 ms of sustained speech to avoid triggering on clicks
MAX_SECONDS = 20.0
LOCAL_MODEL = "base.en"  # tiny.en heard "Open Chrome" as "Open Curl"; base.en got it, measured


# Held while ClearSky talks. Restarting the sound system under an open stream crashes the process.
PLAYING = threading.Lock()
REFRESH_COOLDOWN = 4.0  # recover promptly after Bluetooth headset disconnect/reconnect
_last_init_error: str | None = None


def packages_installed() -> bool:
    """True when numpy and sounddevice are installed (distinct from PortAudio driver init failures)."""
    return (
        importlib.util.find_spec("numpy") is not None
        and importlib.util.find_spec("sounddevice") is not None
    )


def last_init_error() -> str | None:
    return _last_init_error


def available() -> bool:
    global _last_init_error
    try:
        import numpy  # noqa: F401
        import sounddevice  # noqa: F401

        _last_init_error = None
        return True
    except ImportError:
        _last_init_error = None
        return False
    except Exception as exc:
        _last_init_error = str(exc) or exc.__class__.__name__
        logging.getLogger(__name__).warning("voice runtime initialization failed", exc_info=True)
        return False


class SilenceDetector:
    """Says when the speaker pauses ("pause"), speaks again ("resume") and has finished ("done").

    A sentence ends with speech, then QUIET_SECONDS of quiet; a pause is the first EARLY_SECONDS of it.

    Loud and quiet are judged against the room's own noise, tracked as it goes,
    so a fan or traffic does not keep a sentence open until the time limit.
    """

    def __init__(self, quiet_seconds: float = QUIET_SECONDS) -> None:
        self.quiet_seconds = quiet_seconds
        self.noise: float | None = None
        self.heard = False
        self.paused = False
        self.quiet_since: float | None = None

    def feed(self, level: float, now: float) -> str | None:
        if self.noise is None:  # capped, in case the first sound is already the user talking
            self.noise = min(level, QUIET_LEVEL)
        speech = max(SPEECH_LEVEL, self.noise * SPEECH_OVER_NOISE)
        quiet = max(QUIET_LEVEL, self.noise * QUIET_OVER_NOISE)
        if level < speech:  # learn the room from everything that is not speech
            rate = 0.3 if level < self.noise else 0.02
            self.noise += (level - self.noise) * rate
        if level > speech:
            resumed = self.paused
            self.heard, self.paused, self.quiet_since = True, False, None
            return "resume" if resumed else None
        if self.heard and level < quiet:
            self.quiet_since = self.quiet_since if self.quiet_since is not None else now
            if now - self.quiet_since >= self.quiet_seconds:
                self.heard, self.paused, self.quiet_since = False, False, None  # ready for the next sentence
                return "done"
            if not self.paused and now - self.quiet_since >= EARLY_SECONDS:
                self.paused = True
                return "pause"
        return None

    def forget(self) -> None:
        """Drop the sentence under way; what the room sounds like still holds."""
        self.heard, self.paused, self.quiet_since = False, False, None


_HOSTAPI_RANK = {
    "windows wasapi": 0,
    "core audio": 0,
    "alsa": 0,
    "pipewire": 0,
    "pulse": 0,
    "windows directsound": 1,
    "mme": 2,
}
_SKIP_EXACT_MICS = {
    "microsoft sound mapper - input",
    "microsoft 声音映射器 - input",
    "primary sound capture driver",
    "主声音捕获驱动程序",
    "input ()",
}
_SKIP_MIC_FRAGMENTS = (
    "output with hap",
    "stereo mix",
    "立体声混音",
    "steam streaming speakers",
)


def _is_noise_device(name: str, api: str) -> bool:
    low = name.strip().lower()
    if not low or low in _SKIP_EXACT_MICS:
        return True
    if api.strip().lower() == "windows wdm-ks":
        return True
    return any(frag in low for frag in _SKIP_MIC_FRAGMENTS)


def input_devices(*, compact: bool = False, refresh: bool = False) -> list[str]:
    """Names of the microphones sounddevice can open, each once, in system order.

    The same microphone can appear once per host API (MME and WASAPI on
    Windows, say) under one bare name, and sounddevice refuses a bare name
    that matches several devices. Those entries are qualified with their
    host API ("USB headset, MME"), the form sounddevice resolves uniquely;
    a name only one device carries stays bare.

    When compact=True (used by Settings UI), hides redundant Windows WDM-KS
    kernel endpoints, virtual mappers, and duplicate host API entries for the
    same physical microphone (preferring WASAPI > DirectSound > MME).
    """
    if refresh:
        import json
        import subprocess
        import sys

        try:
            res = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    f"import json; from opensky.voice import input_devices; print(json.dumps(input_devices(compact={bool(compact)!r})))",
                ],
                capture_output=True,
                text=True,
                timeout=8,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = json.loads(res.stdout.strip().splitlines()[-1])
                if isinstance(parsed, list):
                    return [str(item) for item in parsed]
        except Exception:
            pass

    import sounddevice as sd

    devices = [(str(d.get("name") or "").strip(), d.get("hostapi"))
               for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]
    devices = [(name, hostapi) for name, hostapi in devices if name]
    counts: dict[str, int] = {}
    for name, _ in devices:
        counts[name] = counts.get(name, 0) + 1
    hostapis: list = []
    if compact or any(count > 1 for count in counts.values()):
        try:
            hostapis = list(sd.query_hostapis())
        except Exception:
            hostapis = []  # no way to tell them apart: keep the bare name once

    def api_name(hostapi) -> str:
        if isinstance(hostapi, int) and 0 <= hostapi < len(hostapis):
            return str(hostapis[hostapi].get("name") or "").strip()
        return ""

    def qualified(raw_name: str, api: str) -> str:
        if counts[raw_name] > 1 and api:
            return f"{raw_name}, {api}"
        return raw_name

    if not compact:
        names: list[str] = []
        for raw_name, hostapi in devices:
            q = qualified(raw_name, api_name(hostapi))
            if q not in names:
                names.append(q)
        return names

    candidates: list[tuple[int, str, str, str]] = []
    for raw_name, hostapi in devices:
        api = api_name(hostapi)
        if _is_noise_device(raw_name, api):
            continue
        rank = _HOSTAPI_RANK.get(api.lower(), 3)
        candidates.append((rank, raw_name, api, qualified(raw_name, api)))

    if not candidates:
        return input_devices(compact=False)

    # Prefer higher-priority host APIs (WASAPI > DirectSound > MME) and collapse
    # exact duplicates as well as 31-char MME-truncated prefixes of longer names.
    candidates.sort(key=lambda item: item[0])
    chosen_raws: list[str] = []
    chosen_names: list[str] = []
    for _, raw_name, _, q in candidates:
        norm = " ".join(raw_name.split()).lower()
        is_dup = any(
            norm == existing
            or (len(norm) >= 24 and existing.startswith(norm))
            or (len(existing) >= 24 and norm.startswith(existing))
            for existing in chosen_raws
        )
        if is_dup or q in chosen_names:
            continue
        chosen_raws.append(norm)
        chosen_names.append(q)
    return chosen_names


class Recorder:
    def __init__(self, microphone: str = "") -> None:
        self.microphone = microphone  # device name; empty means the system default
        self._chunks: list = []
        self._stream = None
        self._lock = threading.Lock()
        self._open_lock = threading.Lock()  # opening/closing the stream is one owned operation
        self._last_refresh = 0.0
        self.version = 0  # goes up whenever the speaker goes on after a pause
        self.heard_at = 0.0  # when sound last came in from the microphone
        self.deaf: Callable[[], bool] = lambda: False  # true while ClearSky itself is talking
        self.on_barge_in: Callable[[], None] | None = None  # called when user speaks over TTS
        self.quiet_seconds: float = QUIET_SECONDS

    @property
    def recording(self) -> bool:
        return self._stream is not None

    @property
    def stream_active(self) -> bool:
        stream = self._stream
        if stream is None:
            return False
        try:
            return bool(getattr(stream, "active", True))
        except Exception:
            return False

    def start(self, on_level: Callable[[float], None] | None = None, on_done: Callable[[], None] | None = None,
              continuous: bool = False, on_pause: Callable[[bytes, int], None] | None = None) -> None:
        """Record until stop(). on_done fires on its own thread after speech then quiet, or after MAX_SECONDS.

        By default it fires once. With continuous=True it fires after every sentence, and take()
        hands over that sentence while recording goes on. on_pause gets the sentence so far, and
        the version it belongs to, as soon as the speaker pauses.
        """
        import sounddevice as sd

        with self._open_lock:
            if self._stream is not None:
                return  # already recording: never open a second stream over the first
            self._chunks = []
            self.version += 1  # a transcript from before this start can never match again
            self._arm(on_level, on_done, continuous, on_pause, time.monotonic())
            callback = lambda indata, *_: self._chunk(indata, time.monotonic())  # noqa: E731
            try:
                self._stream = self._open(sd, self.microphone or None, callback)
            except Exception:
                if not self.microphone:
                    raise
                # The chosen microphone was unplugged: fall back to the default
                # rather than leaving OpenSky deaf.
                logging.getLogger(__name__).warning(
                    "microphone %r could not be opened; using the system default", self.microphone, exc_info=True)
                self._stream = self._open(sd, None, callback)
            # The driver can take seconds to open; the watchdog must measure
            # from the completed open, not the time before driver initialization.
            self.heard_at = time.monotonic()

    @staticmethod
    def _open(sd, device: str | None, callback):
        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=device,
                                callback=callback, blocksize=SAMPLE_RATE // 20)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        return stream

    def microphones(self) -> list[str]:
        self.refresh()  # find microphones plugged in since start-up
        return input_devices(compact=True)

    def _arm(self, on_level, on_done, continuous, on_pause, now: float) -> None:
        self._detector = SilenceDetector(self.quiet_seconds)
        self._on_level, self._on_done, self._on_pause = on_level, on_done, on_pause
        self._continuous, self._started, self._fired = continuous, now, False
        self._barge_chunks: list = []
        self._barge_frames = 0
        self.heard_at = now

    def _chunk(self, indata, now: float) -> None:
        """One block of sound from the microphone; never blocks, since it runs on the audio thread."""
        import numpy as np

        self.heard_at = now
        level = float(np.sqrt(np.mean((indata.astype(np.float32) / 32768.0) ** 2)))
        if self.deaf():  # normally ignore ClearSky's own voice, unless user barges in
            barge_threshold = max(BARGE_IN_LEVEL, (self._detector.noise or QUIET_LEVEL) * 3.5)
            if self.on_barge_in is not None and level >= barge_threshold:
                self._barge_chunks.append(indata.copy())
                self._barge_frames += 1
                if self._barge_frames >= BARGE_IN_FRAMES:
                    self.on_barge_in()
                    with self._lock:
                        self._chunks = list(self._barge_chunks)
                    self._barge_chunks = []
                    self._barge_frames = 0
                    self._started = now
                    if self._on_level is not None:
                        self._on_level(level)
                    self._detector.feed(level, now)
                return
            self._barge_chunks = []
            self._barge_frames = 0
            with self._lock:
                self._chunks = []
            self._detector.forget()
            self.version += 1
            self._started = now
            return
        self._barge_chunks = []
        self._barge_frames = 0
        with self._lock:
            self._chunks.append(indata.copy())
        if self._on_level is not None:
            self._on_level(level)
        event = self._detector.feed(level, now)
        if event == "resume":
            self.version += 1
        elif event == "pause" and self._on_pause is not None:
            _later(self._on_pause, self._peek(), self.version)
        if event == "done" or now - self._started > MAX_SECONDS:
            self._finish(now)

    def _finish(self, now: float) -> None:
        if self._continuous:  # listen for the next sentence
            self._started = now
        elif self._fired:
            return
        self._fired = True
        if self._on_done is not None:
            _later(self._on_done)

    def refresh(self, *, force: bool = False) -> None:
        """Forget the list of microphones read at start-up, so one plugged in since is found."""
        now = time.monotonic()
        if not force and self._last_refresh > 0 and now - self._last_refresh < REFRESH_COOLDOWN:
            return
        if not self._open_lock.acquire(blocking=False):
            return
        try:
            if self._stream is not None or not PLAYING.acquire(blocking=False):
                return
            self._last_refresh = now
            try:
                import sounddevice as sd

                sd._terminate()
                sd._initialize()
            except Exception:
                logging.getLogger(__name__).warning("could not refresh the microphone list", exc_info=True)
            finally:
                PLAYING.release()
        finally:
            self._open_lock.release()

    def reload_devices(self) -> None:
        """Re-enumerate PortAudio devices even while listening, then reopen the active stream."""
        import sounddevice as sd

        with self._open_lock:
            was_open = self._stream is not None
            if was_open:
                stream, self._stream = self._stream, None
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
            with PLAYING:
                try:
                    sd._terminate()
                    sd._initialize()
                    self._last_refresh = time.monotonic()
                except Exception:
                    logging.getLogger(__name__).warning("could not reload audio devices", exc_info=True)
            if was_open:
                callback = lambda indata, *_: self._chunk(indata, time.monotonic())  # noqa: E731
                try:
                    self._stream = self._open(sd, self.microphone or None, callback)
                except Exception:
                    if not self.microphone:
                        raise
                    logging.getLogger(__name__).warning(
                        "microphone %r could not be opened after reload; using the system default",
                        self.microphone,
                        exc_info=True,
                    )
                    self._stream = self._open(sd, None, callback)
                self.heard_at = time.monotonic()

    def _peek(self) -> bytes:
        import numpy as np

        with self._lock:
            chunks = list(self._chunks)
        return to_wav(np.concatenate(chunks).tobytes()) if chunks else to_wav(b"")

    def take(self) -> bytes:
        """The audio recorded since the last take(), as a WAV file; recording goes on."""
        import numpy as np

        with self._lock:
            chunks, self._chunks = self._chunks, []
        audio = np.concatenate(chunks) if chunks else np.zeros((0, 1), dtype="int16")
        return to_wav(audio.tobytes())

    def stop(self) -> bytes:
        """Stop recording and return the audio as a WAV file."""
        import numpy as np

        with self._open_lock:
            stream, self._stream = self._stream, None
            if stream is not None:
                stream.stop()
                stream.close()
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros((0, 1), dtype="int16")
        return to_wav(audio.tobytes())


def _later(fn: Callable, *args) -> None:
    """Run fn on its own thread: the audio callback must never wait, nor stop its own stream."""
    threading.Thread(target=fn, args=args, daemon=True).start()


def to_wav(pcm16: bytes, rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)
    return buf.getvalue()


def transcribe(client, model: str, wav: bytes) -> str:
    result = client.audio.transcriptions.create(model=model, file=("speech.wav", wav, "audio/wav"))
    return (getattr(result, "text", "") or "").strip()


def local_available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except Exception:
        return False


class LocalWhisper:
    """Whisper on the CPU via faster-whisper. Supports multilingual models and local folders."""

    def __init__(self, model: str = LOCAL_MODEL, language: str = "auto") -> None:
        self.name = model
        self.language = language
        self._model = None
        self._lock = threading.Lock()

    def load(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel

                threads = min(8, os.cpu_count() or 4)  # measured: 8 threads 0.80 s, 16 threads 0.78 s
                local_only = os.path.isdir(self.name)
                self._model = WhisperModel(
                    self.name,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=threads,
                    local_files_only=local_only,
                )
            return self._model

    def _transcribe_kwargs(self) -> dict:
        lang = (self.language or "").strip().lower()
        if not lang or lang == "auto":
            return {"language": None}
        if lang.startswith("zh"):
            return {"language": "zh", "initial_prompt": "以下是普通话的句子。"}
        return {"language": lang}

    def warm(self) -> None:
        """Load and run once, so the first real command is as fast as the rest (1.3 s -> 0.8 s)."""
        import numpy as np

        kwargs = self._transcribe_kwargs()
        segments, _ = self.load().transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32), beam_size=1, **kwargs)
        list(segments)

    def transcribe(self, wav: bytes) -> str:
        import numpy as np

        with wave.open(io.BytesIO(wav)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if pcm.size < SAMPLE_RATE // 4:  # under a quarter second: nothing said
            return ""
        kwargs = self._transcribe_kwargs()
        segments, _ = self.load().transcribe(
            pcm.astype(np.float32) / 32768.0,
            beam_size=1,
            without_timestamps=True,
            condition_on_previous_text=False,
            vad_filter=True,
            **kwargs,
        )
        return " ".join(s.text.strip() for s in segments).strip()
