import hashlib
import io
import json
import threading
from urllib.parse import urlparse

import pytest

from opensky import asr
from opensky.config import Config


class _FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None, status: int = 200):
        self._buf = io.BytesIO(body)
        self.headers = headers or {}
        self.status = status

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _fake_opener(served: dict[str, bytes], calls: list[str] | None = None, fail_hosts: tuple[str, ...] = ()):
    def open_(url: str):
        if calls is not None:
            calls.append(url)
        for host in fail_hosts:
            if host in url:
                raise OSError(f"simulated failure for {host}")
        name = url.rsplit("/", 1)[1]
        return io.BytesIO(served[name])

    return open_


def test_normalize_helpers():
    assert asr.normalize_model_id("whisper") == "whisper-base"
    assert asr.normalize_model_id("") == "sensevoice-small-int8"
    assert asr.normalize_source("HF_MIRROR") == "hf_mirror"
    assert asr.normalize_source("unknown") == "modelscope"
    assert asr.normalize_language("ZH") == "zh"
    assert asr.normalize_language("bad") == "auto"


def test_candidate_urls_for_all_sources():
    ms_urls = asr.candidate_urls("hf/repo", "ms/repo", "model.int8.onnx", "modelscope")
    assert urlparse(ms_urls[0]).netloc == "www.modelscope.cn"
    assert ms_urls[0].endswith("/ms/repo/resolve/master/model.int8.onnx")
    assert urlparse(ms_urls[1]).netloc == "hf-mirror.com"
    assert ms_urls[1].endswith("/hf/repo/resolve/main/model.int8.onnx")

    mirror_urls = asr.candidate_urls("hf/repo", "ms/repo", "model.int8.onnx", "hf_mirror")
    assert len(mirror_urls) == 1
    assert urlparse(mirror_urls[0]).netloc == "hf-mirror.com"

    hf_urls = asr.candidate_urls("hf/repo", "ms/repo", "model.int8.onnx", "huggingface")
    assert len(hf_urls) == 1
    assert urlparse(hf_urls[0]).netloc == "huggingface.co"


def test_download_install_list_and_delete_sensevoice(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    served = {"model.int8.onnx": b"onnx-weights", "tokens.txt": b"0 <blank>\n"}
    calls: list[str] = []
    progress: list[tuple[int, int, str]] = []

    assert not asr.is_installed("sensevoice-small-int8")
    folder = asr.download_model(
        "sensevoice-small-int8",
        source="modelscope",
        on_progress=lambda d, t, f: progress.append((d, t, f)),
        opener=_fake_opener(served, calls),
    )
    assert folder == tmp_path / "sensevoice-small-int8"
    assert asr.is_installed("sensevoice-small-int8")
    assert len(calls) == 2
    assert all("modelscope.cn" in u for u in calls)
    assert progress

    models = {m["id"]: m for m in asr.list_models()}
    assert models["sensevoice-small-int8"]["installed"] is True
    assert models["cloud"]["installed"] is True

    assert asr.delete_model("sensevoice-small-int8") is True
    assert not asr.is_installed("sensevoice-small-int8")
    assert asr.delete_model("sensevoice-small-int8") is False


def test_modelscope_falls_back_to_hf_mirror(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    served = {"model.int8.onnx": b"onnx-weights", "tokens.txt": b"0 <blank>\n"}
    calls: list[str] = []

    asr.download_model(
        "sensevoice-small-int8",
        source="modelscope",
        opener=_fake_opener(served, calls, fail_hosts=("modelscope.cn",)),
    )
    assert asr.is_installed("sensevoice-small-int8")
    assert any("modelscope.cn" in u for u in calls)
    assert any("hf-mirror.com" in u for u in calls)


def test_download_cancellation_cleans_part_file(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    served = {"model.int8.onnx": b"onnx-weights", "tokens.txt": b"0 <blank>\n"}
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(RuntimeError, match="cancelled"):
        asr.download_model("sensevoice-small-int8", cancel=cancel, opener=_fake_opener(served))
    assert not asr.is_installed("sensevoice-small-int8")
    assert not list((tmp_path / "sensevoice-small-int8").glob("*.part"))


def test_custom_local_folder_is_detected_and_never_deleted(monkeypatch, tmp_path):
    models_dir = tmp_path / "managed_models"
    external_dir = tmp_path / "user_local_model"
    external_dir.mkdir(parents=True)
    (external_dir / "model.int8.onnx").write_bytes(b"weights")
    (external_dir / "tokens.txt").write_text("0 <blank>\n", encoding="utf-8")
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(models_dir))

    assert asr.is_installed("custom", str(external_dir)) is True
    assert asr.delete_model("custom", str(external_dir)) is False
    assert external_dir.is_dir()


def test_make_transcriber_does_not_download_missing_local_model(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    cfg = Config(speech_model="sensevoice-small-int8", auto_download_asr=False)
    fn, warm, reason = asr.make_transcriber(cfg)
    assert fn is None
    assert warm is None
    assert reason


def test_integrity_rejects_truncated_download_and_keeps_clean(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))

    def opener(url: str):
        # Claims 100 bytes in Content-Length, only returns 10 bytes.
        return _FakeResponse(b"0123456789", headers={"Content-Length": "100"})

    with pytest.raises(asr.IntegrityError, match="size mismatch"):
        asr.download_model("sensevoice-small-int8", source="huggingface", opener=opener)
    assert not asr.is_installed("sensevoice-small-int8")
    assert not list((tmp_path / "sensevoice-small-int8").glob("*.part"))


def test_integrity_verifies_header_sha256_and_falls_back_on_mismatch(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    good_weights = b"real-onnx-weights"
    good_tokens = b"0 <blank>\n"
    good_sha = hashlib.sha256(good_weights).hexdigest()
    tokens_sha = hashlib.sha256(good_tokens).hexdigest()
    calls: list[str] = []

    def opener(url: str):
        calls.append(url)
        name = url.rsplit("/", 1)[1]
        if "modelscope.cn" in url and name == "model.int8.onnx":
            # Corrupt mirror returning mismatched bytes for advertised SHA-256.
            return _FakeResponse(b"corrupted", headers={"X-Checksum-Sha256": f'"{good_sha}"'})
        body = good_weights if name == "model.int8.onnx" else good_tokens
        sha = good_sha if name == "model.int8.onnx" else tokens_sha
        return _FakeResponse(body, headers={"X-Checksum-Sha256": f'"{sha}"', "Content-Length": str(len(body))})

    folder = asr.download_model("sensevoice-small-int8", source="modelscope", opener=opener)
    assert any("modelscope.cn" in u for u in calls)
    assert any("hf-mirror.com" in u for u in calls)
    assert asr.verify_installed("sensevoice-small-int8", check_hash=True)
    manifest = json.loads((folder / asr.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["files"]["model.int8.onnx"]["sha256"] == good_sha

    # Tampering after install is caught by hash check (same length) and size check (different length).
    (folder / "model.int8.onnx").write_bytes(b"X" * len(good_weights))
    assert not asr.verify_installed("sensevoice-small-int8", check_hash=True)
    (folder / "model.int8.onnx").write_bytes(b"short")
    assert not asr.is_installed("sensevoice-small-int8")


def test_integrity_rejects_git_lfs_pointer_html_and_bad_json(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    lfs_pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 12345\n"

    with pytest.raises(asr.IntegrityError, match="Git LFS pointer"):
        asr.download_file(
            ["https://huggingface.co/test/repo/resolve/main/model.int8.onnx"],
            tmp_path / "m" / "model.int8.onnx",
            opener=lambda _u: _FakeResponse(lfs_pointer),
        )

    with pytest.raises(asr.IntegrityError, match="HTML error page"):
        asr.download_file(
            ["https://huggingface.co/test/repo/resolve/main/model.int8.onnx"],
            tmp_path / "m" / "model.int8.onnx",
            opener=lambda _u: _FakeResponse(b"<!DOCTYPE html><html><body>502</body></html>"),
        )

    with pytest.raises(asr.IntegrityError, match="valid JSON"):
        asr.download_file(
            ["https://huggingface.co/test/repo/resolve/main/config.json"],
            tmp_path / "m" / "config.json",
            opener=lambda _u: _FakeResponse(b"{not valid json"),
        )


def test_integrity_re_downloads_corrupt_existing_file(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    folder = tmp_path / "sensevoice-small-int8"
    folder.mkdir(parents=True)
    (folder / "model.int8.onnx").write_bytes(b"<html>error</html>")
    (folder / "tokens.txt").write_text("0 <blank>\n", encoding="utf-8")
    assert not asr.is_installed("sensevoice-small-int8")

    served = {"model.int8.onnx": b"valid-onnx-bytes", "tokens.txt": b"0 <blank>\n"}
    calls: list[str] = []
    asr.download_model("sensevoice-small-int8", source="huggingface", opener=_fake_opener(served, calls))
    assert len(calls) == 1 and calls[0].endswith("/model.int8.onnx")
    assert asr.verify_installed("sensevoice-small-int8", check_hash=True)


@pytest.fixture(autouse=True)
def fake_sensevoice_catalog(monkeypatch):
    """These tests serve synthetic bytes, not the official model artifact."""
    from dataclasses import replace

    spec = asr.CATALOG["sensevoice-small-int8"]
    assert spec.file_checksums["model.int8.onnx"] == (
        239233841, "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51"
    )
    monkeypatch.setitem(asr.CATALOG, spec.id, replace(spec, file_checksums={}))


def test_xet_etag_is_not_file_sha256():
    xet = "c45ba1d6a13329c4aca1dc118cabdc643ca09cb8192abb979648dd68f9917323"
    response = _FakeResponse(b"model", headers={"X-Linked-ETag": xet, "ETag": f'"{xet}"'})
    assert asr._response_sha256(response) is None
