"""User configuration, stored as JSON in ~/.opensky/config.json."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def config_dir() -> Path:
    return Path(os.environ.get("OPENSKY_HOME", Path.home() / ".opensky"))


def config_file() -> Path:
    return config_dir() / "config.json"


# provider -> (base_url, default model, env var holding the API key)
# Every one of these speaks the OpenAI-compatible Chat Completions API, so any
# model with vision and tool calling works. Providers not listed here still work
# as custom providers: `opensky init --provider <name> --base-url <url> --model <id>`.
PRESETS: dict[str, tuple[str, str, str | None]] = {
    "openai": ("https://api.openai.com/v1", "gpt-4.1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1/", "claude-sonnet-5-5", "ANTHROPIC_API_KEY"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai/",
        "gemini-2.5-flash",
        "GEMINI_API_KEY",
    ),
    "xai": ("https://api.x.ai/v1", "grok-4", "XAI_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "meta-llama/llama-4-scout-17b-16e-instruct", "GROQ_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "mistral-medium-latest", "MISTRAL_API_KEY"),
    "together": ("https://api.together.xyz/v1", "Qwen/Qwen2.5-VL-72B-Instruct", "TOGETHER_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4.1", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1", "qwen3-vl:8b-instruct", None),
    "lmstudio": ("http://localhost:1234/v1", "local-model", None),
    "fireworks": ("https://api.fireworks.ai/inference/v1", "accounts/fireworks/models/llama4-maverick-instruct-basic", "FIREWORKS_API_KEY"),
    "deepinfra": ("https://api.deepinfra.com/v1/openai", "meta-llama/Llama-4-Maverick-17B-128E-Instruct-FP8", "DEEPINFRA_API_KEY"),
    "github": ("https://models.github.ai/inference", "openai/gpt-4.1", "GITHUB_TOKEN"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "nvidia/nemotron-3.5-super-vl-120b-a12b", "NVIDIA_API_KEY"),
}

# Printed (and shown in Settings) as the quickest way in: a free key, no card.
FREE_TIER_HINT = {
    "gemini": "free tier at aistudio.google.com/apikey",
    "nvidia": "free credits at build.nvidia.com",
    "github": "free with a GitHub account at models.github.ai",
}


# Models that give positions from 0 to 1000 across the screenshot, whatever they are told.
RELATIVE_MODELS = re.compile(r"qwen-?3-?vl", re.I)


@dataclass
class Config:
    provider: str = "openai"
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None

    hotkey: str = "<ctrl>+<alt>+<space>"
    max_steps: int = 30
    screenshot_max_width: int = 1280
    grid: bool = True
    coordinates: str = "auto"  # how the model gives positions: "pixels", "relative" (0 to 1000), or by its name
    settle_seconds: float = 1.5  # most time to wait for the screen to settle after acting
    keep_screenshots: int = 2

    mouse_speed: float = 0.0  # seconds per move of the user's pointer; 0 = instant, the overlay cursor shows the way
    confirm_all_actions: bool = False
    permission_mode: str = "auto"  # "approve", "auto", "full", or "unrestricted"
    risky_words: str = ""  # comma/newline-separated custom risky words
    disabled_default_risky_words: str = ""  # comma/newline-separated built-in risky words unlocked & removed
    mouse_interrupt: bool = True
    grab_selection: bool = True
    wake_word: bool = False  # True: with no task running, act only on sentences that start with a wake name
    wake_names: str = ""  # comma-separated custom wake names / assistant aliases (e.g. "小天, 贾维斯")
    user_title: str = ""  # how ClearSky addresses the user (e.g. "先生", "老板", "船长")
    voiceprint_enabled: bool = False  # True: verify speaker against local ~/.opensky/voiceprint.json
    voiceprint_threshold: float = 0.65  # cosine similarity threshold (0.40..0.90)
    microphone: str = ""  # input device name; empty means the system default microphone
    system_prompt: str = ""  # optional custom system prompt overriding the built-in default
    instructions: str = ""  # the user's own rules, added to every task
    edge_tts_consent: bool = False  # Explicit permission to send captions to the online Edge service
    speak_captions: bool = False  # say on-screen captions out loud, when the speak extra is installed
    speaker_voice: str = "alba"  # a Pocket TTS voice; Settings lists them
    ui_language: str = "auto"  # interface language: "auto", "zh-CN", or "en-US"
    ui_theme: str = "auto"  # color theme: "auto", "light", or "dark"
    ui_opacity: float = 1.0  # floating bar opacity (0.40..1.00)
    dnd_enabled: bool = False  # enable quiet-hours Do Not Disturb
    dnd_start: str = "22:00"  # HH:MM start of quiet hours
    dnd_end: str = "08:00"  # HH:MM end of quiet hours
    dnd_fullscreen: bool = False  # suppress proactive interruptions when a fullscreen app is active
    memory_enabled: bool = False  # opt in to storing and reusing preferences across sessions
    persistent_mode: bool = False  # True: ongoing tasks auto-continue after reporting progress until finished/stopped
    persistent_interval: float = 2.0  # seconds between auto-continue rounds in persistent mode
    persistent_max_rounds: int = 20  # safety cap on consecutive auto-continue rounds
    intent_filter: bool = False  # Experimental: classify whether passive speech is a command to ClearSky or side-chat with others
    intent_filter_model: str = ""  # optional lightweight model id for faster intent classification
    ghost_pill: bool = False  # True: working floating pill is semi-transparent and click-through

    stt_model: str = "whisper-1"
    speech_model: str = "sensevoice-small-int8"  # local ASR model id, "whisper", "parakeet", "custom", or "cloud"
    asr_source: str = "modelscope"  # download source: "modelscope", "hf_mirror", or "huggingface"
    asr_language: str = "auto"  # recognition language: "auto", "zh", "en", "yue", "ja", "ko"
    asr_custom_repo: str = ""  # optional custom ModelScope/HuggingFace repo id or local folder path
    auto_download_asr: bool = False  # False avoids repeated failed background downloads on startup
    stt_base_url: str | None = None
    stt_api_key: str | None = None

    def resolve(self) -> tuple[str, str, str]:
        """Return (base_url, model, api_key) after applying presets and env vars.

        Providers in PRESETS use their preset endpoint and default model. Anything
        else (a custom provider, e.g. a private OpenAI-compatible endpoint) takes
        its base URL and model from the config file, both of which are required.
        """
        from opensky.bridges import BACKENDS

        if self.provider in BACKENDS:  # the vendor's CLI signs in; no key, its own default model
            return "", self.model or "", "subscription"
        preset = PRESETS.get(self.provider)
        if preset is None:
            base = self.base_url or ""
            model = self.model or ""
            if not base:
                raise ValueError(
                    f"Set `base_url` for custom provider {self.provider!r}: "
                    f"opensky init --provider {self.provider!r} --base-url <url>"
                )
            if not model:
                raise ValueError(
                    f"Set `model` for custom provider {self.provider!r}: "
                    f"opensky init --provider {self.provider!r} --model <id>"
                )
            key = (
                self.api_key
                or os.environ.get("OPENSKY_API_KEY")
                or _keychain(self.provider)
                or "not-needed"
            )
            return base, model, key
        base, model, env = preset
        key = (
            self.api_key
            or os.environ.get("OPENSKY_API_KEY")
            or (os.environ.get(env) if env else None)
            or _keychain(self.provider)
            or "not-needed"
        )
        model = self.model or model
        if not model:
            raise ValueError(f"Set `model` for provider {self.provider!r}: opensky init --model <id>")
        return self.base_url or base, model, key

    def relative_coordinates(self) -> bool:
        if self.coordinates in ("pixels", "relative"):
            return self.coordinates == "relative"
        return RELATIVE_MODELS.search(self.resolve()[1]) is not None

    def resolve_stt(self) -> tuple[str, str]:
        base, _, key = self.resolve()
        return self.stt_base_url or base, self.stt_api_key or _keychain("stt") or key


def _keychain(name: str) -> str | None:
    from opensky.secrets import get_key

    return get_key(name)


_ENV_OVERRIDES = {
    "OPENSKY_PROVIDER": "provider",
    "OPENSKY_MODEL": "model",
    "OPENSKY_BASE_URL": "base_url",
}


def load_config(path: Path | None = None) -> Config:
    path = path or config_file()
    data: dict = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    if "permission_mode" not in data and data.get("confirm_all_actions") is True:
        data["permission_mode"] = "approve"
    known = {f.name for f in fields(Config)}
    cfg = Config(**{k: v for k, v in data.items() if k in known})
    for env, attr in _ENV_OVERRIDES.items():
        if os.environ.get(env):
            setattr(cfg, attr, os.environ[env])
    return cfg


def save_config(cfg: Config, path: Path | None = None) -> Path:
    path = path or config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Secrets never get written by us; keep keys in environment variables.
    data = {k: v for k, v in asdict(cfg).items() if k not in ("api_key", "stt_api_key")}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path
