import io
import threading
from urllib.parse import urlparse

import pytest

from opensky import asr
from opensky.config import Config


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
