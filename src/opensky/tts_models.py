"""Downloadable offline CPU TTS models from official sherpa-onnx releases.

Supports both sherpa-onnx OfflineTts (recommended, zero extra deps beyond opensky[voice],
supports Chinese, bilingual zh/en, and English) and PiperVoice fallback for Piper packs.
"""
from __future__ import annotations

import atexit
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Any

from opensky.config import config_dir

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
MATCHA_VOCODER_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "vocoder-models/vocos-22khz-univ.onnx"
)
MATCHA_VOCODER_NAME = "vocos-22khz-univ.onnx"

# voice_id -> (archive_root_name, exact_bytes, pinned_sha256_or_empty)
PACKS: dict[str, tuple[str, int, str]] = {
    "local:zh-CN:MeloTTS": ("vits-melo-tts-zh_en", 167_006_755, ""),
    "local:zh-CN:Huayan": ("vits-piper-zh_CN-huayan-medium", 67_255_926, ""),
    "local:zh-CN:Baker": (
        "matcha-icefall-zh-baker",
        75_447_964,
        "5708a0b818481bc1b3c00c5a6af60b59f37729ae21465aeeb10384a534414ef3",
    ),
    "local:en-US:Lessac": (
        "vits-piper-en_US-lessac-medium-int8",
        20_969_179,
        "f1c6d0295cf16087b05f80fdca5b44daca5cd78e2c425d419a42ba34929805f9",
    ),
    "local:en-US:Amy": (
        "vits-piper-en_US-amy-medium",
        67_223_746,
        "9a5d1fc497f85e8022b785bff5f8105203b1e33099ee6265203efc70b0cb0264",
    ),
    "local:en-US:Ryan": (
        "vits-piper-en_US-ryan-medium",
        67_213_100,
        "c546af78b6395b4e7c4ce1ed899438b64426a362f5d4ec5fecd090ded9ad7505",
    ),
}

PACK_META: dict[str, dict[str, Any]] = {
    "local:zh-CN:MeloTTS": {
        "lang": "zh-en",
        "recommended": True,
        "label_zh": "MeloTTS（中英双语 · 推荐）",
        "label_en": "MeloTTS (ZH+EN · Recommended)",
    },
    "local:zh-CN:Huayan": {
        "lang": "zh-CN",
        "recommended": True,
        "label_zh": "Huayan（中文女声 · 轻量）",
        "label_en": "Huayan (Chinese Female)",
    },
    "local:zh-CN:Baker": {
        "lang": "zh-CN",
        "recommended": False,
        "label_zh": "Matcha Baker（中文女声）",
        "label_en": "Matcha Baker (Chinese)",
    },
    "local:en-US:Lessac": {
        "lang": "en-US",
        "recommended": False,
        "label_zh": "Lessac（英语 · 超轻量）",
        "label_en": "Lessac (English · Compact)",
    },
    "local:en-US:Amy": {
        "lang": "en-US",
        "recommended": False,
        "label_zh": "Amy（英语女声）",
        "label_en": "Amy (English Female)",
    },
    "local:en-US:Ryan": {
        "lang": "en-US",
        "recommended": False,
        "label_zh": "Ryan（英语男声）",
        "label_en": "Ryan (English Male)",
    },
}

MAX_UNPACKED = 600 * 1024 * 1024
MAX_ARCHIVE = 350 * 1024 * 1024
USER_AGENT = "OpenSky/0.3"

_TTS_CACHE: dict[str, Any] = {}
_TTS_CACHE_LOCK = threading.Lock()
_VERIFIED_SHERPA: set[str] = set()


class Cancelled(Exception):
    pass


def folder(voice: str) -> Path:
    return config_dir() / "tts-models" / PACKS[voice][0]


def has_sherpa() -> bool:
    return importlib.util.find_spec("sherpa_onnx") is not None


def has_piper() -> bool:
    return (
        importlib.util.find_spec("piper_tts") is not None
        or importlib.util.find_spec("piper") is not None
    )


def _sherpa_major() -> int:
    try:
        import sherpa_onnx

        ver = str(getattr(sherpa_onnx, "__version__", "1.0.0")).split(".")[0]
        return int(ver)
    except Exception:
        return 1


def _is_piper_pack(p: Path) -> bool:
    return bool(list(p.glob("*.onnx.json"))) and not (p / "lexicon.txt").is_file()


def available(voice: str | None = None) -> bool:
    base_ok = all(importlib.util.find_spec(dep) is not None for dep in ("sounddevice", "numpy"))
    if not base_ok:
        return False
    if voice is not None and voice in PACKS and "piper" in PACKS[voice][0]:
        return has_piper() or (has_sherpa() and _sherpa_major() < 2)
    if voice is not None and voice.startswith("local:zh-CN:"):
        return has_sherpa()
    return has_sherpa() or has_piper()


def installed(voice: str) -> bool:
    if voice not in PACKS:
        return False
    p = folder(voice)
    marker = p / ".archive-sha256"
    expected_digest = PACKS[voice][2]
    try:
        recorded = marker.read_text(encoding="ascii").strip()
        if expected_digest:
            if recorded != expected_digest:
                return False
        elif len(recorded) != 64:
            return False
        return bool(list(p.glob("*.onnx"))) and (p / "tokens.txt").is_file()
    except OSError:
        return False


def _unpack(archive: Path, output: Path, expected_root: str, cancel: threading.Event) -> None:
    total = 0
    count = 0
    with tarfile.open(archive, "r:bz2") as tf:
        for member in tf:
            count += 1
            total += member.size
            if cancel.is_set():
                raise Cancelled()
            if count > 8000 or total > MAX_UNPACKED:
                raise ValueError("TTS archive exceeds extraction limits")
            parts = PurePosixPath(member.name).parts
            if not parts or parts[0] != expected_root or any(
                p in ("..", ".") or ":" in p or chr(92) in p or p.endswith((" ", ".")) for p in parts
            ):
                raise ValueError("Invalid path in TTS archive")
            if not (member.isdir() or member.isreg()):
                raise ValueError("Unsupported entry in TTS archive")
            dest = output.joinpath(*parts[1:])
            if member.isdir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            with extracted as src, dest.open("xb") as dst:
                shutil.copyfileobj(src, dst)


def _open_url(url: str, opener=None):
    if opener is not None:
        return opener(url, timeout=20)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=20)


def install(voice: str, cancel: threading.Event, progress=lambda done, total: None, opener=None) -> Path:
    name, size, digest = PACKS[voice]
    target = folder(voice)
    if installed(voice):
        return target
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".download-", dir=target.parent) as tmp:
        archive = Path(tmp) / "model.tar.bz2"
        sha = hashlib.sha256()
        count = 0
        with _open_url(BASE + name + ".tar.bz2", opener=opener) as src, archive.open("wb") as output:
            headers = getattr(src, "headers", None)
            cl = headers.get("Content-Length") if headers and hasattr(headers, "get") else None
            total_bytes = int(cl) if cl and str(cl).isdigit() else size
            limit = size if digest else max(MAX_ARCHIVE, total_bytes)
            while not cancel.is_set():
                data = src.read(1024 * 1024)
                if not data:
                    break
                count += len(data)
                if count > limit:
                    raise ValueError("TTS model download exceeds expected size")
                sha.update(data)
                output.write(data)
                progress(count, max(total_bytes, count, 1))
        if cancel.is_set():
            raise Cancelled()
        if digest and (count != size or sha.hexdigest() != digest):
            raise ValueError("TTS model failed the pinned size/SHA-256 check")
        if not digest and cl and str(cl).isdigit() and count != int(cl):
            raise ValueError("TTS model download was truncated; please retry")
        if count < 1024 and not digest:
            raise ValueError("TTS model download appears incomplete")
        stage = Path(tmp) / "ready"
        stage.mkdir()
        _unpack(archive, stage, name, cancel)
        if not list(stage.glob("*.onnx")) or not (stage / "tokens.txt").is_file():
            raise ValueError("TTS model archive is missing its ONNX model or tokens")
        if opener is None and _is_matcha_pack(target, sorted(stage.glob("*.onnx"))):
            _ensure_matcha_vocoder(stage)
        if cancel.is_set():
            raise Cancelled()
        (stage / ".archive-sha256").write_text(digest or sha.hexdigest(), encoding="ascii")
        stage.rename(target)
    _close_cached(voice)
    return target


def _close_cached(voice: str) -> None:
    with _TTS_CACHE_LOCK:
        entry = _TTS_CACHE.pop(voice, None)
        _TTS_CACHE.pop(f"piper:{voice}", None)
        _VERIFIED_SHERPA.discard(voice)
    if entry is not None and hasattr(entry, "close"):
        try:
            entry.close()
        except Exception:
            pass


def delete(voice: str) -> bool:
    if voice not in PACKS:
        return False
    _close_cached(voice)
    target = folder(voice)
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=False)
    return True


def _is_matcha_pack(p: Path, onnx_files: list[Path]) -> bool:
    return p.name.startswith("matcha-") or any("model-steps-" in f.name.lower() for f in onnx_files)


def _find_vocoder(onnx_files: list[Path]) -> Path | None:
    return next((f for f in onnx_files if "vocos" in f.name.lower() or "hifigan" in f.name.lower()), None)


def _ensure_matcha_vocoder(p: Path, opener=None) -> Path:
    existing = _find_vocoder(sorted(p.glob("*.onnx")))
    if existing is not None:
        return existing
    dest = p / MATCHA_VOCODER_NAME
    tmp = p / f".{MATCHA_VOCODER_NAME}.part"
    try:
        with _open_url(MATCHA_VOCODER_URL, opener=opener) as src, tmp.open("wb") as out:
            shutil.copyfileobj(src, out, length=1024 * 1024)
        if tmp.stat().st_size < 1024:
            raise ValueError("Downloaded Matcha vocoder appears incomplete")
        tmp.replace(dest)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download Matcha vocoder ({MATCHA_VOCODER_NAME}): {exc}") from exc
    return dest


def _select_vits_models(onnx_files: list[Path]) -> list[Path]:
    """Order VITS ONNX candidates: prefer full model.onnx over quantized *.int8.onnx."""
    def _rank(f: Path) -> tuple[int, str]:
        name = f.name.lower()
        if name == "model.onnx":
            return (0, name)
        if ".int8." not in name:
            return (1, name)
        return (2, name)

    return sorted(onnx_files, key=_rank)


def _sherpa_spec(p: Path) -> dict[str, Any]:
    onnx_files = sorted(p.glob("*.onnx"))
    if not onnx_files:
        raise ValueError("No ONNX model found in TTS pack")
    tokens = str(p / "tokens.txt")
    lexicon = str(p / "lexicon.txt") if (p / "lexicon.txt").is_file() else ""
    legacy = _sherpa_major() < 2
    data_dir = str(p / "espeak-ng-data") if legacy and (p / "espeak-ng-data").is_dir() else ""
    dict_dir = str(p / "dict") if legacy and (p / "dict").is_dir() else ""
    fsts = sorted(str(f) for f in p.glob("*.fst"))
    rule_fsts = ",".join(fsts)
    vocoder = _find_vocoder(onnx_files)
    if _is_matcha_pack(p, onnx_files) or (vocoder is not None and len(onnx_files) >= 2):
        if vocoder is None:
            raise ValueError(f"Matcha TTS model is missing its vocoder ({MATCHA_VOCODER_NAME}).")
        acoustic = next((f for f in onnx_files if f != vocoder), None)
        if acoustic is None:
            raise ValueError("Matcha TTS pack is missing its acoustic ONNX model")
        return {
            "kind": "matcha",
            "acoustic_model": str(acoustic),
            "vocoder": str(vocoder),
            "lexicon": lexicon,
            "tokens": tokens,
            "data_dir": data_dir,
            "dict_dir": dict_dir,
            "rule_fsts": rule_fsts,
        }
    ordered = _select_vits_models(onnx_files)
    return {
        "kind": "vits",
        "model": str(ordered[0]),
        "fallback_models": [str(f) for f in ordered[1:]],
        "lexicon": lexicon,
        "tokens": tokens,
        "data_dir": data_dir,
        "dict_dir": dict_dir,
        "rule_fsts": rule_fsts,
    }


def _build_sherpa_config(sherpa_onnx: Any, spec: dict[str, Any]):
    if spec["kind"] == "matcha":
        model_cfg = sherpa_onnx.OfflineTtsModelConfig(
            matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                acoustic_model=spec["acoustic_model"],
                vocoder=spec["vocoder"],
                lexicon=spec["lexicon"],
                tokens=spec["tokens"],
                data_dir=spec["data_dir"],
                dict_dir=spec["dict_dir"],
            ),
            num_threads=2,
            provider="cpu",
        )
    else:
        model_cfg = sherpa_onnx.OfflineTtsModelConfig(
            vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                model=spec["model"],
                lexicon=spec["lexicon"],
                tokens=spec["tokens"],
                data_dir=spec["data_dir"],
                dict_dir=spec["dict_dir"],
            ),
            num_threads=2,
            provider="cpu",
        )
    return sherpa_onnx.OfflineTtsConfig(model=model_cfg, rule_fsts=spec["rule_fsts"], max_num_sentences=1)


def _cpu_threads() -> int:
    return min(4, max(2, os.cpu_count() or 2))


_WORKER_SCRIPT = """
import json, sys, tempfile, numpy as np, sherpa_onnx

s = json.loads(sys.argv[1])
threads = int(s.get('num_threads', 2))
if s['kind'] == 'matcha':
    mc = sherpa_onnx.OfflineTtsModelConfig(
        matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
            acoustic_model=s['acoustic_model'],
            vocoder=s['vocoder'],
            lexicon=s['lexicon'],
            tokens=s['tokens'],
            data_dir=s['data_dir'],
            dict_dir=s['dict_dir'],
        ),
        num_threads=threads,
        provider='cpu',
    )
else:
    mc = sherpa_onnx.OfflineTtsModelConfig(
        vits=sherpa_onnx.OfflineTtsVitsModelConfig(
            model=s['model'],
            lexicon=s['lexicon'],
            tokens=s['tokens'],
            data_dir=s['data_dir'],
            dict_dir=s['dict_dir'],
        ),
        num_threads=threads,
        provider='cpu',
    )
cfg = sherpa_onnx.OfflineTtsConfig(model=mc, rule_fsts=s['rule_fsts'], max_num_sentences=1)
if hasattr(cfg, 'validate') and not cfg.validate():
    print(json.dumps({'ok': False, 'error': 'Invalid sherpa-onnx TTS configuration'}), flush=True)
    sys.exit(2)
tts = sherpa_onnx.OfflineTts(cfg)
print(json.dumps({'ok': True, 'ready': True}), flush=True)
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
        audio = tts.generate(req['text'], sid=int(req.get('sid', 0)), speed=float(req.get('speed', 1.0)))
        samples = np.asarray(audio.samples, dtype='float32')
        with tempfile.NamedTemporaryFile(prefix='clearsky-tts-', suffix='.f32', delete=False) as tf:
            tf.write(samples.tobytes())
            path = tf.name
        print(json.dumps({'ok': True, 'path': path, 'sample_rate': int(audio.sample_rate)}), flush=True)
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc) or exc.__class__.__name__}), flush=True)
""".strip()


def _readline_timeout(stream, timeout: float) -> str:
    out: list[str] = []
    t = threading.Thread(target=lambda: out.append(stream.readline()), daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise TimeoutError("timed out")
    return out[0] if out else ""


class _SherpaWorker:
    """Persistent isolated subprocess for sherpa-onnx TTS: loads once, never crashes the main engine."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self._spec = {**spec, "num_threads": _cpu_threads()}
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def _spawn_with_spec(self, spec: dict[str, Any]) -> subprocess.Popen[str]:
        proc = subprocess.Popen(
            [sys.executable, "-u", "-c", _WORKER_SCRIPT, json.dumps(spec)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert proc.stdout is not None and proc.stderr is not None
        try:
            line = _readline_timeout(proc.stdout, 120.0)
        except TimeoutError:
            proc.kill()
            raise RuntimeError("Local TTS model initialization timed out (120s).") from None
        if not line:
            err = (proc.stderr.read() or f"exit code {proc.wait()}").strip().splitlines()
            msg = err[-1] if err else "worker exited"
            raise RuntimeError(f"Local TTS model failed to initialize: {msg}")
        reply = json.loads(line)
        if not reply.get("ok"):
            proc.kill()
            raise RuntimeError(str(reply.get("error") or "Local TTS model failed to initialize"))
        return proc

    def _start(self) -> subprocess.Popen[str]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        candidates = [self._spec]
        if self._spec.get("kind") == "vits":
            for alt in self._spec.get("fallback_models") or []:
                candidates.append({**self._spec, "model": alt, "fallback_models": []})
        last_err: RuntimeError | None = None
        for spec in candidates:
            try:
                proc = self._spawn_with_spec(spec)
                self._spec = spec
                self._proc = proc
                return proc
            except RuntimeError as exc:
                last_err = exc
        assert last_err is not None
        msg = str(last_err)
        if "Protobuf parsing failed" in msg:
            raise RuntimeError(
                "Local TTS model file appears corrupted or incompatible (Protobuf parsing failed). "
                "Please delete and re-download this voice pack in Settings."
            ) from None
        raise last_err

    def synthesize(self, text: str, sid: int = 0, speed: float = 1.0):
        import numpy as np

        with self._lock:
            proc = self._start()
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            proc.stdin.write(json.dumps({"text": text, "sid": sid, "speed": speed}, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            try:
                line = _readline_timeout(proc.stdout, 90.0)
            except TimeoutError:
                self.close()
                raise RuntimeError("Local TTS synthesis timed out.") from None
            if not line:
                err = (proc.stderr.read() or f"exit code {proc.wait()}").strip().splitlines()
                self.close()
                msg = err[-1] if err else "worker exited"
                raise RuntimeError(f"Local TTS synthesis failed: {msg}")
            reply = json.loads(line)
            if not reply.get("ok"):
                raise RuntimeError(str(reply.get("error") or "Local TTS synthesis failed"))
            raw_path = Path(reply["path"])
            try:
                samples = np.frombuffer(raw_path.read_bytes(), dtype="<f4").copy()
            finally:
                raw_path.unlink(missing_ok=True)
            return samples, int(reply["sample_rate"])

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _shutdown_workers() -> None:
    with _TTS_CACHE_LOCK:
        entries = list(_TTS_CACHE.values())
        _TTS_CACHE.clear()
    for entry in entries:
        if hasattr(entry, "close"):
            try:
                entry.close()
            except Exception:
                pass


atexit.register(_shutdown_workers)


def _probe_sherpa_tts(spec: dict[str, Any]) -> None:
    """Backwards-compatible single-shot check used by tests."""
    res = subprocess.run(
        [sys.executable, "-c", "import sys; sys.exit(0)", json.dumps(spec)],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or f"exit code {res.returncode}").strip().splitlines()
        msg = detail[-1] if detail else f"exit code {res.returncode}"
        raise RuntimeError(f"Local TTS model failed to initialize: {msg}")


def _load_sherpa_tts(p: Path, voice: str = ""):
    onnx_files = sorted(p.glob("*.onnx"))
    if _is_matcha_pack(p, onnx_files) and _find_vocoder(onnx_files) is None:
        _ensure_matcha_vocoder(p)
    spec = _sherpa_spec(p)
    if _sherpa_major() >= 2 and not spec["lexicon"]:
        raise ValueError(
            "This voice pack requires espeak-ng (removed in sherpa-onnx 2.x). "
            "Install piper-tts or choose a lexicon-based voice (MeloTTS / Matcha Baker)."
        )
    return _SherpaWorker(spec)


def _load_piper_voice(p: Path):
    try:
        from piper_tts import PiperVoice
    except ImportError:
        from piper import PiperVoice

    options = sorted(p.glob("*.onnx"))
    configs = sorted(p.glob("*.onnx.json"))
    if len(options) != 1 or len(configs) != 1:
        raise ValueError("Expected one model and one Piper config in the TTS pack")
    tts = PiperVoice.load(options[0], config_path=configs[0])
    if (
        getattr(tts.config, "phoneme_type", None)
        and "chinese" in str(tts.config.phoneme_type).lower()
        and importlib.util.find_spec("piper_tts.phonemize_chinese") is None
    ):
        raise ValueError("This voice requires piper-tts>=1.9 or sherpa-onnx<2.0 to speak Chinese")
    return tts


def _synthesize_piper(text: str, voice: str, p: Path):
    import numpy as np

    cache_key = f"piper:{voice}"
    with _TTS_CACHE_LOCK:
        tts = _TTS_CACHE.get(cache_key)
        if tts is None:
            tts = _load_piper_voice(p)
            _TTS_CACHE[cache_key] = tts
    chunks = [chunk.audio_float_array for chunk in tts.synthesize(text)]
    return (np.concatenate(chunks) if chunks else np.array([], dtype="float32")), tts.config.sample_rate


def synthesize(text: str, voice: str):
    if not installed(voice):
        raise ValueError("Download the selected local TTS model in Settings")
    p = folder(voice)
    prefer_piper = _is_piper_pack(p) and has_piper() and (_sherpa_major() >= 2 or not has_sherpa())
    if prefer_piper:
        return _synthesize_piper(text, voice, p)
    if has_sherpa():
        with _TTS_CACHE_LOCK:
            worker = _TTS_CACHE.get(voice)
            if worker is None:
                worker = _load_sherpa_tts(p, voice)
                _TTS_CACHE[voice] = worker
        return worker.synthesize(text, sid=0, speed=1.0)
    if has_piper():
        return _synthesize_piper(text, voice, p)
    raise ValueError("No local TTS runtime (sherpa-onnx or piper-tts) is installed")
