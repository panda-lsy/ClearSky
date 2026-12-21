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
_ORIG_WINDOWS_SPEAK = windows_tts.speak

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
_WIN_PATH = re.compile(r"(?:[A-Za-z]:\\|\\\\)[^\s<>\"'|?*]+")
_POSIX_PATH = re.compile(r"(?:(?<=^)|(?<=[\s(\"'：:，,]))(?:~?/(?:[^\s/\"'<>|*?)]+/)+[^\s/\"'<>|*?)]+/?)")
_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U0000FE0E-\U0000FE0F"
    "\U0000200D"
    "\U000020E3"
    "\U000E0020-\U000E007F"
    "]+",
    re.UNICODE,
)
_MARKS = re.compile(r"^\s*(?:[-*+]|#+|>)\s+", re.M)
_EMPHASIS = re.compile(r"\*\*|__|~~|`")
_NOISY_CHARS = re.compile(r"[\\|~^*]+")
_CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])|(?<=[.!?])\s+")
_CLAUSE_SPLIT = re.compile(r"(?<=[，,、：:])\s*")


def available() -> bool:
    """True when the speak extra is installed. Looks without importing: PyTorch takes seconds to load."""
    try:
        import sounddevice  # noqa: F401
    except Exception:
        return False
    return importlib.util.find_spec("pocket_tts") is not None


def _replace_path(match: re.Match[str]) -> str:
    raw = match.group(0)
    trail = ""
    while raw and raw[-1] in ".,;:!?。，；：！？)）】]\"'":
        trail = raw[-1] + trail
        raw = raw[:-1]
    parts = [p for p in re.split(r"[\\/]+", raw) if p and not re.fullmatch(r"[A-Za-z]:", p)]
    leaf = parts[-1] if parts else ""
    return f"{leaf}{trail}" if leaf else trail


def spoken(text: str, *, multilingual: bool = False) -> str:
    """The part of a caption worth saying: no code, emoji, markup, raw paths or addresses."""
    text = _LINK.sub(r"\1", _CODE.sub("", text))
    has_cjk = bool(_CJK.search(text))
    url_word = "链接" if (multilingual and has_cjk) else "a link"
    text = _URL.sub(url_word, text)
    text = _WIN_PATH.sub(_replace_path, text)
    text = _POSIX_PATH.sub(_replace_path, text)
    text = _EMOJI.sub("", text)
    text = _EMPHASIS.sub("", _MARKS.sub("", text))
    text = _NOISY_CHARS.sub(" ", text)
    text = re.sub(r"_{2,}", " ", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    text = "\n".join(ln for ln in lines if ln).strip()
    letters = [c for c in text if c.isalpha()]
    if not letters or (not multilingual and sum(c.isascii() for c in letters) < 0.8 * len(letters)):  # the voice speaks English; it can't read other scripts
        return ""
    if len(text) > MAX_SPOKEN:
        cut = text[:MAX_SPOKEN]
        end = max(cut.rfind(mark) for mark in ("。", "！", "？", ". ", "! ", "? ", "\n"))
        text = cut[: end + 1].strip() if end > 0 else cut.rsplit(" ", 1)[0]
    return text


def split_speech_lines(text: str, *, multilingual: bool = False) -> list[str]:
    """Split sanitized speech text into short single-line chunks for synced TTS & subtitles."""
    cleaned = spoken(text, multilingual=multilingual)
    if not cleaned:
        return []
    out: list[str] = []
    for para in cleaned.splitlines():
        para = para.strip()
        if not para:
            continue
        for sentence in _SENTENCE_SPLIT.split(para):
            sentence = sentence.strip()
            if not sentence:
                continue
            limit = 42 if _CJK.search(sentence) else 84
            if len(sentence) <= limit:
                out.append(sentence)
                continue
            buf = ""
            for clause in _CLAUSE_SPLIT.split(sentence):
                clause = clause.strip()
                if not clause:
                    continue
                sep = "" if (_CJK.search(clause) or not buf) else " "
                if buf and len(buf) + len(sep) + len(clause) > limit:
                    out.append(buf)
                    buf = clause
                else:
                    buf = f"{buf}{sep}{clause}" if buf else clause
                while len(buf) > limit:
                    if _CJK.search(buf):
                        out.append(buf[:limit].strip())
                        buf = buf[limit:].strip()
                    else:
                        cut = buf.rfind(" ", 0, limit)
                        if cut <= 0:
                            cut = limit
                        out.append(buf[:cut].strip())
                        buf = buf[cut:].strip()
            if buf:
                out.append(buf)
    return [line for line in out if any(ch.isalnum() for ch in line)]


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

    try:
        return sd.OutputStream(samplerate=rate, channels=1, dtype="float32")
    except Exception:
        # Bluetooth headset reconnect can leave PortAudio's cached output list stale.
        try:
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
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
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._active_audio_stop: threading.Event | None = None
        self._active_muted: threading.Event | None = None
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

    def say(self, text: str, on_line: Callable[[str], None] | None = None) -> None:
        if self.voice not in VOICES and not multilingual_voice(self.voice):
            return
        text = spoken(text, multilingual=multilingual_voice(self.voice))
        if not text:
            return
        self._start(text, self.voice, on_line=on_line)

    def preview(self, voice: str, on_state: Callable[[str], None] = lambda state: None,
                on_error: Callable[[str], None] | None = None) -> None:
        """Let the user hear a voice now. on_state gets "loading", "speaking" and "done", from another thread."""
        self.hush()
        sample = "你好，我是晴空 ClearSky，这是我的声音。" if voice.startswith(("windows:zh", "local:zh", "edge:zh")) else SAMPLE
        self._start(sample, voice, on_state, on_error)

    def _start(self, text: str, voice: str, on_state: Callable[[str], None] = lambda state: None,
               on_error: Callable[[str], None] | None = None,
               on_line: Callable[[str], None] | None = None) -> None:
        with self._state_lock:
            self._newest += 1
            number = self._newest
            stop = self._stop
        args = (text, voice, stop, number, on_state, on_error, on_line)
        threading.Thread(target=self._say, args=args, daemon=True).start()

    def mute_to_captions(self) -> None:
        """User started speaking: cut TTS audio immediately and fast-forward remaining subtitles silently."""
        with self._state_lock:
            if self._active_muted is not None:
                self._active_muted.set()
            if self._active_audio_stop is not None:
                self._active_audio_stop.set()
            self._audible = False
            self._quiet_at = 0.0

    def hush(self) -> None:
        """Stop talking now, and drop what was waiting to be said."""
        with self._state_lock:
            self._stop.set()
            self._stop = threading.Event()
            if self._active_audio_stop is not None:
                self._active_audio_stop.set()
            self._audible = False
            self._quiet_at = 0.0

    def _ready(self) -> Any:
        if self._model is None:
            self._model = self._load()
        return self._model

    @staticmethod
    def _fast_caption_delay(line: str) -> float:
        """Faster reading pace for silent subtitle catch-up while the user is speaking."""
        return max(0.45, min(1.15, 0.28 + len(line) * 0.025))

    def _finish_captions_fast(
        self,
        lines: list[str],
        start_idx: int,
        stop: threading.Event,
        number: int,
        on_line: Callable[[str], None],
    ) -> None:
        if start_idx >= len(lines):
            return
        if stop.wait(0.35):
            return
        for line in lines[start_idx:]:
            if stop.is_set() or number != self._newest:
                break
            on_line(line)
            if stop.wait(self._fast_caption_delay(line)):
                break

    def _say(
        self,
        text: str,
        voice: str,
        stop: threading.Event,
        number: int,
        on_state: Callable[[str], None],
        on_error: Callable[[str], None] | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> None:
        on_state("loading")
        acquired = False
        remaining_start: int | None = None
        lines: list[str] = []
        audio_stop: threading.Event | None = None
        muted: threading.Event | None = None
        try:
            acquired = self._lock.acquire(timeout=3.0)
            if not acquired:
                if on_error is not None:
                    on_error("Voice engine is busy, please try again.")
                return
            with self._state_lock:
                if stop.is_set() or number != self._newest:
                    return
                audio_stop = threading.Event()
                muted = threading.Event()
                self._active_audio_stop = audio_stop
                self._active_muted = muted
            lines = (
                split_speech_lines(text, multilingual=multilingual_voice(voice)) or [text]
                if on_line is not None
                else [text]
            )
            shown_idx = [-1]

            def track_line(line: str) -> None:
                try:
                    shown_idx[0] = lines.index(line, max(0, shown_idx[0] + 1))
                except ValueError:
                    shown_idx[0] += 1
                if on_line is not None:
                    on_line(line)

            line_cb = track_line if on_line is not None else None

            if voice.startswith(windows_tts.PREFIX):
                on_state("speaking")
                with PLAYING:
                    self._audible = True
                    try:
                        if len(lines) > 1 and windows_tts.speak is _ORIG_WINDOWS_SPEAK:
                            windows_tts.speak_lines(lines, voice, audio_stop, on_line=line_cb)
                        else:
                            for line in lines:
                                if audio_stop.is_set() or stop.is_set() or number != self._newest:
                                    break
                                if line_cb is not None:
                                    line_cb(line)
                                windows_tts.speak(line, voice, audio_stop)
                    finally:
                        self._audible = False
                        self._quiet_at = 0.0 if muted.is_set() else time.monotonic() + self._echo_seconds
            elif voice in tts_models.PACKS or voice in edge_speech.VOICES:
                self._say_pipelined(lines, voice, audio_stop, number, on_state, line_cb)
                if muted.is_set():
                    self._quiet_at = 0.0
            else:
                model = self._ready()
                model.prepare(voice)
                if not audio_stop.is_set() and not stop.is_set() and number == self._newest:
                    on_state("speaking")
                    with PLAYING:
                        self._play_lines(model, lines, voice, audio_stop, number, line_cb)
                    if muted.is_set():
                        self._quiet_at = 0.0

            if muted.is_set() and not stop.is_set() and number == self._newest and on_line is not None:
                remaining_start = shown_idx[0] + 1
        except Exception as exc:  # no loudspeaker, or no voice: the caption is on screen
            log.warning("could not say the caption", exc_info=True)
            if on_error is not None:
                on_error(str(exc) or exc.__class__.__name__)
        finally:
            with self._state_lock:
                if audio_stop is not None and self._active_audio_stop is audio_stop:
                    self._active_audio_stop = None
                if muted is not None and self._active_muted is muted:
                    self._active_muted = None
            if acquired:
                self._lock.release()
            on_state("done")

        if remaining_start is not None and on_line is not None and not stop.is_set() and number == self._newest:
            self._finish_captions_fast(lines, remaining_start, stop, number, on_line)

    @staticmethod
    def _trim_silence(audio: Any, rate: int) -> Any:
        import numpy as np

        if not len(audio):
            return audio
        active = np.flatnonzero(np.abs(audio) > 0.0025)
        if not len(active):
            return audio
        pad = int(rate * 0.035)
        lo = max(0, int(active[0]) - pad)
        hi = min(len(audio), int(active[-1]) + pad)
        return audio[lo:hi]

    def _say_pipelined(
        self,
        lines: list[str],
        voice: str,
        stop: threading.Event,
        number: int,
        on_state: Callable[[str], None],
        on_line: Callable[[str], None] | None,
    ) -> None:
        """Synthesize line N+1 in the background while line N plays on a single reused output stream."""
        import queue
        import numpy as np

        buf: queue.Queue[tuple[str, Any, int] | Exception | None] = queue.Queue(maxsize=2)
        is_local = voice in tts_models.PACKS

        def _produce() -> None:
            try:
                for line in lines:
                    if stop.is_set() or number != self._newest:
                        break
                    samples, rate = (
                        tts_models.synthesize(line, voice)
                        if is_local
                        else edge_speech.synthesize(line, voice, stop)
                    )
                    if stop.is_set() or number != self._newest:
                        break
                    if len(samples):
                        audio = self._trim_silence(np.asarray(samples, dtype="float32"), rate)
                        buf.put((line, audio, rate))
            except Exception as exc:
                buf.put(exc)
            finally:
                buf.put(None)

        producer = threading.Thread(target=_produce, daemon=True)
        producer.start()

        output: Any = None
        current_rate = 0
        started_speaking = False
        with PLAYING:
            try:
                while True:
                    item = buf.get()
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        raise item
                    if stop.is_set():
                        break
                    line, audio, rate = item
                    if output is None or rate != current_rate:
                        if output is not None:
                            output.stop()
                            output.close()
                        output = self._open_output(rate)
                        output.start()
                        current_rate = rate
                    if not started_speaking:
                        on_state("speaking")
                        started_speaking = True
                    if on_line is not None:
                        on_line(line)
                    self._audible = True
                    for start in range(0, len(audio), 2048):
                        if stop.is_set():
                            break
                        output.write(audio[start:start + 2048])
                if output is not None:
                    if stop.is_set():
                        output.abort()
                    else:
                        output.stop()
            finally:
                if output is not None:
                    output.close()
                self._audible = False
                self._quiet_at = time.monotonic() + self._echo_seconds

    def _play_lines(
        self,
        model: Any,
        lines: list[str],
        voice: str,
        stop: threading.Event,
        number: int,
        on_line: Callable[[str], None] | None,
    ) -> None:
        output = self._open_output(model.rate)
        try:
            output.start()
            for i, line in enumerate(lines):
                if stop.is_set() or (i > 0 and number != self._newest):
                    break
                if on_line is not None:
                    on_line(line)
                for chunk in model.stream(line, stop, voice):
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
