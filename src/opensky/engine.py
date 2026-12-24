"""OpenSky's engine: the agent, screen, input and settings, driven over stdin/stdout.

The desktop shell (Electron) starts `opensky engine` and talks to it in JSON lines.

Shell -> engine, one object per line: {"type": "<command>", "id"?: n, ...fields}
A command with an "id" gets {"type": "reply", "id": n, "ok": true, "result": ...}
or {"type": "reply", "id": n, "ok": false, "error": "..."}.

Engine -> shell events: ready, summon, toggle, status, tool, say, error, overlay,
working, confirm, finished, recording, transcript. Overlay coordinates are physical
screen pixels of the primary display.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
from uuid import uuid4
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlparse
from typing import Any, Callable

from opensky import __version__, asr, memory, safety, secrets, skills, voiceprint
from opensky.bridges import BACKENDS
from opensky.config import FREE_TIER_HINT, PRESETS, Config, load_config, save_config
from opensky.logs import private
from opensky.speech import VOICES, available as pocket_available, closing_caption, multilingual_voice
from opensky import windows_tts, tts_models, edge_speech

log = logging.getLogger("opensky.engine")

Emit = Callable[[dict], None]
CONFIRM_TIMEOUT = 120
LOCAL_PROVIDERS = ("ollama", "lmstudio", "polystrata", "strata")

KEY_HELP = {
    "openai": "platform.openai.com/api-keys",
    "anthropic": "console.anthropic.com/settings/keys",
    "gemini": "aistudio.google.com/apikey  (free tier)",
    "openrouter": "openrouter.ai/keys",
    "xai": "console.x.ai",
    "groq": "console.groq.com/keys",
    "mistral": "console.mistral.ai/api-keys",
    "together": "api.together.ai/settings/api-keys",
    "fireworks": "fireworks.ai/api-keys",
    "deepinfra": "deepinfra.com/dashboard?tab=api-keys",
    "github": "github.com/settings/personal-access-tokens",
    "nvidia": "build.nvidia.com  (free credits)",
    "ollama": "No key: run `ollama serve`",
    "lmstudio": "No key: start the local server in LM Studio",
}
LABELS = {
    "openai": "OpenAI", "anthropic": "Anthropic (Claude)", "gemini": "Google Gemini", "xai": "xAI Grok",
    "groq": "Groq", "mistral": "Mistral", "together": "Together AI", "openrouter": "OpenRouter",
    "fireworks": "Fireworks AI", "deepinfra": "DeepInfra", "github": "GitHub Models",
    "nvidia": "NVIDIA (NIM)",
    "ollama": "Ollama (on this PC)", "lmstudio": "LM Studio (on this PC)",
}
def _base_url(value) -> str | None:
    """A provider endpoint: http(s) only, since the key is sent there."""
    url = str(value or "").strip()
    if not url:
        return None
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc:
        raise ValueError("Base URL must start with http:// or https://")
    return url


MODIFIERS = {"<ctrl>", "<alt>", "<shift>", "<cmd>"}


def _hotkey(value) -> str:
    """A global shortcut in pynput form, such as <ctrl>+<alt>+o, with a modifier and a key."""
    from pynput import keyboard

    hotkey = str(value or "").strip().lower()
    parts = hotkey.split("+")
    if not (MODIFIERS & set(parts)) or not (set(parts) - MODIFIERS):
        raise ValueError("The shortcut needs a modifier (Ctrl, Alt, Shift or Win) and one other key")
    try:
        keyboard.HotKey.parse(hotkey)
    except ValueError:
        raise ValueError(f"Not a key combination: {value}") from None
    return hotkey


def _speed(value, default: float) -> float:
    try:
        return min(max(float(value), 0.0), 2.0)
    except (TypeError, ValueError):
        return default


MAX_INSTRUCTIONS = 4000
MAX_SYSTEM_PROMPT = 12000
PROVIDER_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")  # also a keychain account name and a Settings label
MIC_STALL_SECONDS = 2.0  # an open microphone sends sound 20 times a second; this long without any, it is gone
AWAKE_SECONDS = 10  # after "Sky" alone, or the shortcut, the next sentence needs no wake word
WAKE = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)[\s,]+|(?:嘿|嗨|你好|喂)[\s,，、]*)?"
    r"(?:(?:clear\s*sky|open\s*sky|sky|skye|skai|skies)\b|(?:晴空|小天|天际|小空))"
    r"[\s,.!?:;，。！？：；、-]*(.*)$",
    re.I | re.S,
)
YES = re.compile(
    r"^\s*(?:(?:yes|yeah|yep|yup|allow|do it|go ahead|sure|okay|ok|confirm|approve)\b"
    r"|(?:是的|好的|好呀|好吧|可以|允许|确认|同意|没问题|执行|通过|是|好|行))",
    re.I,
)
NO = re.compile(
    r"^\s*(?:(?:no|nope|deny|don't|do not|stop|cancel|wait)\b"
    r"|(?:不要|不行|不用|不是|拒绝|取消|算了|停止|等等|不|停|别))",
    re.I,
)
# Closing ClearSky itself names it, so "quit" or "close the tab" never closes the app.
QUIT = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)[\s,]+|(?:嘿|嗨|你好)[\s,，、]*)?(?:"
    r"(?:clear\s*sky|open\s*sky|sky)[\s,]+(?:please\s+)?(?:quit|exit|shut\s+down|close\s+yourself|turn\s+off)"
    r"|(?:please\s+)?(?:quit|exit|close|shut\s+down|turn\s+off)\s+(?:clear\s*sky|open\s*sky)"
    r"|(?:请)?(?:退出|关闭|关掉)\s*(?:clear\s*sky|open\s*sky|sky|晴空|小天|天际)"
    r"|(?:clear\s*sky|open\s*sky|sky|晴空|小天|天际)[\s,，]*(?:请)?(?:退出|关闭|关掉)"
    r")[\s.!。！]*$",
    re.I,
)
UI_LANGUAGES = ("auto", "zh-CN", "en-US")
UI_THEMES = ("auto", "light", "dark")
_WAKE_SPLIT = re.compile(r"[,，、;；\n]+")


def parse_wake_names(raw: str | None) -> list[str]:
    """Split user-defined wake names / assistant aliases into a clean deduplicated list."""
    out: list[str] = []
    seen: set[str] = set()
    for part in _WAKE_SPLIT.split(str(raw or "")):
        name = re.sub(r"\s+", " ", part.strip())[:32]
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            out.append(name)
        if len(out) >= 10:
            break
    return out


def _wake_term(name: str) -> str:
    escaped = re.escape(name)
    # Pure ASCII/word aliases keep a word boundary so "Sky" never matches "skyscraper".
    return rf"{escaped}\b" if name.isascii() and name[-1].isalnum() else escaped


def build_wake_pattern(custom_names: list[str]) -> re.Pattern[str]:
    if not custom_names:
        return WAKE
    extras = "|".join(_wake_term(n) for n in sorted(custom_names, key=len, reverse=True))
    return re.compile(
        r"^\s*(?:(?:hey|hi|ok|okay)[\s,]+|(?:嘿|嗨|你好|喂)[\s,，、]*)?"
        rf"(?:{extras}|(?:clear\s*sky|open\s*sky|sky|skye|skai|skies)\b|(?:晴空|小天|天际|小空))"
        r"[\s,.!?:;，。！？：；、-]*(.*)$",
        re.I | re.S,
    )


def build_quit_pattern(custom_names: list[str]) -> re.Pattern[str]:
    if not custom_names:
        return QUIT
    extras = "|".join(_wake_term(n) for n in sorted(custom_names, key=len, reverse=True))
    return re.compile(
        r"^\s*(?:(?:hey|hi|ok|okay)[\s,]+|(?:嘿|嗨|你好)[\s,，、]*)?(?:"
        rf"(?:{extras}|clear\s*sky|open\s*sky|sky)[\s,]+(?:please\s+)?(?:quit|exit|shut\s+down|close\s+yourself|turn\s+off)"
        rf"|(?:please\s+)?(?:quit|exit|close|shut\s+down|turn\s+off)\s+(?:{extras}|clear\s*sky|open\s*sky)"
        rf"|(?:请)?(?:退出|关闭|关掉)\s*(?:{extras}|clear\s*sky|open\s*sky|sky|晴空|小天|天际)"
        rf"|(?:{extras}|clear\s*sky|open\s*sky|sky|晴空|小天|天际)[\s,，]*(?:请)?(?:退出|关闭|关掉)"
        r")[\s.!。！]*$",
        re.I,
    )


def _wake_names(value) -> str:
    return ", ".join(parse_wake_names(value))


def _voiceprint_threshold(value, default: float) -> float:
    try:
        return round(min(max(float(value), 0.40), 0.90), 2)
    except (TypeError, ValueError):
        return default


def _voice(value, current: str) -> str:
    if value not in (*VOICES, current) and value not in (*windows_tts.voices(), *tts_models.PACKS, *edge_speech.VOICES):  # current: one set by hand in the config file
        raise ValueError(f"unknown voice {value!r}")
    return value


def _ui_language(value, current: str) -> str:
    raw = str(value or current or "auto").strip()
    return raw if raw in UI_LANGUAGES else "auto"


def _ui_theme(value, current: str) -> str:
    raw = str(value or current or "auto").strip()
    return raw if raw in UI_THEMES else "auto"


def _ui_opacity(value, default: float) -> float:
    try:
        return round(min(max(float(value), 0.40), 1.00), 2)
    except (TypeError, ValueError):
        return default


_TIME_HHMM = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _hhmm(value, default: str) -> str:
    raw = str(value or "").strip()
    return raw if _TIME_HHMM.fullmatch(raw) else default


def _risky_words(value) -> str:
    return ", ".join(safety.parse_risky_words(str(value or "")))


def in_quiet_hours(start: str, end: str, now_dt: datetime | None = None) -> bool:
    if not _TIME_HHMM.fullmatch(start or "") or not _TIME_HHMM.fullmatch(end or ""):
        return False
    if start == end:
        return False
    dt = now_dt or datetime.now()
    cur = f"{dt.hour:02d}:{dt.minute:02d}"
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def _speech_model(value, current: str) -> str:
    mid = asr.normalize_model_id(str(value or current or "").strip())
    if mid not in asr.CATALOG:
        raise ValueError(f"unknown speech model {value!r}")
    return mid


def _instructions(value) -> str:
    text = str(value or "").strip()
    if len(text) > MAX_INSTRUCTIONS:
        raise ValueError(f"custom instructions are limited to {MAX_INSTRUCTIONS} characters")
    return text


def _system_prompt(value) -> str:
    text = str(value or "").strip()
    if len(text) > MAX_SYSTEM_PROMPT:
        raise ValueError(f"system prompt is limited to {MAX_SYSTEM_PROMPT} characters")
    return text


def _persistent_interval_val(value, fallback: float = 2.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return fallback
    return round(min(max(v, 0.5), 60.0), 1)


def _persistent_max_rounds_val(value, fallback: int = 20) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return fallback
    return min(max(v, 1), 200)


SETTABLE = (
    "provider", "model", "base_url", "mouse_speed", "confirm_all_actions", "permission_mode", "risky_words",
    "disabled_default_risky_words",
    "grab_selection", "wake_word", "wake_names", "user_title", "persistent_mode", "persistent_interval", "persistent_max_rounds",
    "intent_filter", "intent_filter_model", "ghost_pill", "voiceprint_enabled", "voiceprint_threshold",
    "system_prompt", "instructions", "microphone", "speak_captions", "speaker_voice", "edge_tts_consent",
    "ui_language", "ui_theme", "ui_opacity", "dnd_enabled", "dnd_start", "dnd_end", "dnd_fullscreen",
    "memory_enabled",
    "speech_model", "asr_source", "asr_language", "asr_custom_repo", "auto_download_asr",
)


def providers(cfg: Config | None = None) -> list[dict]:
    """Every provider the settings screen offers, plans first.

    A provider the user configured themselves (any name, its own endpoint and
    model) is listed too, so Settings can select it.
    """
    out = []
    for b in BACKENDS.values():
        out.append({"id": b.name, "label": b.label, "kind": "plan", "default_model": "",
                    "installed": b.path() is not None, "sign_in": b.sign_in, "has_key": False, "help": "",
                    "hint": "", "custom": False})
    for pid, (base, model, _) in sorted(PRESETS.items(), key=lambda kv: LABELS.get(kv[0], kv[0])):
        kind = "local" if pid in LOCAL_PROVIDERS else "api"
        out.append({"id": pid, "label": LABELS.get(pid, pid), "kind": kind, "default_model": model or "",
                    "base_url": base, "installed": True, "sign_in": "", "help": KEY_HELP.get(pid, ""),
                    "hint": FREE_TIER_HINT.get(pid, ""), "custom": False,
                    "has_key": bool(secrets.get_key(pid))})
    for pid, label in (("polystrata", "PolyStrata"), ("strata", "Strata")):
        current = cfg if cfg is not None and cfg.provider == pid else None
        out.append({"id": pid, "label": label, "kind": "local", "default_model": current.model or "" if current else "",
                    "base_url": current.base_url or "" if current else "", "installed": True, "sign_in": "",
                    "hint": "", "custom": False, "help": "Enter the local OpenAI-compatible base URL and model ID.", "has_key": bool(secrets.get_key(pid))})
    if cfg is not None and cfg.provider not in BACKENDS and cfg.provider not in PRESETS and cfg.provider not in LOCAL_PROVIDERS:
        out.append({"id": cfg.provider, "label": cfg.provider, "kind": "api", "default_model": cfg.model or "",
                    "base_url": cfg.base_url or "", "installed": True, "sign_in": "", "help": "",
                    "hint": "", "custom": True, "has_key": bool(secrets.get_key(cfg.provider))})
    return out


def is_ready(cfg: Config) -> bool:
    """True when the chosen provider can answer: a signed-in CLI, a local server, or a key."""
    if cfg.provider in BACKENDS:
        return BACKENDS[cfg.provider].path() is not None
    try:
        _, _, key = cfg.resolve()
    except ValueError:
        return False
    return key != "not-needed" or cfg.provider in LOCAL_PROVIDERS or bool(cfg.base_url)


@dataclass
class Engine:
    cfg: Config
    emit: Emit
    make_agent: Callable[["Engine"], Any]  # builds an Agent wired to this engine
    save: Callable[[Config], Any] = save_config
    on_saved: Callable[[Config], Any] = lambda cfg: None  # e.g. re-register the hotkey
    quick: Callable[[str], str | None] = lambda text: None  # answers simple commands without the model
    recorder: Any = None  # voice.Recorder, or None when there is no microphone support
    speaker: Any = None  # speech.Speaker, or None when the speak extra is not installed
    captions: list[str] = field(default_factory=list)  # spoken so far in this task
    transcribe: Callable[[bytes], str] | None = None
    intent_classifier: Callable[[str], bool] | None = None
    recording: bool = False
    awake_until: float = 0.0  # until then a sentence needs no wake word
    wake_capture: bool = False
    _conversation_awake: bool = False  # True after a conversation starts until chat.new / quit
    session_persistent_mode: bool | None = None
    _persistent_interval: float | None = None
    _capture_revision: int = 0
    asking: bool = False  # a review is waiting for Allow or Deny
    muted: bool = False  # the user turned the microphone off: keep it off
    mic_error: str | None = None  # why the microphone last failed to open, reported once
    early: tuple[int, Future] | None = None  # a transcript started at the speaker's last pause, and its version
    agent: Any = None
    running: bool = False
    context: dict = field(default_factory=dict)
    _listen_lock: threading.Lock = field(default_factory=threading.Lock)  # listen/stop never overlap
    _confirm: threading.Event = field(default_factory=threading.Event)
    _confirm_ok: bool = False
    _desktop_review_id: str = ""
    _asr_lock: threading.Lock = field(default_factory=threading.Lock)
    _asr_cancel: threading.Event | None = None
    _asr_downloading: str | None = None
    _enrolling_voiceprint: bool = False
    _voice_starting: bool = False
    _next_audio_retry: float = 0.0
    _tts_lock: threading.Lock = field(default_factory=threading.Lock)
    _tts_job: tuple[str, threading.Event] | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    _active_turn: dict[str, Any] | None = None
    _history_seq: int = 0
    _history_lock: threading.Lock = field(default_factory=threading.Lock)
    session_permission_mode: str | None = None
    _saved_messages: list[dict[str, Any]] | None = None
    _manual_until: float = 0.0
    is_fullscreen: Callable[[], bool] = lambda: False

    # -- protocol --------------------------------------------------------------

    def handle_line(self, line: str) -> None:
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
                raise ValueError("expected an object with a string 'type'")
        except (json.JSONDecodeError, ValueError) as e:
            self.emit({"type": "error", "text": f"Bad message: {e}"})
            return
        handler = COMMANDS.get(msg["type"])
        msg_id = msg.get("id")
        try:
            if handler is None:
                raise ValueError(f"unknown command {msg['type']!r}")
            result = handler(self, msg)
            if msg_id is not None:
                self.emit({"type": "reply", "id": msg_id, "ok": True, "result": result})
        except Exception as e:  # the shell shows it; the engine keeps running
            log.exception("command %s failed", msg.get("type"))
            if msg_id is not None:
                self.emit({"type": "reply", "id": msg_id, "ok": False, "error": str(e)})
            else:
                self.emit({"type": "error", "text": str(e)})

    def _record_action(self, kind: str, text: str) -> None:
        cleaned = str(text or "").strip()
        if not cleaned:
            return
        now_ts = datetime.now().strftime("%H:%M:%S")
        elapsed_ms: int | None = None
        started_mono = getattr(self, "_turn_started_mono", 0.0)
        if started_mono > 0:
            elapsed_ms = max(0, round((time.monotonic() - started_mono) * 1000))
        thumb: str | None = None
        if kind == "tool" and self.agent is not None:
            shot = getattr(getattr(self.agent, "toolbox", None), "last", None)
            img = getattr(shot, "image", None)
            if img is not None:
                try:
                    from opensky.screen import data_url_for_image
                    thumb = data_url_for_image(img, max_width=320, quality=68)
                except Exception:
                    thumb = None
        with self._history_lock:
            if self._active_turn is None:
                return
            entry: dict[str, Any] = {"kind": kind, "text": cleaned, "ts": now_ts}
            if elapsed_ms is not None:
                entry["elapsed_ms"] = elapsed_ms
            if thumb is not None:
                existing_thumbs = sum(1 for a in self._active_turn["actions"] if a.get("thumb"))
                if existing_thumbs < 12:
                    entry["thumb"] = thumb
            self._active_turn["actions"].append(entry)
        self.emit({"type": "history.updated"})

    def on_agent_event(self, kind: str, text: str) -> None:
        kinds = {"assistant": "say", "answer": None}
        kind = kinds.get(kind, kind)
        if kind:
            self.emit({"type": kind, "text": text})
            if kind in ("tool", "say", "status", "error"):
                self._record_action(kind, text)
        if kind == "say":
            self.speak(text)

    # -- commands ----------------------------------------------------------------

    def effective_permission_mode(self) -> str:
        return safety.normalize_permission_mode(
            self.session_permission_mode or self.cfg.permission_mode,
            confirm_all=self.cfg.confirm_all_actions,
        )

    def set_permission_mode(self, msg: dict) -> dict:
        raw = str(msg.get("mode") or "").strip().lower()
        if raw not in safety.PERMISSION_MODES:
            raise ValueError(f"unknown permission mode {raw!r}")
        self.session_permission_mode = raw
        if self.agent is not None:
            self.agent.permission_mode = raw
            self.agent.confirm_all = raw == "approve"
        self.emit({"type": "permission.changed", "permission_mode": raw})
        return {"permission_mode": raw}

    def effective_persistent_mode(self) -> bool:
        if self.session_persistent_mode is not None:
            return self.session_persistent_mode
        return bool(getattr(self.cfg, "persistent_mode", False))

    def set_persistent_mode(self, msg: dict) -> dict:
        enabled = bool(msg.get("enabled", msg.get("on", False)))
        self.session_persistent_mode = enabled
        self._sync_agent_context()
        self.emit({"type": "persistent.changed", "persistent_mode": enabled})
        return {"persistent_mode": enabled}

    def is_dnd_active(self, now_dt: datetime | None = None) -> bool:
        if self.cfg.dnd_enabled and in_quiet_hours(self.cfg.dnd_start, self.cfg.dnd_end, now_dt):
            return True
        if self.cfg.dnd_fullscreen:
            try:
                if self.is_fullscreen():
                    return True
            except Exception:
                pass
        return False

    def mark_manual(self, seconds: float = 45.0) -> None:
        self._manual_until = max(self._manual_until, time.monotonic() + seconds)

    def hello(self, _msg: dict) -> dict:
        return {
            "version": __version__,
            "ready": is_ready(self.cfg),
            "voice": self.recorder is not None,
            "asr_ready": self.recorder is not None and self.transcribe is not None,
            "voice_starting": self._voice_starting,
            "listening": self.recording,
            "ui_language": self.cfg.ui_language,
            "ui_theme": self.cfg.ui_theme,
            "ui_opacity": self.cfg.ui_opacity,
            "permission_mode": self.effective_permission_mode(),
            "persistent_mode": self.effective_persistent_mode(),
            "ghost_pill": bool(self.cfg.ghost_pill),
            "dnd_active": self.is_dnd_active(),
            "wake_names": self.cfg.wake_names,
        }

    def get_settings(self, _msg: dict) -> dict:
        voices = (*windows_tts.voices(), *(VOICES if pocket_available() else ()),
                  *(v for v in tts_models.PACKS if tts_models.available(v) and tts_models.installed(v)),
                  *(edge_speech.VOICES if edge_speech.available() else ())) if self.speaker is not None else ()
        return {
            "config": {k: getattr(self.cfg, k) for k in SETTABLE},
            "default_risky_words": list(safety.DEFAULT_RISKY_WORDS),
            "memories": memory.list_memories(),
            "skills": skills.list_skills(),
            "skills_dir": str(skills.skills_dir()),
            "hotkey": self.cfg.hotkey,
            "providers": providers(self.cfg),
            "can_speak": bool(voices),
            "voices": list(voices),
            "tts_models": self.tts_models({}),
            "edge_tts_ready": edge_speech.available(),
            "asr_models": asr.list_models(self.cfg, self._asr_downloading),
            "voiceprint": {**voiceprint.status(), "enrolling": self._enrolling_voiceprint},
            "default_system_prompt": self.default_system_prompt(),
            "ready": is_ready(self.cfg),
        }

    def save_settings(self, msg: dict) -> dict:
        provider = msg.get("provider", self.cfg.provider)
        if not isinstance(provider, str) or not PROVIDER_NAME.fullmatch(provider):
            raise ValueError(f"provider must be a short lowercase name, got {provider!r}")
        if provider == "stt":
            raise ValueError('"stt" is reserved for speech-to-text credentials')
        cfg = self.cfg
        old_microphone = cfg.microphone
        old_ui_language = cfg.ui_language
        old_ui_theme = cfg.ui_theme
        old_ui_opacity = cfg.ui_opacity
        old_permission_mode = cfg.permission_mode
        old_wake_names = cfg.wake_names
        old_ghost_pill = cfg.ghost_pill
        old_asr_key = (cfg.speech_model, cfg.asr_language, cfg.asr_custom_repo)
        if "permission_mode" in msg:
            perm_mode = safety.normalize_permission_mode(msg.get("permission_mode"), confirm_all=False)
            confirm_all = perm_mode == "approve"
        elif "confirm_all_actions" in msg:
            confirm_all = bool(msg.get("confirm_all_actions"))
            perm_mode = "approve" if confirm_all else (cfg.permission_mode if cfg.permission_mode != "approve" else "auto")
        else:
            perm_mode = safety.normalize_permission_mode(cfg.permission_mode, confirm_all=cfg.confirm_all_actions)
            confirm_all = perm_mode == "approve"
        changes = {  # every field is checked before any of them changes
            "provider": provider,
            "hotkey": _hotkey(msg["hotkey"]) if msg.get("hotkey") else cfg.hotkey,
            "model": (msg.get("model") or "").strip() or None if "provider" in msg else cfg.model,
            "base_url": _base_url(msg.get("base_url")) if "base_url" in msg or provider != cfg.provider else cfg.base_url,
            "mouse_speed": _speed(msg.get("mouse_speed", cfg.mouse_speed), cfg.mouse_speed),
            "confirm_all_actions": confirm_all,
            "permission_mode": perm_mode,
            "risky_words": _risky_words(msg.get("risky_words", cfg.risky_words)),
            "disabled_default_risky_words": _risky_words(
                msg.get("disabled_default_risky_words", cfg.disabled_default_risky_words)
            ),
            "grab_selection": bool(msg.get("grab_selection", cfg.grab_selection)),
            "wake_word": bool(msg.get("wake_word", cfg.wake_word)),
            "wake_names": _wake_names(msg.get("wake_names", cfg.wake_names)),
            "user_title": str(msg.get("user_title", cfg.user_title) or "").strip()[:40],
            "voiceprint_enabled": bool(msg.get("voiceprint_enabled", cfg.voiceprint_enabled)),
            "voiceprint_threshold": _voiceprint_threshold(
                msg.get("voiceprint_threshold", cfg.voiceprint_threshold), cfg.voiceprint_threshold
            ),
            "system_prompt": _system_prompt(msg.get("system_prompt", cfg.system_prompt)),
            "instructions": _instructions(msg.get("instructions", cfg.instructions)),
            "microphone": str(msg.get("microphone", cfg.microphone) or "").strip(),
            "speak_captions": bool(msg.get("speak_captions", cfg.speak_captions)),
            "edge_tts_consent": msg.get("edge_tts_consent", cfg.edge_tts_consent) is True,
            "speaker_voice": _voice(msg.get("speaker_voice", cfg.speaker_voice), cfg.speaker_voice),
            "ui_language": _ui_language(msg.get("ui_language", cfg.ui_language), cfg.ui_language),
            "ui_theme": _ui_theme(msg.get("ui_theme", cfg.ui_theme), cfg.ui_theme),
            "ui_opacity": _ui_opacity(msg.get("ui_opacity", cfg.ui_opacity), cfg.ui_opacity),
            "dnd_enabled": bool(msg.get("dnd_enabled", cfg.dnd_enabled)),
            "dnd_start": _hhmm(msg.get("dnd_start", cfg.dnd_start), cfg.dnd_start),
            "dnd_end": _hhmm(msg.get("dnd_end", cfg.dnd_end), cfg.dnd_end),
            "dnd_fullscreen": bool(msg.get("dnd_fullscreen", cfg.dnd_fullscreen)),
            "memory_enabled": bool(msg.get("memory_enabled", cfg.memory_enabled)),
            "persistent_mode": bool(msg.get("persistent_mode", cfg.persistent_mode)),
            "persistent_interval": _persistent_interval_val(msg.get("persistent_interval", cfg.persistent_interval), cfg.persistent_interval),
            "persistent_max_rounds": _persistent_max_rounds_val(msg.get("persistent_max_rounds", cfg.persistent_max_rounds), cfg.persistent_max_rounds),
            "intent_filter": bool(msg.get("intent_filter", cfg.intent_filter)),
            "intent_filter_model": str(msg.get("intent_filter_model", cfg.intent_filter_model) or "").strip()[:120],
            "ghost_pill": bool(msg.get("ghost_pill", cfg.ghost_pill)),
            "speech_model": _speech_model(msg.get("speech_model", cfg.speech_model), cfg.speech_model),
            "asr_source": asr.normalize_source(msg.get("asr_source", cfg.asr_source)),
            "asr_language": asr.normalize_language(msg.get("asr_language", cfg.asr_language)),
            "asr_custom_repo": str(msg.get("asr_custom_repo", cfg.asr_custom_repo) or "").strip(),
            "auto_download_asr": bool(msg.get("auto_download_asr", cfg.auto_download_asr)),
        }
        key = (msg.get("api_key") or "").strip()
        if provider not in BACKENDS:
            self._validate_settings_key(provider, changes["base_url"], key)
            if key and not secrets.set_key(provider, key):
                raise RuntimeError(f"Could not save the key for {provider!r} to your credential store")
        if key or provider != cfg.provider:
            # An old in-memory/legacy-config key must not override a freshly stored
            # key or silently cross providers through Config.resolve.
            cfg.api_key = None
        for name, value in changes.items():
            setattr(cfg, name, value)
        if cfg.permission_mode != old_permission_mode:
            self.session_permission_mode = cfg.permission_mode
            self.emit({"type": "permission.changed", "permission_mode": cfg.permission_mode})
        if "persistent_mode" in msg:
            self.session_persistent_mode = cfg.persistent_mode
            self.emit({"type": "persistent.changed", "persistent_mode": cfg.persistent_mode})
        if self.speaker is not None:
            self.speaker.voice = cfg.speaker_voice
            if not cfg.speak_captions:
                self.hush()
        self.save(self.cfg)
        self.on_saved(self.cfg)
        if cfg.ui_language != old_ui_language:
            self.emit({"type": "locale.changed", "ui_language": cfg.ui_language})
        if cfg.ui_theme != old_ui_theme:
            self.emit({"type": "theme.changed", "ui_theme": cfg.ui_theme})
        if cfg.ui_opacity != old_ui_opacity:
            self.emit({"type": "appearance.changed", "ui_opacity": cfg.ui_opacity})
        if cfg.ghost_pill != old_ghost_pill:
            self.emit({"type": "ghost.changed", "ghost_pill": cfg.ghost_pill})
        if cfg.wake_names != old_wake_names:
            self.emit({"type": "wake.changed", "wake_names": cfg.wake_names})
        self._sync_agent_context()
        if (cfg.speech_model, cfg.asr_language, cfg.asr_custom_repo) != old_asr_key and self.recorder is not None:
            self.reload_transcriber()
            if self.transcribe is not None and not self.recording and not self.muted:
                self.listen()
        if cfg.microphone != old_microphone:
            if self.recorder is not None:
                self.recorder.microphone = cfg.microphone
            if self.recording and not self.muted:
                if self.recorder is not None and hasattr(self.recorder, "reload_devices"):
                    self.recorder.reload_devices()
                else:
                    self._end_listening()  # reopen on the newly chosen microphone, no restart needed
            if self.recorder is not None:
                self.recorder.refresh()
            self.listen()
        old, self.agent = self.agent, None  # rebuilt with the new provider
        if old is not None and isinstance(getattr(old, "messages", None), list) and len(old.messages) > 1:
            self._saved_messages = list(old.messages)  # preserve active conversation until New Chat
        if not self.running:  # a running task keeps its client until it finishes
            if old is not None:
                _close(old.client)
            self.prewarm()
        return {"ready": is_ready(self.cfg)}

    def prewarm(self) -> None:
        """Build the agent now and let a slow client (a CLI server) start before the first task."""
        if self.agent is None and is_ready(self.cfg):
            self.agent = self.make_agent(self)
        warm = getattr(getattr(self.agent, "client", None), "warm", None)
        if warm is not None:
            agent = self.agent

            def ahead() -> None:
                try:
                    if self.agent is agent:
                        warm(agent.model, agent.messages, agent.toolbox.schemas())
                finally:
                    if self.agent is not agent and not self.running:  # settings changed meanwhile: leave nothing open
                        _close(agent.client)

            threading.Thread(target=_quietly, args=(ahead,), daemon=True).start()

    def _validate_settings_key(self, provider: str, base_url: str | None, typed_key: str) -> None:
        """Fail closed before saving settings that would relocate a saved credential."""
        cfg = self.cfg
        same_provider = provider == cfg.provider
        preset = PRESETS.get(provider)
        default_url = preset[0] if preset else ""
        # Only the active provider's custom endpoint and another provider's
        # standard endpoint are known to us. A key for any other endpoint is
        # not implicitly authorized for a newly entered address.
        known_url = (cfg.base_url if same_provider else None) or default_url
        new_url = base_url or default_url
        changed_url = new_url.rstrip("/") != known_url.rstrip("/")
        global_key = cfg.api_key or os.environ.get("OPENSKY_API_KEY")
        env_name = preset[2] if preset else None
        env_key = os.environ.get(env_name) if env_name else None
        # Global/legacy keys are not provider-specific, so switching providers
        # with these set is also a credential-boundary change.
        changed_scope = changed_url or (not same_provider and bool(global_key))
        if not changed_scope:
            return
        persisted_key = os.environ.get("OPENSKY_API_KEY") or env_key or secrets.get_key(provider)
        if not typed_key and any(k and k != "not-needed" for k in (cfg.api_key, persisted_key)):
            raise ValueError("Base URL or provider changed. Enter the API key for the new endpoint before saving.")
        env_url = os.environ.get("OPENSKY_BASE_URL")
        env_provider = os.environ.get("OPENSKY_PROVIDER")
        if ((env_url and env_url.rstrip("/") != new_url.rstrip("/"))
                or (env_provider and env_provider != provider)):
            raise ValueError("Environment provider settings would override the new endpoint. Update or remove them and restart before saving.")
        # Environment keys have priority over the keychain, including on restart.
        # A typed key cannot safely take effect if an older env key would win.
        override = os.environ.get("OPENSKY_API_KEY") or env_key
        if typed_key and override and override != typed_key:
            raise ValueError("An environment API key would override the new key. Update or remove it and restart before saving.")

    def _probe_key(self, provider: str, explicit_url: str, typed_key: str) -> str:
        """Never inherit credentials when the dialog points at a different endpoint."""
        if typed_key:
            return typed_key
        active = provider == self.cfg.provider
        preset = PRESETS.get(provider)
        saved_url = (self.cfg.base_url if active else None) or (preset[0] if preset else "")
        if explicit_url and explicit_url.rstrip("/") != saved_url.rstrip("/"):
            return ""
        env_name = preset[2] if preset else None
        return ((self.cfg.api_key if active else None)
                or (os.environ.get("OPENSKY_API_KEY") if active else None)
                or (os.environ.get(env_name) if env_name else None)
                or secrets.get_key(provider) or "")

    def list_models(self, msg: dict) -> list[str]:
        from opensky.llm import list_models

        provider = msg.get("provider")
        if provider in BACKENDS:
            return []
        explicit = _base_url(msg.get("base_url"))
        active = provider == self.cfg.provider
        if explicit:
            base = explicit
        elif active and self.cfg.base_url:  # the active provider's own endpoint, never another provider's
            base = self.cfg.base_url
        else:
            base = PRESETS[provider][0] if provider in PRESETS else ""
        if not base:
            return []
        key = self._probe_key(provider, explicit, (msg.get("api_key") or "").strip())
        return list_models(base, key)

    def test_model(self, msg: dict) -> dict:
        """Probe the selected provider/model/endpoint and return TTFT & total latency."""
        from dataclasses import replace
        from opensky.llm import test_model as run_model_probe

        provider = str(msg.get("provider") or self.cfg.provider).strip()
        if (
            provider not in PRESETS
            and provider not in BACKENDS
            and provider not in LOCAL_PROVIDERS
            and provider != self.cfg.provider
        ):
            raise ValueError(f"unknown provider {provider!r}")
        explicit = (msg.get("base_url") or "").strip()
        active = provider == self.cfg.provider
        base_url = explicit or (self.cfg.base_url if active else None)
        model = (msg.get("model") or "").strip() or (self.cfg.model if active else None)
        # A nonempty sentinel prevents Config.resolve from reloading an unrelated
        # environment/keychain credential when the endpoint was changed in Settings.
        api_key = self._probe_key(provider, explicit, (msg.get("api_key") or "").strip()) or "not-needed"
        probe_cfg = replace(self.cfg, provider=provider, model=model, base_url=base_url, api_key=api_key)
        return run_model_probe(probe_cfg)

    def list_microphones(self, msg: dict) -> list[str]:
        """Input device names for the settings picker; empty when voice support is missing."""
        refresh = bool(msg.get("refresh"))
        try:
            if refresh and self.recorder is not None and hasattr(self.recorder, "reload_devices"):
                self.recorder.reload_devices()
                from opensky.voice import input_devices

                return input_devices(compact=True)
            if not refresh and self.recorder is not None and hasattr(self.recorder, "microphones"):
                return list(self.recorder.microphones())
            from opensky.voice import input_devices

            return input_devices(compact=True, refresh=refresh)
        except Exception:
            log.warning("could not list microphones", exc_info=True)
            return []

    def run_task(self, msg: dict) -> None:
        text = str(msg.get("text", "")).strip()
        if not text:
            return
        self.mark_manual()
        self.hush()
        if self.running:  # said or typed mid-task: it steers the task under way
            self.agent.steer(text)
            self._record_action("steer", text)
            self.emit({"type": "steer", "text": text})
            self.emit({"type": "status", "text": "Got it"})
            return
        answer = self.quick(text)
        if answer is not None:
            with self._history_lock:
                self._history_seq += 1
                self.history.append({
                    "id": self._history_seq,
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                    "user": text,
                    "context": {},
                    "actions": [],
                    "answer": answer,
                    "duration_s": 0.0,
                    "status": "done",
                })
            self.emit({"type": "history.updated"})
            self.emit({"type": "finished", "answer": answer})
            return
        if not is_ready(self.cfg):
            self.emit({"type": "status", "text": "Choose a model in Settings first"})
            self.emit({"type": "finished", "answer": ""})
            return
        if self.agent is None:
            self.agent = self.make_agent(self)
        self.running = True
        self.emit({"type": "working", "on": True})
        context = {k: v for k, v in self.context.items() if k in ("window", "selection")}
        self.context.pop("selection", None)  # only send the selection once
        self._turn_started_mono = time.monotonic()
        with self._history_lock:
            self._history_seq += 1
            turn: dict[str, Any] = {
                "id": self._history_seq,
                "timestamp": datetime.now().strftime("%H:%M:%S"),
                "user": text,
                "context": dict(context),
                "actions": [],
                "answer": "",
                "duration_s": None,
                "status": "running",
            }
            self.history.append(turn)
            self._active_turn = turn
        self.emit({"type": "history.updated"})
        threading.Thread(target=self._work, args=(text, context, turn), daemon=True).start()

    def _work(self, text: str, context: dict, turn: dict[str, Any] | None = None) -> None:
        started, failed, agent = time.monotonic(), False, self.agent
        self.captions = []
        answer = ""
        log.info("task: %s", private(text))
        try:
            self._sync_agent_context()
            next_prompt = text
            rounds = 0
            while True:
                rounds += 1
                max_rounds = _persistent_max_rounds_val(getattr(self.cfg, "persistent_max_rounds", 20))
                interval = (
                    self._persistent_interval
                    if self._persistent_interval is not None
                    else _persistent_interval_val(getattr(self.cfg, "persistent_interval", 2.0))
                )
                raw_answer = self.agent.run(next_prompt, context)
                stopped_now = agent is not None and agent.stop_event.is_set()
                wants_continue = bool(re.search(r"\[CONTINUE\]", raw_answer, re.I))
                answer = re.sub(r"\s*\[CONTINUE\]\s*", " ", raw_answer, flags=re.I).strip() or "Done."
                if wants_continue and self.effective_persistent_mode() and not stopped_now and rounds >= max_rounds:
                    self.emit({"type": "persistent.tick", "round": rounds, "max_rounds": max_rounds, "capped": True})
                    break
                keep_going = (
                    self.effective_persistent_mode()
                    and not stopped_now
                    and rounds < max_rounds
                    and wants_continue
                )
                if not keep_going:
                    break
                self.emit({"type": "say", "text": answer})
                if self.speaks:
                    if not self._speaker_supports_on_line():
                        self.emit({"type": "overlay", "op": "say", "args": {"text": answer}})
                    self.speak(answer)
                else:
                    self.emit({"type": "overlay", "op": "say", "args": {"text": answer}})
                self.emit({"type": "persistent.tick", "round": rounds, "max_rounds": max_rounds, "interval": interval})
                self.emit({"type": "status", "text": f"Persistent mode: round {rounds}/{max_rounds}…"})
                if interval > 0 and agent is not None:
                    if agent.stop_event.wait(interval):
                        break
                if agent is not None and getattr(agent, "paused", False):
                    agent._check_pause()
                if (agent is not None and agent.stop_event.is_set()) or not self.effective_persistent_mode():
                    break
                self._sync_agent_context()
                next_prompt = (
                    "Continue the ongoing task from the current screen state. "
                    "Give a concise progress update and end with [CONTINUE] if the task is still ongoing, "
                    "or omit [CONTINUE] once the task is completely finished."
                )
        except Exception as e:
            log.exception("task failed")
            answer, failed = f"Something went wrong: {e}", True
        finally:
            elapsed = round(time.monotonic() - started, 2)
            log.info("answer after %.1f s: %s", elapsed, private(answer))
            stopped = agent is not None and agent.stop_event.is_set()
            status = "error" if failed else ("stopped" if stopped else "done")
            with self._history_lock:
                target = turn if turn is not None else self._active_turn
                if target is not None:
                    target["answer"] = answer
                    target["duration_s"] = elapsed
                    target["status"] = status
                if self._active_turn is target:
                    self._active_turn = None
            self.running = False
            self.emit({"type": "paused", "on": False})
            if getattr(self, "_pending_new_chat", False):
                self._pending_new_chat = False
                self._conversation_awake = False
                self._saved_messages = None
                with self._history_lock:
                    self.history.clear()
                    self._active_turn = None
                if self.agent is not None:
                    self.agent.reset()
                    self.prewarm()
            if not failed and self.cfg.memory_enabled:
                try:
                    if memory.maybe_remember(text, answer) is not None:
                        self.emit({"type": "memories.updated"})
                except Exception:
                    log.warning("could not save automatic memory", exc_info=True)
            self.emit({"type": "history.updated"})
            self.emit({"type": "working", "on": False})
            self.emit({"type": "finished", "answer": answer})
        if self.speaks and not failed and not self.running and not agent.stop_event.is_set():
            last = closing_caption(answer, self.captions, multilingual=multilingual_voice(self.cfg.speaker_voice))
            if last:
                if not self._speaker_supports_on_line():
                    self.emit({"type": "overlay", "op": "say", "args": {"text": last}})
                self.speak(last)

    @property
    def speaks(self) -> bool:
        return (self.speaker is not None and self.cfg.speak_captions
                and (not self.cfg.speaker_voice.startswith(edge_speech.PREFIX) or self.cfg.edge_tts_consent))

    def _speaker_supports_on_line(self) -> bool:
        if self.speaker is None:
            return False
        import inspect
        try:
            return "on_line" in inspect.signature(self.speaker.say).parameters
        except (TypeError, ValueError):
            return False

    def speak(self, caption: str) -> None:
        stopped = self.agent is not None and self.agent.stop_event.is_set()
        if self.speaks and not stopped:
            if time.monotonic() > self._manual_until and self.is_dnd_active():
                return
            self.captions.append(caption)
            if self._speaker_supports_on_line():
                self.speaker.say(
                    caption,
                    on_line=lambda line: self.emit({"type": "overlay", "op": "say", "args": {"text": line}}),
                )
            else:
                self.speaker.say(caption)

    def tts_models(self, _msg: dict) -> list[dict]:
        active = self._tts_job[0] if self._tts_job else None
        out = []
        for v, pack in tts_models.PACKS.items():
            meta = tts_models.PACK_META.get(v, {})
            out.append({
                "voice": v,
                "size": pack[1],
                "installed": tts_models.installed(v),
                "runtime": tts_models.available(v),
                "downloading": v == active,
                "lang": meta.get("lang", ""),
                "recommended": bool(meta.get("recommended", False)),
                "label_zh": meta.get("label_zh", v),
                "label_en": meta.get("label_en", v),
            })
        return out

    def tts_download(self, msg: dict) -> dict:
        voice = msg.get("voice")
        if voice not in tts_models.PACKS:
            raise ValueError("Unknown local TTS model")
        with self._tts_lock:
            if self._tts_job is not None:
                return {"started": False}
            stop = threading.Event()
            self._tts_job = (voice, stop)

        def run() -> None:
            status, error = "done", ""
            try:
                tts_models.install(voice, stop, lambda done, total: self.emit({
                    "type": "tts.progress", "voice": voice, "status": "downloading",
                    "percent": min(100, int(done * 100 / max(total, 1)))}))
                if self.speaker is None:
                    from opensky.speech import make_speaker
                    self.speaker = make_speaker(self.cfg)
            except tts_models.Cancelled:
                status = "cancelled"
            except Exception as exc:
                status, error = "error", str(exc)
            finally:
                with self._tts_lock:
                    self._tts_job = None
                self.emit({"type": "tts.progress", "voice": voice, "status": status, "error": error})

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def tts_cancel(self, _msg: dict) -> dict:
        with self._tts_lock:
            if self._tts_job is None:
                return {"cancelled": False}
            self._tts_job[1].set()
        return {"cancelled": True}

    def tts_delete(self, msg: dict) -> dict:
        voice = msg.get("voice")
        if voice not in tts_models.PACKS:
            raise ValueError("Unknown local TTS model")
        with self._tts_lock:
            if self._tts_job is not None and self._tts_job[0] == voice:
                self._tts_job[1].set()
        deleted = tts_models.delete(voice)
        return {"deleted": deleted, "tts_models": self.tts_models({})}

    def preview_voice(self, msg: dict) -> None:
        """The user picks a voice in Settings: let them hear it, saved or not."""
        raw_voice = str(msg.get("voice") or self.cfg.speaker_voice or "")
        try:
            voice = _voice(msg.get("voice"), self.cfg.speaker_voice)
        except ValueError as exc:
            self.emit({"type": "preview", "voice": raw_voice, "state": "error", "error": str(exc)})
            raise
        if voice.startswith(edge_speech.PREFIX) and msg.get("online_confirmed") is not True:
            return
        if voice in tts_models.PACKS and not tts_models.installed(voice):
            self.emit({"type": "preview", "voice": voice, "state": "error", "error": "Local TTS model is not downloaded yet."})
            return
        if self.speaker is None:
            from opensky.speech import make_speaker
            self.speaker = make_speaker(self.cfg)
        if self.speaker is None:
            self.emit({"type": "preview", "voice": voice, "state": "error", "error": "No speech backend is available on this PC."})
            return
        on_state = lambda state: self.emit({"type": "preview", "voice": voice, "state": state})
        on_error = lambda err: self.emit({"type": "preview", "voice": voice, "state": "error", "error": err})
        import inspect
        try:
            if "on_error" in inspect.signature(self.speaker.preview).parameters:
                self.speaker.preview(voice, on_state, on_error=on_error)
            else:
                self.speaker.preview(voice, on_state)
        except Exception as exc:
            self.emit({"type": "preview", "voice": voice, "state": "error", "error": str(exc) or exc.__class__.__name__})

    def hush(self, _msg: dict | None = None) -> None:
        if self.speaker is not None:
            self.speaker.hush()

    def pause_task(self, _msg: dict) -> None:
        if not self.running or self.agent is None:
            return
        pause_fn = getattr(self.agent, "pause", None)
        if pause_fn is not None:
            pause_fn()
        self.hush()
        self.emit({"type": "paused", "on": True})
        self.emit({"type": "status", "text": "Paused"})

    def resume_task(self, _msg: dict) -> None:
        if not self.running or self.agent is None:
            return
        resume_fn = getattr(self.agent, "resume", None)
        if resume_fn is not None:
            resume_fn()
        self.emit({"type": "paused", "on": False})
        self.emit({"type": "status", "text": "Continuing…"})

    def stop(self, msg: dict) -> None:
        if not self.running:
            return
        if self.agent is not None:
            self.agent.stop()  # first, so speak() refuses a caption that arrives before the hush
        self.hush()
        self._confirm_ok = False
        self._confirm.set()
        self.emit({"type": "paused", "on": False})
        self.emit({"type": "status", "text": msg.get("why") or "Stopped"})

    def confirm_answer(self, msg: dict) -> None:
        if not self.asking:
            return
        if self._desktop_review_id and msg.get("review_id") != self._desktop_review_id:
            return
        self._confirm_ok = msg.get("ok") is True
        self._confirm.set()

    def voice_start(self, _msg: dict) -> None:
        """The mic button or the shortcut: listen, and take the next sentence as meant for OpenSky."""
        self.mark_manual()
        self.hush()
        self.wake()
        self.listen()
        if not self.running:  # a task is about to be said: have the model's connection open by then
            self.prewarm()

    def wake(self) -> None:
        self.awake_until = time.monotonic() + AWAKE_SECONDS

    def cancel_wake_capture(self, _msg: dict, *, timed_out: bool = False) -> None:
        self._capture_revision += 1
        self.awake_until = 0.0
        if self.wake_capture:
            self.wake_capture = False
            self.emit({"type": "voice.capture", "on": False, "timed_out": timed_out})

    def _voice_unavailable_message(self) -> str:
        from opensky import voice

        if self._voice_starting:
            return "Voice is starting. Please wait for the microphone and speech model."
        if voice.packages_installed():
            err = voice.last_init_error()
            if err:
                return f"Audio driver is not ready yet ({err}). Retrying automatically…"
            return "Audio driver is initializing. Please wait a moment and try again."
        return 'Voice needs: pip install "opensky[voice]"'

    def listen(self) -> None:
        """Open the microphone for good: every sentence is heard until the user mutes it."""
        if self._voice_starting and not self._listen_lock.acquire(blocking=False):
            self.muted = False
            self.emit({"type": "status", "text": "Voice is starting. Please wait for the microphone and speech model."})
            return
        if self._voice_starting:
            try:
                self._listen()
            finally:
                self._listen_lock.release()
            return
        with self._listen_lock:  # the watchdog and a settings save can both ask at once
            self._listen()

    def _listen(self) -> None:
        self.muted = False
        if self.recording:
            return
        if self._voice_starting and (self.recorder is None or self.transcribe is None):
            self.emit({"type": "status", "text": "Voice is starting. Please wait for the microphone and speech model."})
            return
        if self.recorder is None:
            self.emit({"type": "status", "text": self._voice_unavailable_message()})
            return
        if self.transcribe is None and not self._enrolling_voiceprint:
            self.emit({"type": "status", "text": "Download a speech model in Settings to use voice"})
            return
        self.early = None  # nothing heard before this start belongs to its first sentence
        self.recording = True
        self.emit({"type": "recording", "on": True})
        if hasattr(self.recorder, "microphone"):
            self.recorder.microphone = self.cfg.microphone
        try:
            self.recorder.start(on_level=lambda level: self.emit({"type": "level", "value": round(level, 3)}),
                                on_done=self._sentence_done, continuous=True, on_pause=self._paused)
        except Exception as e:  # no microphone, or saved device disconnected: fall back to system default once
            if self.cfg.microphone and hasattr(self.recorder, "microphone"):
                try:
                    self.recorder.microphone = ""
                    self.recorder.start(on_level=lambda level: self.emit({"type": "level", "value": round(level, 3)}),
                                        on_done=self._sentence_done, continuous=True, on_pause=self._paused)
                    self.mic_error = None
                    return
                except Exception:
                    pass
            self.recording = False
            self.emit({"type": "recording", "on": False})
            if str(e) != self.mic_error:
                self.emit({"type": "error", "text": f"Could not open the microphone: {e}"})
            self.mic_error = str(e)
            return
        self.mic_error = None

    def check_microphone(self, now: float) -> None:
        """Keep always-on listening alive: reopen the microphone after it was unplugged, the PC slept, or it failed to open."""
        if self.wake_capture and now > self.awake_until:
            self.cancel_wake_capture({}, timed_out=True)
        if self._voice_starting or self.muted:
            return
        if self.recorder is None:
            from opensky import voice

            if now < self._next_audio_retry or not voice.packages_installed():
                return
            self._next_audio_retry = now + voice.REFRESH_COOLDOWN
            _wire_voice(self)
            if self.recorder is None or self.transcribe is None:
                return
            self.listen()
            return
        if self.transcribe is None:
            return
        stalled = False
        if self.recording:
            stream_ok = getattr(self.recorder, "stream_active", True)
            if stream_ok and now - self.recorder.heard_at < MIC_STALL_SECONDS:
                return
            log.warning("microphone stream inactive/stalled (%.1f s); reconnecting", now - self.recorder.heard_at)
            stalled = True
            self._end_listening()
        try:
            self.recorder.refresh(force=stalled)
        except TypeError:
            self.recorder.refresh()
        self.listen()

    def voice_stop(self, msg: dict) -> None:
        """Stop listening; transcribe and run the last words, unless the user cancelled."""
        with self._listen_lock:
            self._voice_stop(msg)

    def _voice_stop(self, msg: dict) -> None:
        self.hush()
        self.muted = True
        self.cancel_wake_capture({})
        self.early = None
        if not self.recording:
            return
        self.recording = False
        wav = self.recorder.stop()
        self.emit({"type": "recording", "on": False})
        if msg.get("cancel"):
            return
        self.wake()  # the last words before the mic button are meant for OpenSky
        threading.Thread(target=self._hear, args=(wav,), daemon=True).start()

    def _paused(self, wav: bytes, version: int) -> None:
        """The speaker paused: transcribe now, so the text is ready if that was the end of the sentence."""
        if self._enrolling_voiceprint or self.transcribe is None:
            return
        early: Future = Future()
        self.early = (version, early)
        try:
            early.set_result(self.transcribe(wav))
        except Exception as e:
            early.set_exception(e)

    def _sentence_done(self) -> None:
        """The speaker finished: act on that sentence while the microphone keeps listening for the next."""
        if not self.recording:
            return
        early, self.early = self.early, None
        current = early is not None and early[0] == self.recorder.version  # nothing said since that pause
        wav = self.recorder.take()
        threading.Thread(target=self._hear, args=(wav, True, early[1] if current else None), daemon=True).start()

    def _end_listening(self) -> None:
        with self._listen_lock:
            self.early = None  # a pause transcript from this session must not carry over a restart
            if self.recording:
                self.recording = False
                self.recorder.stop()
                self.emit({"type": "recording", "on": False})

    def wake_pattern(self) -> re.Pattern[str]:
        return build_wake_pattern(parse_wake_names(self.cfg.wake_names))

    def quit_pattern(self) -> re.Pattern[str]:
        return build_quit_pattern(parse_wake_names(self.cfg.wake_names))

    def _is_addressed_to_me(self, text: str) -> bool:
        """Experimental gate: return True if *text* is directed at ClearSky, False if side-chat."""
        if self.intent_classifier is not None:
            try:
                return bool(self.intent_classifier(text))
            except Exception:
                log.exception("custom intent_classifier failed; failing open")
                return True
        recent: list[tuple[str, str]] = []
        with self._history_lock:
            for turn in self.history[-2:]:
                if turn.prompt:
                    recent.append(("user", turn.prompt))
                if turn.answer:
                    recent.append(("assistant", turn.answer))
        names = ["ClearSky", "OpenSky", "小天"] + parse_wake_names(self.cfg.wake_names)
        try:
            return llm.classify_addressed_to_assistant(
                self.cfg,
                text,
                assistant_names=names,
                recent_turns=recent,
                running=self.running,
            )
        except Exception:
            log.warning("intent_filter classification failed; failing open", exc_info=True)
            return True

    def _hear(self, wav: bytes, listening: bool = False, early: Future | None = None) -> None:
        revision = self._capture_revision
        if self._enrolling_voiceprint:
            self._enrolling_voiceprint = False
            try:
                info = voiceprint.enroll_wav(wav)
                self.emit({"type": "voiceprint.enrolled", "ok": True, **info})
            except Exception as e:
                self.emit({"type": "voiceprint.enrolled", "ok": False, "error": str(e), **voiceprint.status()})
            return
        if self.cfg.voiceprint_enabled and voiceprint.is_enrolled():
            matched, score = voiceprint.verify_wav(wav, threshold=self.cfg.voiceprint_threshold)
            if not matched:
                log.info("voiceprint mismatch (score=%.3f < %.2f); ignoring", score, self.cfg.voiceprint_threshold)
                return
        if self.transcribe is None:
            return
        try:
            text = early.result() if early is not None else self.transcribe(wav)
        except Exception as e:
            log.exception("transcription failed")
            self.emit({"type": "error", "text": f"Could not transcribe: {e}"})
            return
        if revision != self._capture_revision:
            return  # a cancelled command may have finished transcribing in the background
        if not text:  # silence, or noise
            if not listening:
                self.emit({"type": "status", "text": "I didn't catch that"})
            return
        log.info("heard: %s", private(text))
        if self.quit_pattern().match(text):
            self.quit()
            return
        if self.asking:  # a review is open: yes or no answers it, anything else waits for the next turn
            if self._desktop_review_id:
                return  # high-impact tools require the decision for the currently visible card
            answer = YES.match(text) or NO.match(text)
            if answer is None:
                self.run_task({"text": text})
                return
            rest = text[answer.end():].strip(" ,.!?，。！？、")
            if NO.match(text) and rest:  # "no, write to Alex": deny, and say what to do instead
                self.run_task({"text": rest})
            self.confirm_answer({"ok": bool(YES.match(text))})
            return
        now_mono = time.monotonic()
        if not self.running and now_mono > self._manual_until and self.is_dnd_active():
            return  # Do Not Disturb / fullscreen app active: do not interrupt unless manually summoned
        explicit_wake = False
        if not self.running and self.cfg.wake_word and now_mono > self.awake_until:
            if not self._conversation_awake:
                match = self.wake_pattern().match(text)
                if match is None:  # not said to OpenSky
                    return
                explicit_wake = True
                text = match.group(1).strip()
                if not text:  # stay on the existing stream; no second recorder or hotkey is needed
                    self.wake()
                    self.wake_capture = True
                    self.emit({"type": "summon", "label": "", "voice": True})
                    return
                self.emit({"type": "summon", "label": "", "voice": True})
            else:
                # Conversation already started via wake word: no need to repeat it, but strip if spoken.
                match = self.wake_pattern().match(text)
                if match is not None:
                    explicit_wake = True
                    if match.group(1).strip():
                        text = match.group(1).strip()
        elif self.wake_pattern().match(text) is not None:
            explicit_wake = True
        if (
            self.cfg.intent_filter
            and listening
            and not explicit_wake
            and not self.wake_capture
            and now_mono > self._manual_until
            and now_mono > self.awake_until
        ):
            if not self._is_addressed_to_me(text):
                log.info("intent_filter ignored side-chat: %s", private(text))
                self.emit({"type": "intent.ignored", "text": text})
                return
        self.cancel_wake_capture({})
        self._conversation_awake = True
        self.emit({"type": "transcript", "text": text})
        self.run_task({"text": text})  # a new task, or a change to the running one

    def quit(self) -> None:
        """The user said to close OpenSky: stop work, close the microphone, and tell the app to quit."""
        self._conversation_awake = False
        self.stop({"why": "Closing"})
        self.hush()
        self.muted = True
        self._end_listening()
        self.emit({"type": "quit"})

    def new_chat(self, msg: dict) -> None:
        if self.running:
            if msg.get("force"):
                self._pending_new_chat = True
                self.stop({"why": "New chat"})
            return
        self._conversation_awake = False
        self._saved_messages = None
        with self._history_lock:
            self.history.clear()
            self._active_turn = None
        if self.agent is not None:
            self.agent.reset()
            self.prewarm()
        self.emit({"type": "history.updated"})

    def _context_summary(self) -> list[dict[str, Any]]:
        messages = getattr(self.agent, "messages", None)
        if not isinstance(messages, list):
            return []
        summary: list[dict[str, Any]] = []
        for item in messages:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            content = item.get("content")
            has_image = False
            if isinstance(content, str):
                text = content
            elif isinstance(content, list):
                parts: list[str] = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    ptype = part.get("type")
                    if ptype == "text" and part.get("text"):
                        parts.append(str(part["text"]))
                    elif ptype in ("image_url", "image"):
                        has_image = True
                text = "\n".join(parts)
            else:
                text = ""
            if len(text) > 2000:
                text = text[:2000] + "…"
            entry: dict[str, Any] = {
                "role": role,
                "text": text,
                "has_image": has_image,
            }
            raw_calls = item.get("tool_calls")
            if isinstance(raw_calls, list) and raw_calls:
                calls: list[dict[str, str]] = []
                for call in raw_calls:
                    if not isinstance(call, dict):
                        continue
                    fn = call.get("function") if isinstance(call.get("function"), dict) else {}
                    name = str(fn.get("name") or call.get("name") or "")
                    args = str(fn.get("arguments") or "")
                    if len(args) > 600:
                        args = args[:600] + "…"
                    calls.append({"name": name, "arguments": args})
                if calls:
                    entry["tool_calls"] = calls
            if item.get("tool_call_id"):
                entry["tool_call_id"] = str(item["tool_call_id"])
            summary.append(entry)
        return summary

    def get_history(self, _msg: dict) -> dict:
        with self._history_lock:
            turns = [
                {
                    "id": t["id"],
                    "timestamp": t["timestamp"],
                    "user": t["user"],
                    "context": dict(t["context"]),
                    "actions": [dict(a) for a in t["actions"]],
                    "answer": t["answer"],
                    "duration_s": t["duration_s"],
                    "status": t["status"],
                }
                for t in self.history
            ]
        return {
            "turns": turns,
            "context_messages": self._context_summary(),
            "running": self.running,
        }

    # -- called by the agent thread --------------------------------------------

    def ask(self, description: str) -> bool:
        """Blocks the agent until the user presses Allow or Deny."""
        self._confirm.clear()
        self._confirm_ok = False
        self._desktop_review_id = uuid4().hex if safety.requires_desktop_review(description.partition("(")[0]) else ""
        self.asking = True
        self.emit({"type": "confirm", "text": description, "review_id": self._desktop_review_id})
        try:
            self._confirm.wait(CONFIRM_TIMEOUT)
        finally:
            self.asking = False
            self._desktop_review_id = ""
        return self._confirm_ok and not (self.agent and self.agent.stop_event.is_set())


    # -- ASR model management --------------------------------------------------

    def reload_transcriber(self) -> bool:
        """Load the configured ASR model if installed locally (or cloud), falling back to any installed local model."""
        transcribe_fn, warm_fn, label = asr.make_transcriber(self.cfg)
        if transcribe_fn is None:
            for spec in asr.CATALOG.values():
                if spec.engine in ("cloud", "custom") or spec.id == asr.normalize_model_id(self.cfg.speech_model):
                    continue
                if asr.runtime_available(spec.id) and asr.is_installed(spec.id):
                    self.cfg.speech_model = spec.id
                    transcribe_fn, warm_fn, label = asr.make_transcriber(self.cfg)
                    if transcribe_fn is not None:
                        log.info("auto-selected installed ASR model: %s", spec.id)
                        try:
                            self.save(self.cfg)
                        except Exception:
                            pass
                        break
        self.transcribe = transcribe_fn
        self.emit({"type": "asr.readiness", "asr_ready": self.recorder is not None and transcribe_fn is not None, "voice_starting": self._voice_starting})
        if transcribe_fn is None:
            log.info("speech to text not ready: %s", label)
            return False
        log.info("speech to text: %s", label)
        if warm_fn is not None:
            threading.Thread(target=_quietly, args=(warm_fn,), daemon=True).start()
        return True

    def list_asr_models(self, _msg: dict) -> list[dict]:
        return asr.list_models(self.cfg, self._asr_downloading)

    def download_asr_model(self, msg: dict) -> dict:
        mid = _speech_model(msg.get("model", self.cfg.speech_model), self.cfg.speech_model)
        source = asr.normalize_source(msg.get("source", self.cfg.asr_source))
        custom_repo = str(msg.get("custom_repo", self.cfg.asr_custom_repo) or "").strip()
        with self._asr_lock:
            if self._asr_downloading is not None:
                return {"started": False, "model": self._asr_downloading}
            cancel = threading.Event()
            self._asr_cancel = cancel
            self._asr_downloading = mid

        def _run() -> None:
            last_emit = 0.0

            def on_progress(done: int, total: int, filename: str) -> None:
                nonlocal last_emit
                now = time.monotonic()
                if now - last_emit < 0.12 and done < total:
                    return
                last_emit = now
                pct = min(100, int(done * 100 / total)) if total > 0 else 0
                self.emit({
                    "type": "asr.progress",
                    "model": mid,
                    "status": "downloading",
                    "done": done,
                    "total": total,
                    "percent": pct,
                    "file": filename,
                })

            self.emit({"type": "asr.progress", "model": mid, "status": "downloading", "done": 0, "total": 0, "percent": 0, "file": ""})
            try:
                asr.download_model(mid, source=source, custom_repo=custom_repo, on_progress=on_progress, cancel=cancel)
                changed = (
                    asr.normalize_model_id(self.cfg.speech_model) != mid
                    or self.cfg.asr_source != source
                    or (custom_repo and self.cfg.asr_custom_repo != custom_repo)
                )
                self.cfg.speech_model = mid
                self.cfg.asr_source = source
                if custom_repo:
                    self.cfg.asr_custom_repo = custom_repo
                if changed:
                    try:
                        self.save(self.cfg)
                    except Exception:
                        log.warning("could not persist downloaded speech model", exc_info=True)
                self.emit({"type": "asr.progress", "model": mid, "status": "done", "done": 1, "total": 1, "percent": 100, "file": ""})
                if self.reload_transcriber() and self.recorder is not None and not self.recording and not self.muted:
                    self.listen()
            except Exception as e:
                if cancel.is_set():
                    self.emit({"type": "asr.progress", "model": mid, "status": "cancelled", "error": ""})
                else:
                    log.warning("ASR download failed for %s: %s", mid, e)
                    self.emit({"type": "asr.progress", "model": mid, "status": "error", "error": str(e)})
            finally:
                with self._asr_lock:
                    self._asr_downloading = None
                    self._asr_cancel = None

        threading.Thread(target=_run, daemon=True).start()
        return {"started": True, "model": mid}

    def cancel_asr_download(self, _msg: dict) -> dict:
        with self._asr_lock:
            if self._asr_cancel is None:
                return {"cancelled": False}
            self._asr_cancel.set()
            return {"cancelled": True}

    def delete_asr_model(self, msg: dict) -> dict:
        mid = _speech_model(msg.get("model", self.cfg.speech_model), self.cfg.speech_model)
        custom_repo = str(msg.get("custom_repo", self.cfg.asr_custom_repo) or "").strip()
        with self._asr_lock:
            if self._asr_downloading == mid and self._asr_cancel is not None:
                self._asr_cancel.set()
        deleted = asr.delete_model(mid, custom_repo)
        if mid == asr.normalize_model_id(self.cfg.speech_model):
            self.reload_transcriber()
        return {"deleted": deleted, "models": asr.list_models(self.cfg, self._asr_downloading)}

    # -- voiceprint management -------------------------------------------------

    def voiceprint_status(self, _msg: dict) -> dict:
        return {**voiceprint.status(), "enrolling": self._enrolling_voiceprint}

    def voiceprint_enroll(self, _msg: dict) -> dict:
        if self.recorder is None:
            raise RuntimeError(self._voice_unavailable_message())
        self._enrolling_voiceprint = True
        if not self.recording:
            self.listen()
        return {**voiceprint.status(), "enrolling": self._enrolling_voiceprint}

    def voiceprint_cancel(self, _msg: dict) -> dict:
        self._enrolling_voiceprint = False
        return {**voiceprint.status(), "enrolling": False}

    def voiceprint_clear(self, _msg: dict) -> dict:
        self._enrolling_voiceprint = False
        deleted = voiceprint.clear_profile()
        return {"deleted": deleted, **voiceprint.status(), "enrolling": False}

    # -- memory & skills management --------------------------------------------

    def list_memories(self, _msg: dict) -> list[dict]:
        return memory.list_memories()

    def delete_memory(self, msg: dict) -> dict:
        mid = str(msg.get("memory_id") or (msg.get("id") if isinstance(msg.get("id"), str) else ""))
        deleted = memory.delete_memory(mid)
        return {"deleted": deleted, "memories": memory.list_memories()}

    def clear_memories(self, _msg: dict) -> dict:
        count = memory.clear_memories()
        return {"cleared": count, "memories": []}

    def _build_extra_context(self) -> str:
        extra_parts: list[str] = []
        title = str(getattr(self.cfg, "user_title", "") or "").strip()
        if title:
            extra_parts.append(
                f'User preference: address the user as "{title}" naturally when replying or speaking.'
            )
        if self.effective_persistent_mode():
            extra_parts.append(
                "Persistent mode is ON: if the user's task is ongoing or continuous "
                "(such as monitoring, waiting for a process/build/download, or multi-stage execution), "
                "report your brief progress and end your reply with the exact marker [CONTINUE] so you automatically "
                "continue checking/working. Omit [CONTINUE] only when the task is completely done or needs user input."
            )
        if self.cfg.memory_enabled:
            mem_block = memory.format_for_prompt()
            if mem_block:
                extra_parts.append(mem_block)
        skill_block = skills.format_for_prompt()
        if skill_block:
            extra_parts.append(skill_block)
        return "\n\n".join(extra_parts)

    def assistant_name(self) -> str:
        names = parse_wake_names(self.cfg.wake_names)
        return names[0] if names else "ClearSky"

    def default_system_prompt(self) -> str:
        from opensky.agent import default_system_prompt
        return default_system_prompt(self.assistant_name())

    def _sync_agent_context(self) -> None:
        if self.agent is not None and hasattr(self.agent, "update_extra_context"):
            self.agent.update_extra_context(
                self._build_extra_context(),
                assistant_name=self.assistant_name(),
                system_prompt=self.cfg.system_prompt,
                instructions=self.cfg.instructions,
            )

    def list_skills(self, _msg: dict) -> dict:
        return {"skills": skills.list_skills(), "skills_dir": str(skills.skills_dir())}

    def reload_skills(self, _msg: dict) -> dict:
        items = skills.list_skills()
        self._sync_agent_context()
        payload = {"skills": items, "skills_dir": str(skills.skills_dir()), "count": len(items)}
        self.emit({"type": "skills.updated", **payload})
        return payload

    def import_skill(self, msg: dict) -> dict:
        item = skills.import_skill(
            source_path=str(msg.get("path", "")),
            content=str(msg.get("content", "")),
            name=str(msg.get("name", "")),
        )
        self._sync_agent_context()
        items = skills.list_skills()
        self.emit({"type": "skills.updated", "skills": items, "skills_dir": str(skills.skills_dir()), "count": len(items)})
        return {"skill": item, "skills": items, "skills_dir": str(skills.skills_dir())}

    def toggle_skill(self, msg: dict) -> dict:
        sid = str(msg.get("skill_id") or (msg.get("id") if isinstance(msg.get("id"), str) else ""))
        item = skills.toggle_skill(sid, bool(msg.get("enabled", True)))
        self._sync_agent_context()
        items = skills.list_skills()
        self.emit({"type": "skills.updated", "skills": items, "skills_dir": str(skills.skills_dir()), "count": len(items)})
        return {"skill": item, "skills": items}

    def delete_skill(self, msg: dict) -> dict:
        sid = str(msg.get("skill_id") or (msg.get("id") if isinstance(msg.get("id"), str) else ""))
        deleted = skills.delete_skill(sid)
        self._sync_agent_context()
        items = skills.list_skills()
        self.emit({"type": "skills.updated", "skills": items, "skills_dir": str(skills.skills_dir()), "count": len(items)})
        return {"deleted": deleted, "skills": items}

    def skills_prompt(self, msg: dict) -> dict:
        loc = str(msg.get("locale") or self.cfg.ui_language or "zh-CN")
        return {"prompt": skills.agent_import_prompt(loc), "skills_dir": str(skills.skills_dir())}

    def _rebuild_agent_if_idle(self) -> None:
        old, self.agent = self.agent, None
        if old is not None and isinstance(getattr(old, "messages", None), list) and len(old.messages) > 1:
            self._saved_messages = list(old.messages)
        if not self.running:
            if old is not None:
                getattr(old.client, "close", lambda: None)()
            self.prewarm()


COMMANDS: dict[str, Callable[[Engine, dict], Any]] = {
    "hello": Engine.hello,
    "settings.get": Engine.get_settings,
    "settings.save": Engine.save_settings,
    "models.list": Engine.list_models,
    "model.test": Engine.test_model,
    "microphones.list": Engine.list_microphones,
    "asr.models": Engine.list_asr_models,
    "asr.download": Engine.download_asr_model,
    "asr.cancel": Engine.cancel_asr_download,
    "asr.delete": Engine.delete_asr_model,
    "voiceprint.status": Engine.voiceprint_status,
    "voiceprint.enroll": Engine.voiceprint_enroll,
    "voiceprint.cancel": Engine.voiceprint_cancel,
    "voiceprint.clear": Engine.voiceprint_clear,
    "memories.list": Engine.list_memories,
    "memories.delete": Engine.delete_memory,
    "memories.clear": Engine.clear_memories,
    "skills.list": Engine.list_skills,
    "skills.reload": Engine.reload_skills,
    "skills.import": Engine.import_skill,
    "skills.toggle": Engine.toggle_skill,
    "skills.delete": Engine.delete_skill,
    "skills.prompt": Engine.skills_prompt,
    "task.run": Engine.run_task,
    "task.pause": Engine.pause_task,
    "task.resume": Engine.resume_task,
    "task.stop": Engine.stop,
    "task.confirm": Engine.confirm_answer,
    "permission.set": Engine.set_permission_mode,
    "persistent.set": Engine.set_persistent_mode,
    "chat.new": Engine.new_chat,
    "chat.history": Engine.get_history,
    "voice.start": Engine.voice_start,
    "voice.stop": Engine.voice_stop,
    "voice.cancel": Engine.cancel_wake_capture,
    "voice.preview": Engine.preview_voice,
    "tts.download": Engine.tts_download,
    "tts.cancel": Engine.tts_cancel,
    "tts.delete": Engine.tts_delete,
    "tts.models": Engine.tts_models,
    "voice.hush": Engine.hush,
}


def _wire_voice(engine: Engine) -> None:
    """Attach the microphone and load the configured ASR model without unsolicited background downloads."""
    from opensky import voice

    if not voice.available():
        return
    engine.recorder = voice.Recorder(engine.cfg.microphone)
    engine.recorder.quiet_seconds = voice.SENTENCE_QUIET_SECONDS
    if engine.speaker is not None:
        engine.recorder.deaf = lambda: engine.speaker.speaking
        engine.recorder.on_barge_in = engine.speaker.mute_to_captions
    if not engine.reload_transcriber() and engine.cfg.auto_download_asr:
        engine.download_asr_model({"model": engine.cfg.speech_model})


def _close(client) -> None:
    getattr(client, "close", lambda: None)()  # a CLI that runs once per step has nothing to close


def _quietly(fn: Callable[[], Any]) -> None:
    try:
        fn()
    except Exception:  # the first task reports it properly
        log.warning("warm-up failed", exc_info=True)


class JsonOverlay:
    """The overlay as the agent sees it; every call becomes an event for the shell to draw."""

    def __init__(
        self,
        emit: Emit,
        on_say: Callable[[str], None] = lambda text: None,
        speaks_line_sync: Callable[[], bool] = lambda: False,
    ) -> None:
        self.emit = emit
        self.on_say = on_say
        self.speaks_line_sync = speaks_line_sync

    def _send(self, op: str, **args) -> None:
        self.emit({"type": "overlay", "op": op, "args": args})

    def point(self, x, y, label):
        self._send("point", x=x, y=y, label=label)

    def annotate(self, shape, geom, text, color):
        self._send("annotate", shape=shape, geom=geom, text=text, color=color)

    def say(self, text):
        if self.speaks_line_sync():
            self.on_say(text)
            return
        self._send("say", text=text)
        self.on_say(text)

    def clear(self):
        self._send("clear")

    def pulse(self, x, y):
        self._send("pulse", x=x, y=y)

    def move(self, x, y):
        self._send("move", x=x, y=y)

    def style(self, background, color):
        self._send("style", background=background, color=color)


def _stdout_emitter() -> Emit:
    lock = threading.Lock()
    out = sys.stdout

    def emit(event: dict) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with lock:
            out.write(line + "\n")
            out.flush()

    return emit


def serve() -> int:
    """Run the engine on stdin/stdout until the shell closes stdin."""
    from opensky import commands
    from opensky import context as ctx
    from opensky.actions import Executor
    from opensky.agent import Agent
    from opensky import elements, safety
    from opensky.elements import make_reader
    from opensky.llm import make_client
    from opensky.logs import setup_logging
    from opensky.monitor import InputMonitor
    from opensky.screen import capture, enable_dpi_awareness
    from opensky.speech import make_speaker
    from opensky.tools import ToolBox

    setup_logging()
    enable_dpi_awareness()  # capture, input and overlay all agree on physical pixels
    sys.stdout.reconfigure(encoding="utf-8")
    emit = _stdout_emitter()
    cfg = load_config()
    executor = Executor(cfg.mouse_speed)
    toolbox = ToolBox(
        executor,
        capture=lambda: capture(cfg.screenshot_max_width, cfg.grid and not toolbox.relative),
        overlay=JsonOverlay(
            emit,
            on_say=lambda text: engine.speak(text),
            speaks_line_sync=lambda: engine.speaks and engine._speaker_supports_on_line(),
        ),
        reader=make_reader(),
    )

    def make_agent(engine: Engine) -> Agent:
        _, model, _ = engine.cfg.resolve()
        executor.mouse_speed = engine.cfg.mouse_speed
        toolbox.relative = engine.cfg.relative_coordinates()
        previous = engine.agent

        def confirm(description: str) -> bool:
            with monitor.paused():
                handle = ctx.foreground_handle()
                ok = engine.ask(description)
                ctx.focus_handle(handle)  # after a Deny too: the agent's next keys must not land in the bar
            return ok

        perm_mode = engine.effective_permission_mode()
        agent = Agent(
            make_client(engine.cfg), model, toolbox, max_steps=engine.cfg.max_steps,
            keep_screenshots=engine.cfg.keep_screenshots, settle_seconds=engine.cfg.settle_seconds,
            confirm=confirm, confirm_all=perm_mode == "approve",
            permission_mode=perm_mode, risky_words=engine.cfg.risky_words,
            disabled_default_risky_words=engine.cfg.disabled_default_risky_words,
            on_event=engine.on_agent_event,
            assistant_name=engine.assistant_name(),
            system_prompt=engine.cfg.system_prompt,
            instructions=engine.cfg.instructions,
            extra_context=engine._build_extra_context(),
        )
        prior_msgs = previous.messages if previous is not None else engine._saved_messages
        if prior_msgs and len(prior_msgs) > 1:  # same conversation, current system prompt
            agent.messages = [agent.messages[0], *prior_msgs[1:]]
        return agent

    engine = Engine(cfg, emit, make_agent, is_fullscreen=ctx.is_fullscreen_app)
    recall = commands.Recall()

    def quick(text: str) -> str | None:
        """Open an app, or run an everyday command, at once and without the model."""
        from opensky.apps import quick_open

        if engine.effective_permission_mode() == "approve":
            return None
        hit = quick_open(text)
        if hit is not None:
            name, program = hit
            emit({"type": "tool", "text": f"open({name})"})
            try:
                executor.open(program)
            except Exception as e:
                return f"Could not open {name}: {e}"
            return f"Opened {name}."
        command = recall.parse(text, time.monotonic())
        if command is None:
            return press_named(text)
        emit({"type": "tool", "text": command.done})
        if ctx.opensky_in_front():  # the bar took the keyboard to show the last answer; these keys are for the app
            ctx.focus_handle(engine.context.get("handle"))
        try:
            commands.run(command, executor)
        except Exception as e:
            return f"Could not do that: {e}"
        return command.done

    def press_named(text: str) -> str | None:
        """"Click Save", "open the File menu": press the one control on screen with that name, without the model."""
        if toolbox.reader is None or elements.SAID.match(text.strip()) is None:
            return None
        screen, handle = elements.primary_screen(), engine.context.get("handle")
        try:  # the app in front; when that is OpenSky's own bar, the app it was summoned over
            listed = toolbox.reader.read(screen) or (toolbox.reader.read(screen, handle) if handle else [])
            el = elements.match(text, listed)
        except Exception:
            log.warning("could not read the controls on screen", exc_info=True)
            return None
        perm = engine.effective_permission_mode()
        custom_words = safety.parse_risky_words(engine.cfg.risky_words)
        if el is None:
            return None
        if perm != "unrestricted" and safety.risky_control(elements.describe(el), custom_words):
            return None
        emit({"type": "tool", "text": f"press {elements.describe(el)}"})
        x, y = el.center
        toolbox.overlay.pulse(x, y)
        try:
            if toolbox.reader.press(el) is None:
                executor.click(x, y)
        except Exception as e:
            return f"Could not press {el.name}: {e}"
        return f"Pressed {el.name}."

    engine.quick = quick
    engine.speaker = make_speaker(cfg)

    def on_hotkey() -> None:
        if engine.running:
            engine.stop({"why": "Stopped"})
            return
        context = {"window": ctx.active_window_title(), "handle": ctx.foreground_handle()}
        if engine.cfg.grab_selection:
            context["selection"] = ctx.grab_selection()
        engine.context = context
        label = [f"In: {context['window'][:60]}"] if context.get("window") else []
        if context.get("selection"):
            label.append(f"Selection: {len(context['selection'])} chars")
        emit({"type": "summon", "label": "  ".join(label)})
        engine.voice_start({})  # the shortcut wakes OpenSky: the next sentence needs no "Sky"

    def on_takeover(seconds: float) -> None:
        if engine.running and engine.agent is not None:
            engine.agent.hold(seconds)

    monitor = InputMonitor(cfg.hotkey, executor, on_hotkey=on_hotkey, on_stop=lambda why: engine.stop({"why": why}),
                           on_takeover=on_takeover, mouse_interrupt=cfg.mouse_interrupt)

    # Focus goes back to the user's app before the agent acts; Esc and mouse watch it.
    original_work = engine._work

    def work(text: str, context: dict, *args: Any) -> None:
        ctx.focus_handle(engine.context.get("handle"))
        monitor.arm()
        try:
            original_work(text, context, *args)
        finally:
            monitor.disarm()

    engine._work = work  # type: ignore[method-assign]

    def on_saved(saved: Config) -> None:
        if saved.hotkey != monitor.hotkey:
            monitor.stop()
            monitor.hotkey = saved.hotkey
            monitor.start()

    engine.on_saved = on_saved
    monitor.start()
    engine._voice_starting = True
    emit({"type": "ready", **engine.hello({})})

    def start_voice() -> None:
        # Windows audio device discovery/open can block in PortAudio or a driver.
        # Never block the JSON-lines command loop on it, including Settings.
        try:
            _wire_voice(engine)
        finally:
            engine._voice_starting = False
        if not engine.muted and engine.recorder is not None and engine.transcribe is not None:
            engine.listen()
        engine.emit({
            "type": "asr.readiness",
            "asr_ready": engine.recorder is not None and engine.transcribe is not None,
            "voice_starting": False,
        })

    def prewarm_settings() -> None:
        # Pre-populate slow Windows PowerShell voice enumeration so opening Settings is instant.
        windows_tts.voices()

    def watch_microphone() -> None:
        while True:
            time.sleep(1)
            engine.check_microphone(time.monotonic())

    threading.Thread(target=lambda: _quietly(start_voice), name="voice-startup", daemon=True).start()
    threading.Thread(target=lambda: _quietly(prewarm_settings), name="settings-prewarm", daemon=True).start()
    threading.Thread(target=watch_microphone, daemon=True).start()
    threading.Thread(target=lambda: _quietly(engine.prewarm), name="provider-startup", daemon=True).start()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message_type = json.loads(line).get("type")
        except (ValueError, AttributeError):
            message_type = None
        if message_type in ("microphones.list", "model.test", "models.list"):
            threading.Thread(target=engine.handle_line, args=(line,), daemon=True).start()
        else:
            engine.handle_line(line)
    monitor.stop()
    return 0
