"""Unified local and cloud Automatic Speech Recognition (ASR) registry, downloader, and runtime.

Supports:
- sherpa-onnx models: SenseVoice Small (INT8, multilingual with strong Chinese), Paraformer Zh (INT8)
- faster-whisper models: Whisper Large-v3 Turbo, Small, Base (stored locally, never silently downloaded)
- onnx-asr model: NVIDIA Parakeet TDT 0.6B v3 (delegated to parakeet.py)
- Custom ModelScope / HuggingFace repo or local folder path
- Cloud STT via the configured OpenAI-compatible provider

Downloads support ModelScope, HF-Mirror, and HuggingFace sources with timeouts, retries,
HTTP Range resume, progress callbacks, and cooperative cancellation.
"""

from __future__ import annotations

import importlib.util
import io
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from opensky import parakeet
from opensky.config import config_dir

if TYPE_CHECKING:
    from opensky.config import Config

log = logging.getLogger("opensky.asr")

SOURCES = ("modelscope", "hf_mirror", "huggingface")
LANGUAGES = ("auto", "zh", "en", "yue", "ja", "ko")
SAMPLE_RATE = 16000
CHUNK = 1 << 20
TIMEOUT_SECONDS = 30
MAX_RETRIES = 3
USER_AGENT = "OpenSky/0.3"
THREADS = min(4, os.cpu_count() or 4)

ProgressCallback = Callable[[int, int, str], None]


@dataclass(frozen=True)
class ASRModelSpec:
    id: str
    name: str
    engine: str  # "sherpa-sensevoice" | "sherpa-paraformer" | "faster-whisper" | "parakeet" | "custom" | "cloud"
    size_mb: int
    languages: tuple[str, ...]
    folder_name: str = ""
    hf_repo: str = ""
    ms_repo: str = ""
    files: tuple[str, ...] = ()
    recommended: bool = False


CATALOG: dict[str, ASRModelSpec] = {
    "sensevoice-small-int8": ASRModelSpec(
        id="sensevoice-small-int8",
        name="SenseVoice Small (INT8)",
        engine="sherpa-sensevoice",
        size_mb=230,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="sensevoice-small-int8",
        hf_repo="csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        ms_repo="k2-fsa/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17",
        files=("model.int8.onnx", "tokens.txt"),
        recommended=True,
    ),
    "paraformer-zh-int8": ASRModelSpec(
        id="paraformer-zh-int8",
        name="Paraformer Zh (INT8)",
        engine="sherpa-paraformer",
        size_mb=230,
        languages=("zh", "en"),
        folder_name="paraformer-zh-int8",
        hf_repo="csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09",
        ms_repo="k2-fsa/sherpa-onnx-paraformer-zh-2024-03-09",
        files=("model.int8.onnx", "tokens.txt"),
    ),
    "whisper-large-v3-turbo": ASRModelSpec(
        id="whisper-large-v3-turbo",
        name="Whisper Large-v3 Turbo",
        engine="faster-whisper",
        size_mb=810,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="whisper-large-v3-turbo",
        hf_repo="mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        ms_repo="Systran/faster-whisper-large-v3-turbo",
        files=("config.json", "model.bin", "tokenizer.json", "vocabulary.json", "preprocessor_config.json"),
    ),
    "whisper-small": ASRModelSpec(
        id="whisper-small",
        name="Whisper Small",
        engine="faster-whisper",
        size_mb=480,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="whisper-small",
        hf_repo="Systran/faster-whisper-small",
        ms_repo="Systran/faster-whisper-small",
        files=("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"),
    ),
    "whisper-base": ASRModelSpec(
        id="whisper-base",
        name="Whisper Base",
        engine="faster-whisper",
        size_mb=145,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="whisper-base",
        hf_repo="Systran/faster-whisper-base",
        ms_repo="Systran/faster-whisper-base",
        files=("config.json", "model.bin", "tokenizer.json", "vocabulary.txt"),
    ),
    "parakeet": ASRModelSpec(
        id="parakeet",
        name="Parakeet TDT 0.6B v3",
        engine="parakeet",
        size_mb=670,
        languages=("en",),
        folder_name="parakeet-tdt-0.6b-v3-int8",
        hf_repo=parakeet.REPO,
        ms_repo=parakeet.REPO,
        files=tuple(parakeet.FILES.keys()),
    ),
    "custom": ASRModelSpec(
        id="custom",
        name="Custom Model",
        engine="custom",
        size_mb=0,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="custom",
    ),
    "cloud": ASRModelSpec(
        id="cloud",
        name="Cloud STT (API)",
        engine="cloud",
        size_mb=0,
        languages=("auto", "zh", "en", "yue", "ja", "ko"),
        folder_name="",
    ),
}

ALIASES = {
    "whisper": "whisper-base",
    "sensevoice": "sensevoice-small-int8",
    "paraformer": "paraformer-zh-int8",
}


def normalize_model_id(model_id: str | None) -> str:
    raw = (model_id or "").strip()
    if not raw:
        return "sensevoice-small-int8"
    return ALIASES.get(raw, raw)


def normalize_source(source: str | None) -> str:
    raw = (source or "").strip().lower()
    return raw if raw in SOURCES else "modelscope"


def normalize_language(language: str | None) -> str:
    raw = (language or "").strip().lower()
    return raw if raw in LANGUAGES else "auto"


def models_root() -> Path:
    return Path(os.environ.get("OPENSKY_MODELS_DIR", config_dir() / "models"))


def _safe_slug(repo: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", repo.strip()).strip("_") or "custom"


def model_dir(model_id: str, custom_repo: str = "") -> Path:
    mid = normalize_model_id(model_id)
    if mid == "parakeet":
        return parakeet.folder()
    if mid == "custom":
        repo = (custom_repo or "").strip()
        if repo and os.path.isdir(repo):
            return Path(repo)
        return models_root() / "custom" / _safe_slug(repo)
    spec = CATALOG.get(mid)
    if spec is None:
        raise ValueError(f"Unknown speech model: {model_id!r}")
    return models_root() / spec.folder_name


def sherpa_available() -> bool:
    return importlib.util.find_spec("sherpa_onnx") is not None


def whisper_available() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def runtime_available(model_id: str) -> bool:
    mid = normalize_model_id(model_id)
    spec = CATALOG.get(mid)
    if spec is None:
        return False
    if spec.engine in ("sherpa-sensevoice", "sherpa-paraformer"):
        return sherpa_available()
    if spec.engine == "faster-whisper":
        return whisper_available()
    if spec.engine == "parakeet":
        return parakeet.runtime_available()
    if spec.engine == "custom":
        return sherpa_available() or whisper_available()
    if spec.engine == "cloud":
        return True
    return False


def _detect_folder_kind(folder: Path) -> str | None:
    if not folder.is_dir():
        return None
    if (folder / "tokens.txt").is_file() and (
        (folder / "model.int8.onnx").is_file() or (folder / "model.onnx").is_file()
    ):
        name = folder.name.lower()
        if "paraformer" in name:
            return "sherpa-paraformer"
        return "sherpa-sensevoice"
    if (folder / "model.bin").is_file() and (folder / "config.json").is_file():
        return "faster-whisper"
    return None


def is_installed(model_id: str, custom_repo: str = "") -> bool:
    mid = normalize_model_id(model_id)
    spec = CATALOG.get(mid)
    if spec is None:
        return False
    if spec.engine == "cloud":
        return True
    if spec.engine == "parakeet":
        return parakeet.installed()
    if spec.engine == "custom":
        repo = (custom_repo or "").strip()
        if not repo:
            return False
        return _detect_folder_kind(model_dir(mid, repo)) is not None
    folder = model_dir(mid)
    if not folder.is_dir():
        return False
    return all((folder / name).is_file() and (folder / name).stat().st_size > 0 for name in spec.files)


def candidate_urls(hf_repo: str, ms_repo: str, filename: str, source: str = "modelscope") -> list[str]:
    src = normalize_source(source)
    urls: list[str] = []
    if src == "modelscope":
        if ms_repo:
            urls.append(f"https://www.modelscope.cn/models/{ms_repo}/resolve/master/{filename}")
        if hf_repo:
            urls.append(f"https://hf-mirror.com/{hf_repo}/resolve/main/{filename}")
    elif src == "hf_mirror":
        if hf_repo:
            urls.append(f"https://hf-mirror.com/{hf_repo}/resolve/main/{filename}")
    else:
        if hf_repo:
            urls.append(f"https://huggingface.co/{hf_repo}/resolve/main/{filename}")
    return urls


def _default_opener(url: str, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS)


def _response_total_bytes(response: Any, existing: int, status: int) -> int:
    headers = getattr(response, "headers", None)
    if headers is None:
        return 0
    content_range = headers.get("Content-Range") if hasattr(headers, "get") else None
    if content_range and "/" in content_range:
        tail = content_range.rsplit("/", 1)[1].strip()
        if tail.isdigit():
            return int(tail)
    content_length = headers.get("Content-Length") if hasattr(headers, "get") else None
    if content_length and str(content_length).isdigit():
        length = int(content_length)
        return existing + length if status == 206 else length
    return 0


def download_file(
    urls: list[str],
    dest: Path,
    *,
    opener: Callable | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    cancel: threading.Event | None = None,
) -> int:
    """Download a single file with retries, HTTP Range resume, and source fallback."""
    if not urls:
        raise ValueError("No download URLs available")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    if opener is not None:
        last_err: Exception | None = None
        for url in urls:
            try:
                with opener(url) as response, open(part, "wb") as out:
                    done = 0
                    total = _response_total_bytes(response, 0, getattr(response, "status", 200))
                    while chunk := response.read(CHUNK):
                        if cancel is not None and cancel.is_set():
                            raise RuntimeError("Download cancelled")
                        out.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            on_progress(done, total)
                part.replace(dest)
                return done
            except RuntimeError:
                part.unlink(missing_ok=True)
                raise
            except Exception as e:
                part.unlink(missing_ok=True)
                last_err = e
        raise RuntimeError(f"Failed to download {dest.name}: {last_err}") from last_err

    last_err = None
    for url in urls:
        for attempt in range(MAX_RETRIES):
            if cancel is not None and cancel.is_set():
                part.unlink(missing_ok=True)
                raise RuntimeError("Download cancelled")
            existing = part.stat().st_size if part.is_file() else 0
            headers = {"Range": f"bytes={existing}-"} if existing > 0 else {}
            try:
                with _default_opener(url, headers) as response:
                    status = getattr(response, "status", 200)
                    mode = "ab" if existing > 0 and status == 206 else "wb"
                    done = existing if mode == "ab" else 0
                    total = _response_total_bytes(response, existing, status)
                    with open(part, mode) as out:
                        while chunk := response.read(CHUNK):
                            if cancel is not None and cancel.is_set():
                                raise RuntimeError("Download cancelled")
                            out.write(chunk)
                            done += len(chunk)
                            if on_progress:
                                on_progress(done, total)
                part.replace(dest)
                return done
            except RuntimeError:
                part.unlink(missing_ok=True)
                raise
            except urllib.error.HTTPError as e:
                if e.code == 416 and part.is_file() and part.stat().st_size > 0:
                    size = part.stat().st_size
                    part.replace(dest)
                    return size
                last_err = e
                if e.code in (401, 403, 404):
                    log.warning("download %s returned HTTP %d from %s; trying next source", dest.name, e.code, url)
                    break  # non-retryable on this host, try next fallback URL
                log.warning("download %s attempt %d/%d failed: %s", dest.name, attempt + 1, MAX_RETRIES, e)
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(min(2**attempt, 4))
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = e
                log.warning("download %s attempt %d/%d failed: %s", dest.name, attempt + 1, MAX_RETRIES, e)
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(min(2**attempt, 4))
    raise RuntimeError(f"Failed to download {dest.name}: {last_err}") from last_err


def _discover_custom_files(repo: str, source: str, opener: Callable | None = None) -> tuple[str, list[str]]:
    """Probe common sherpa-onnx or faster-whisper file sets for a custom repo."""
    # Try HuggingFace/HF-Mirror tree API if available, otherwise fall back to common file layouts.
    api_host = "https://huggingface.co" if source == "huggingface" else "https://hf-mirror.com"
    api_url = f"{api_host}/api/models/{repo}"
    try:
        ctx = opener(api_url) if opener is not None else _default_opener(api_url)
        with ctx as resp:
            info = json.loads(resp.read().decode("utf-8"))
        siblings = [s.get("rfilename", "") for s in info.get("siblings", []) if isinstance(s, dict)]
        if "tokens.txt" in siblings and ("model.int8.onnx" in siblings or "model.onnx" in siblings):
            model_file = "model.int8.onnx" if "model.int8.onnx" in siblings else "model.onnx"
            return "sherpa", [model_file, "tokens.txt"]
        if "model.bin" in siblings and "config.json" in siblings:
            wanted = [
                f
                for f in ("config.json", "model.bin", "tokenizer.json", "vocabulary.json", "vocabulary.txt", "preprocessor_config.json")
                if f in siblings
            ]
            return "whisper", wanted
    except Exception:
        pass
    if "whisper" in repo.lower():
        return "whisper", ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]
    return "sherpa", ["model.int8.onnx", "tokens.txt"]


def download_model(
    model_id: str,
    *,
    source: str = "modelscope",
    custom_repo: str = "",
    on_progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    opener: Callable | None = None,
) -> Path:
    """Download all files for the chosen speech model into the local models directory."""
    mid = normalize_model_id(model_id)
    src = normalize_source(source)
    spec = CATALOG.get(mid)
    if spec is None:
        raise ValueError(f"Unknown speech model: {model_id!r}")

    if spec.engine == "cloud":
        return models_root()

    if spec.engine == "parakeet":
        parakeet.install(opener=opener, source=src, on_progress=on_progress, cancel=cancel)
        return parakeet.folder()

    if spec.engine == "custom":
        repo = (custom_repo or "").strip()
        if not repo:
            raise ValueError("Set a custom model repo (e.g. org/repo) or local folder path first")
        if os.path.isdir(repo):
            path = Path(repo)
            if _detect_folder_kind(path) is None:
                raise ValueError(f"Local folder {repo!r} does not contain a supported sherpa-onnx or faster-whisper model")
            if on_progress:
                on_progress(1, 1, path.name)
            return path
        if "/" not in repo:
            raise ValueError("Custom repo must be in 'owner/name' format or an existing local folder path")
        _, files = _discover_custom_files(repo, src, opener=opener)
        folder = model_dir(mid, repo)
        folder.mkdir(parents=True, exist_ok=True)
        for idx, name in enumerate(files):
            dest = folder / name
            if dest.is_file() and dest.stat().st_size > 0:
                continue
            urls = candidate_urls(repo, repo, name, src)

            def _cb(done: int, total: int, _name: str = name, _idx: int = idx) -> None:
                if on_progress:
                    est_total = total if total > 0 else max(done, 1)
                    on_progress(done, est_total, _name)

            download_file(urls, dest, opener=opener, on_progress=_cb, cancel=cancel)
        return folder

    folder = model_dir(mid)
    folder.mkdir(parents=True, exist_ok=True)
    total_estimate = max(spec.size_mb * 1024 * 1024, 1)
    done_before = sum((folder / f).stat().st_size for f in spec.files if (folder / f).is_file())

    for name in spec.files:
        dest = folder / name
        if dest.is_file() and dest.stat().st_size > 0:
            continue
        urls = candidate_urls(spec.hf_repo, spec.ms_repo, name, src)

        def _cb(file_done: int, file_total: int, _name: str = name, _base: int = done_before) -> None:
            if on_progress:
                overall_total = max(total_estimate, _base + file_total, _base + file_done)
                on_progress(_base + file_done, overall_total, _name)

        written = download_file(urls, dest, opener=opener, on_progress=_cb, cancel=cancel)
        done_before += written
        if on_progress:
            on_progress(done_before, max(total_estimate, done_before), name)
    return folder


def delete_model(model_id: str, custom_repo: str = "") -> bool:
    """Delete a downloaded model directory under models_root(). Returns True if anything was removed."""
    mid = normalize_model_id(model_id)
    spec = CATALOG.get(mid)
    if spec is None or spec.engine == "cloud":
        return False
    target = model_dir(mid, custom_repo)
    root = models_root().resolve()
    try:
        resolved = target.resolve()
    except OSError:
        return False
    # Safety: never delete arbitrary external directories specified as a local custom path.
    if root not in resolved.parents and resolved != root:
        return False
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=False)
    return True


def list_models(cfg: Config | None = None, active_download: str | None = None) -> list[dict[str, Any]]:
    """Return status metadata for all registered speech models."""
    custom_repo = cfg.asr_custom_repo if cfg is not None else ""
    active = normalize_model_id(active_download) if active_download else None
    out: list[dict[str, Any]] = []
    for spec in CATALOG.values():
        path = ""
        if spec.engine != "cloud":
            try:
                path = str(model_dir(spec.id, custom_repo))
            except ValueError:
                path = ""
        out.append(
            {
                "id": spec.id,
                "name": spec.name,
                "engine": spec.engine,
                "size_mb": spec.size_mb,
                "languages": list(spec.languages),
                "installed": is_installed(spec.id, custom_repo),
                "runtime_available": runtime_available(spec.id),
                "recommended": spec.recommended,
                "downloading": active == spec.id,
                "path": path,
            }
        )
    return out


# -- transcribers --------------------------------------------------------------


def _read_wav_float32(wav: bytes) -> tuple[int, Any]:
    import numpy as np

    with wave.open(io.BytesIO(wav), "rb") as w:
        sr = w.getframerate() or SAMPLE_RATE
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    return sr, pcm.astype(np.float32) / 32768.0


class SherpaTranscriber:
    """CPU speech-to-text via sherpa-onnx (SenseVoice or Paraformer)."""

    def __init__(self, folder: Path, kind: str = "sherpa-sensevoice", language: str = "auto") -> None:
        self.folder = Path(folder)
        self.kind = kind
        self.language = normalize_language(language)
        self.name = self.folder.name
        self._recognizer: Any = None
        self._lock = threading.Lock()

    def _model_file(self) -> Path:
        int8 = self.folder / "model.int8.onnx"
        if int8.is_file():
            return int8
        full = self.folder / "model.onnx"
        if full.is_file():
            return full
        raise FileNotFoundError(f"No ONNX model file found in {self.folder}")

    def load(self) -> Any:
        with self._lock:
            if self._recognizer is None:
                import sherpa_onnx

                model_path = str(self._model_file())
                tokens_path = str(self.folder / "tokens.txt")
                if self.kind == "sherpa-paraformer":
                    self._recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
                        paraformer=model_path,
                        tokens=tokens_path,
                        num_threads=THREADS,
                        provider="cpu",
                    )
                else:
                    lang = "" if self.language == "auto" else self.language
                    self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                        model=model_path,
                        tokens=tokens_path,
                        language=lang,
                        use_itn=True,
                        num_threads=THREADS,
                        provider="cpu",
                    )
            return self._recognizer

    def warm(self) -> None:
        import numpy as np

        rec = self.load()
        stream = rec.create_stream()
        stream.accept_waveform(SAMPLE_RATE, np.zeros(SAMPLE_RATE // 2, dtype=np.float32))
        rec.decode_stream(stream)

    def transcribe(self, wav: bytes) -> str:
        sr, samples = _read_wav_float32(wav)
        if samples.size < sr // 4:
            return ""
        rec = self.load()
        stream = rec.create_stream()
        stream.accept_waveform(sr, samples)
        rec.decode_stream(stream)
        return (stream.result.text or "").strip()


def make_transcriber(cfg: Config) -> tuple[Callable[[bytes], str] | None, Callable[[], None] | None, str]:
    """Build (transcribe_fn, warm_fn, label) for the configured ASR model without triggering downloads.

    Returns (None, None, reason) if the selected local model is not yet installed or its runtime is missing.
    """
    from opensky import voice

    mid = normalize_model_id(cfg.speech_model)
    spec = CATALOG.get(mid)
    if spec is None:
        return None, None, f"unknown speech model {cfg.speech_model!r}"

    if spec.engine == "cloud":
        from opensky.llm import make_stt_client

        def cloud(wav: bytes) -> str:
            return voice.transcribe(make_stt_client(cfg), cfg.stt_model, wav)

        return cloud, None, "cloud"

    if not runtime_available(mid):
        return None, None, f"runtime for {spec.name} is not installed"

    if not is_installed(mid, cfg.asr_custom_repo):
        return None, None, f"{spec.name} is not downloaded yet"

    if spec.engine == "parakeet":
        model = parakeet.Parakeet()
        return model.transcribe, model.warm, model.name

    folder = model_dir(mid, cfg.asr_custom_repo)
    kind = _detect_folder_kind(folder) if spec.engine == "custom" else spec.engine
    if kind in ("sherpa-sensevoice", "sherpa-paraformer"):
        transcriber = SherpaTranscriber(folder, kind=kind, language=cfg.asr_language)
        return transcriber.transcribe, transcriber.warm, spec.name

    if kind == "faster-whisper":
        whisper = voice.LocalWhisper(str(folder), language=cfg.asr_language)
        return whisper.transcribe, whisper.warm, spec.name

    return None, None, f"unsupported model folder {folder}"
