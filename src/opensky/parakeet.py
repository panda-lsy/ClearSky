"""Speech to text on this PC with NVIDIA Parakeet TDT 0.6B v3, run by ONNX Runtime on the CPU.

It hears English and European languages well and runs on CPU via onnx-asr. Every file is
checked against its pinned SHA-256 before it is used. Supports HuggingFace and HF-Mirror
sources, request timeouts, retries and HTTP Range resume.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Callable

from opensky import __version__

log = logging.getLogger("opensky.parakeet")

NAME = "parakeet-tdt-0.6b-v3"
REPO = "istupakov/parakeet-tdt-0.6b-v3-onnx"
REVISION = "12905fe4f1766394867ef901b8ef4673a1f4fe2b"
FILES = {  # name: (bytes, sha256); every size and hash below was checked against this revision
    "config.json": (221, "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c"),
    "vocab.txt": (93939, "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d"),
    "decoder_joint-model.int8.onnx": (30045854, "f47653b884df8e3ff8fb8153140398c2e3cbc76ef90d1265e2051041e6822c2c"),
    "encoder-model.int8.onnx": (636386400, "e8d4ad9e39f32d3fa75d7b688bd125fb9e4e471f84ef633254d8407982c80642"),
}
THREADS = 4  # more threads were no faster, measured
SAMPLE_RATE = 16000
CHUNK = 1 << 20
TIMEOUT_SECONDS = 30
MAX_RETRIES = 3
USER_AGENT = f"OpenSky/{__version__}"


def folder() -> Path:
    root = os.environ.get("OPENSKY_MODELS_DIR")
    base = Path(root).expanduser() if root else Path.home() / ".opensky" / "models"
    return base / "parakeet-tdt-0.6b-v3-int8"


def runtime_available() -> bool:
    try:
        import onnx_asr  # noqa: F401

        return True
    except Exception:
        return False


def installed() -> bool:
    return all((folder() / name).is_file() and (folder() / name).stat().st_size == size
               for name, (size, _) in FILES.items())


def file_url(name: str, source: str = "huggingface") -> str:
    # Parakeet ONNX is hosted on HuggingFace; for ModelScope/HF-Mirror users, route via hf-mirror.com.
    host = "https://huggingface.co" if source == "huggingface" else "https://hf-mirror.com"
    return f"{host}/{REPO}/resolve/{REVISION}/{name}"


def _default_opener(url: str, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def install(
    opener: Callable | None = None,
    source: str = "huggingface",
    on_progress: Callable[[int, int, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> None:
    """Fetch every missing file, checking its hash; a file that fails the check is never kept."""
    folder().mkdir(parents=True, exist_ok=True)
    custom_opener = opener is not None
    total_bytes = sum(size for size, _ in FILES.values())
    done_before = 0
    for name, (size, _) in FILES.items():
        dest = folder() / name
        if dest.is_file() and dest.stat().st_size == size:
            done_before += size

    for name, (size, sha) in FILES.items():
        dest = folder() / name
        if dest.is_file() and dest.stat().st_size == size:
            continue
        part = dest.with_name(dest.name + ".part")
        url = file_url(name, source)

        if custom_opener:
            digest = hashlib.sha256()
            try:
                with opener(url) as response, open(part, "wb") as out:
                    file_done = 0
                    while chunk := response.read(CHUNK):
                        if cancel is not None and cancel.is_set():
                            raise RuntimeError("Download cancelled")
                        out.write(chunk)
                        digest.update(chunk)
                        file_done += len(chunk)
                        if on_progress:
                            on_progress(done_before + file_done, total_bytes, name)
                if digest.hexdigest() != sha:
                    raise RuntimeError(f"{name} did not match its checksum; not using it")
                part.replace(dest)
                done_before += size
            finally:
                part.unlink(missing_ok=True)
            log.info("speech model: %s fetched", name)
            continue

        # Default resilient downloader: retries + HTTP Range resume on transient errors.
        last_err: Exception | None = None
        for attempt in range(MAX_RETRIES):
            if cancel is not None and cancel.is_set():
                part.unlink(missing_ok=True)
                raise RuntimeError("Download cancelled")
            existing = part.stat().st_size if part.is_file() else 0
            if existing > size:
                part.unlink(missing_ok=True)
                existing = 0
            headers = {"Range": f"bytes={existing}-"} if existing > 0 else {}
            try:
                with _default_opener(url, headers) as response:
                    status = getattr(response, "status", 200)
                    mode = "ab" if existing > 0 and status == 206 else "wb"
                    file_done = existing if mode == "ab" else 0
                    with open(part, mode) as out:
                        while chunk := response.read(CHUNK):
                            if cancel is not None and cancel.is_set():
                                raise RuntimeError("Download cancelled")
                            out.write(chunk)
                            file_done += len(chunk)
                            if on_progress:
                                on_progress(done_before + file_done, total_bytes, name)
                last_err = None
                break
            except RuntimeError:
                part.unlink(missing_ok=True)
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = e
                log.warning("download %s attempt %d/%d failed: %s", name, attempt + 1, MAX_RETRIES, e)
                if attempt + 1 < MAX_RETRIES:
                    time.sleep(min(2**attempt, 4))
        if last_err is not None:
            raise RuntimeError(f"Failed to download {name} from {source}: {last_err}") from last_err

        actual_sha = _sha256_file(part)
        if actual_sha != sha:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"{name} did not match its checksum; not using it")
        part.replace(dest)
        done_before += size
        log.info("speech model: %s fetched", name)


class Parakeet:
    """The same interface as voice.LocalWhisper: warm(), then transcribe(wav)."""

    def __init__(self) -> None:
        self.name = NAME
        self._asr = None
        self._lock = threading.Lock()

    def load(self):
        with self._lock:
            if self._asr is None:
                import onnx_asr
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.intra_op_num_threads = min(THREADS, os.cpu_count() or 1)
                self._asr = onnx_asr.load_model("nemo-conformer-tdt", str(folder()), quantization="int8",
                                                sess_options=options, providers=["CPUExecutionProvider"])
            return self._asr

    def warm(self) -> None:
        import numpy as np

        self.load().recognize(np.zeros(SAMPLE_RATE, dtype=np.float32), sample_rate=SAMPLE_RATE)

    def transcribe(self, wav: bytes) -> str:
        import numpy as np

        with wave.open(io.BytesIO(wav)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        if pcm.size < SAMPLE_RATE // 4:  # under a quarter second: nothing said
            return ""
        return str(self.load().recognize(pcm.astype(np.float32) / 32768.0, sample_rate=SAMPLE_RATE)).strip()
