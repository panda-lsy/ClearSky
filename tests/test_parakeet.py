import hashlib
import io
import threading

import pytest

from opensky import parakeet


@pytest.fixture
def files(monkeypatch, tmp_path):
    """Two small stand-in model files, served by a fake opener."""
    served = {"a.json": b"{}", "b.onnx": b"weights"}
    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(parakeet, "FILES", {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in served.items()})
    return served


def opener(served, asked=None):
    def open_(url):
        name = url.rsplit("/", 1)[1]
        if asked is not None:
            asked.append(name)
        return io.BytesIO(served[name])
    return open_


def test_install_fetches_the_pinned_files_once(files):
    asked = []
    assert not parakeet.installed()
    parakeet.install(opener(files, asked))
    assert parakeet.installed()
    parakeet.install(opener(files, asked))
    assert asked == ["a.json", "b.onnx"]  # nothing fetched the second time


def test_a_file_that_fails_its_checksum_is_never_kept(files):
    tampered = {**files, "b.onnx": b"tampered"}
    with pytest.raises(RuntimeError, match="checksum"):
        parakeet.install(opener(tampered))
    assert not parakeet.installed()
    assert not list(parakeet.folder().glob("*.part"))


def test_file_url_respects_source():
    assert parakeet.file_url("a.json", "huggingface").startswith("https://huggingface.co/")
    assert parakeet.file_url("a.json", "hf_mirror").startswith("https://hf-mirror.com/")
    assert parakeet.file_url("a.json", "modelscope").startswith("https://hf-mirror.com/")


def test_install_reports_progress_and_supports_cancel(files):
    progress = []
    parakeet.install(opener(files), on_progress=lambda done, total, name: progress.append((done, total, name)))
    assert progress and progress[-1][0] == progress[-1][1]

    # Re-test cancellation on a fresh folder
    for p in parakeet.folder().iterdir():
        p.unlink()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RuntimeError, match="cancelled"):
        parakeet.install(opener(files), cancel=cancel)
    assert not parakeet.installed()
