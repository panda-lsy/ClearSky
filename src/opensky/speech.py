"""Spoken captions: text to speech on this PC, with Pocket TTS.

Pocket TTS (Kyutai, MIT) runs on the CPU and streams, so the first sound comes about 0.1 s
after the caption, measured on a desktop CPU. It needs PyTorch, hence an optional extra:
pip install "opensky[speak]". The first use downloads about 220 MB.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import threading
import sys
import time
from typing import Any, Callable

from opensky.voice import PLAYING
from opensky import windows_tts, tts_models, edge_speech

log = logging.getLogger(__name__)

def multilingual_voice(voice):
    return voice.startswith((windows_tts.PREFIX, "local:", edge_speech.PREFIX))


MAX_SPOKEN = 600  # characters; a longer caption is on screen anyway
SAMPLE = "Hi, I'm ClearSky. This is how I sound."
# The English voices that come with Pocket TTS, without those licensed for non-commercial use only.
VOICES = ("alba", "anna", "azelma", "bill_boerst", "caro_davy", "charles", "eponine", "eve", "fantine", "george", "jane",
          "javert", "marius", "mary", "michael", "paul", "peter_yearsley", "stuart_bell", "vera")
ECHO_SECONDS = 0.4  # the room still carries the voice for this long after it ends

_CODE = re.compile(r"```.*?(?:```|$)", re.S)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_URL = re.compile(r"https?://\S+")
_MARKS = re.compile(r"^\s*(?:[-*+]|#+|>)\s+", re.M)
_EMPHASIS = re.compile(r"\*\*|__|`")


def available() -> bool:
    """True when the speak extra is installed. Looks without importing: PyTorch takes seconds to load."""
    try:
        import sounddevice  # noqa: F401
    except Exception:
        return False
    return importlib.util.find_spec("pocket_tts") is not None


def spoken(text: str, *, multilingual: bool = False) -> str:
    """The part of a caption worth saying: no code, markup or addresses, and not for minutes."""
    text = _LINK.sub(r"\1", _CODE.sub("", text))
    text = _EMPHASIS.sub("", _MARKS.sub("", _URL.sub("a link", text)))
    text = re.sub(r"\n\s*\n", "\n", text).strip()
    letters = [c for c in text if c.isalpha()]
    if not letters or (not multilingual and sum(c.isascii() for c in letters) < 0.8 * len(letters)):  # the voice speaks English; it can't read other scripts
        return ""
    if len(text) > MAX_SPOKEN:
        cut = text[:MAX_SPOKEN]
        end = max(cut.rfind(mark) for mark in (". ", "! ", "? ", "\n"))
        text = cut[: end + 1].strip() if end > 0 else cut.rsplit(" ", 1)[0]
    return text


def closing_caption(answer: str, captions: list[str], *, multilingual: bool = False) -> str:
    """The task's answer as its last caption, or "" when it adds nothing to the captions already shown."""
    text = spoken(answer, multilingual=multilingual)
    if captions and (text.rstrip(".!").lower() == "done" or text == spoken(captions[-1], multilingual=multilingual)):
        return ""
    return text


class PocketVoice:
    """Pocket TTS, loaded, with the voices used so far. Not safe to use from two threads at once."""

    def __init__(self) -> None:
        from pocket_tts import TTSModel

        self._model = TTSModel.load_model()
        self._voices: dict[str, Any] = {}
        self.rate = self._model.sample_rate

    def prepare(self, name: str) -> Any:
        """Get a voice ready; the first time, it is a small download."""
        if name not in self._voices:
            self._voices[name] = self._model.get_state_for_audio_prompt(name)
        return self._voices[name]

    def stream(self, text: str, stop: threading.Event, name: str):
        for chunk in self._model.generate_audio_stream(self.prepare(name), text, stop=stop):
            yield chunk.numpy()


def _open_output(rate: int):
    import sounddevice as sd

    return sd.OutputStream(samplerate=rate, channels=1, dtype="float32")


class Speaker:
    """Says captions out loud, one at a time and in the background. Each one is said to the end; of those that
    come meanwhile, only the newest is said next, so the voice keeps up with the screen."""

    def __init__(self, voice: str = "alba", load: Callable[[], Any] = PocketVoice,
                 open_output: Callable[[int], Any] = _open_output, echo_seconds: float = ECHO_SECONDS) -> None:
        self.voice = voice
        self._load = load
        self._open_output = open_output
        self._echo_seconds = echo_seconds
        self._model: Any = None
        self._lock = threading.Lock()  # one caption uses the voice at a time
        self._stop = threading.Event()
        self._newest = 0
        self._audible = False
        self._quiet_at = 0.0

    @property
    def speaking(self) -> bool:
        """True while the voice can be heard, and a moment longer: a microphone hears the room too."""
        return self._audible or time.monotonic() < self._quiet_at

    def warm(self) -> None:
        """Load the voice ahead of the first caption."""
        try:
            with self._lock:
                self._ready().prepare(self.voice)
        except Exception:
            log.warning("the voice did not load", exc_info=True)

    def say(self, text: str) -> None:
        if self.voice not in VOICES and not multilingual_voice(self.voice):
            return
        text = spoken(text, multilingual=multilingual_voice(self.voice))
        if not text:
            return
        self._start(text, self.voice)

    def preview(self, voice: str, on_state: Callable[[str], None] = lambda state: None,
                on_error: Callable[[str], None] | None = None) -> None:
        """Let the user hear a voice now. on_state gets "loading", "speaking" and "done", from another thread."""
        self.hush()
        sample = "你好，我是晴空 ClearSky，这是我的声音。" if voice.startswith(("windows:zh", "local:zh", "edge:zh")) else SAMPLE
        self._start(sample, voice, on_state, on_error)

    def _start(self, text: str, voice: str, on_state: Callable[[str], None] = lambda state: None,
               on_error: Callable[[str], None] | None = None) -> None:
        self._newest += 1
        args = (text, voice, self._stop, self._newest, on_state, on_error)
        threading.Thread(target=self._say, args=args, daemon=True).start()

    def hush(self) -> None:
        """Stop talking now, and drop what was waiting to be said."""
        self._stop.set()
        self._stop = threading.Event()

    def _ready(self) -> Any:
        if self._model is None:
            self._model = self._load()
        return self._model

    def _say(self, text: str, voice: str, stop: threading.Event, number: int, on_state: Callable[[str], None],
             on_error: Callable[[str], None] | None = None) -> None:
        on_state("loading")
        acquired = False
        try:
            acquired = self._lock.acquire(timeout=3.0)
            if not acquired:
                if on_error is not None:
                    on_error("Voice engine is busy, please try again.")
                return
            if stop.is_set() or number != self._newest:
                return
            if voice.startswith(windows_tts.PREFIX):
                on_state("speaking")
                with PLAYING:
                    self._audible = True
                    try:
                        windows_tts.speak(text, voice, stop)
                    finally:
                        self._audible = False
                        self._quiet_at = time.monotonic() + self._echo_seconds
                return
            if voice in tts_models.PACKS or voice in edge_speech.VOICES:
                import numpy as np
                samples, rate = (tts_models.synthesize(text, voice) if voice in tts_models.PACKS
                                 else edge_speech.synthesize(text, voice, stop))
                if stop.is_set() or not len(samples):
                    return
                on_state("speaking")
                audio = np.asarray(samples, dtype="float32")
                output = self._open_output(rate)
                with PLAYING:
                    try:
                        output.start()
                        self._audible = True
                        for start in range(0, len(audio), 2048):
                            if stop.is_set():
                                break
                            output.write(audio[start:start + 2048])
                        if stop.is_set():
                            output.abort()
                        else:
                            output.stop()
                    finally:
                        output.close()
                        self._audible = False
                        self._quiet_at = time.monotonic() + self._echo_seconds
                return
            model = self._ready()
            model.prepare(voice)
            if not stop.is_set() and number == self._newest:
                on_state("speaking")
                with PLAYING:
                    self._play(model, text, voice, stop)
        except Exception as exc:  # no loudspeaker, or no voice: the caption is on screen
            log.warning("could not say the caption", exc_info=True)
            if on_error is not None:
                on_error(str(exc) or exc.__class__.__name__)
        finally:
            if acquired:
                self._lock.release()
            on_state("done")

    def _play(self, model: Any, text: str, voice: str, stop: threading.Event) -> None:
        output = self._open_output(model.rate)
        try:
            output.start()
            for chunk in model.stream(text, stop, voice):
                if stop.is_set():
                    break
                self._audible = True
                output.write(chunk)
            if stop.is_set():
                output.abort()
            else:
                output.stop()  # waits for the last sound to play
        finally:
            output.close()
            self._quiet_at = time.monotonic() + self._echo_seconds
            self._audible = False


def make_speaker(cfg) -> Speaker | None:
    """A speaker when any TTS engine is available; never triggers unsolicited background downloads."""
    pocket = available()
    if sys.platform != "win32" and not (pocket or tts_models.available() or edge_speech.available()):
        return None
    return Speaker(cfg.speaker_voice)
