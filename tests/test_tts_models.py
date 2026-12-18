import hashlib
import io
import tarfile
import threading

import pytest

from opensky import tts_models


def archive(entries):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:bz2") as tar:
        for name, body in entries:
            member = tarfile.TarInfo(name)
            member.size = len(body)
            tar.addfile(member, io.BytesIO(body))
    return out.getvalue()


@pytest.mark.parametrize("bad", [None, "digest", "path", "cancel"])
def test_pinned_local_pack_is_atomic_and_safe(tmp_path, monkeypatch, bad):
    pack = "test-pack"
    path = pack + ("/../escape" if bad == "path" else "/test.onnx")
    data = archive([(path, b"model"), (pack + "/tokens.txt", b"tokens")])
    digest = hashlib.sha256(data).hexdigest() if bad != "digest" else "0" * 64
    voice = "local:test"
    monkeypatch.setitem(tts_models.PACKS, voice, (pack, len(data), digest))
    monkeypatch.setattr(tts_models, "config_dir", lambda: tmp_path)
    stop = threading.Event()
    if bad == "cancel":
        stop.set()
    def download():
        return tts_models.install(voice, stop, opener=lambda *_a, **_k: io.BytesIO(data))

    if bad:
        with pytest.raises((ValueError, tts_models.Cancelled)):
            download()
        assert not tts_models.folder(voice).exists()
        assert not (tmp_path / "escape").exists()
    else:
        assert download() == tts_models.folder(voice)
        assert tts_models.installed(voice)


def test_edge_request_contains_only_explicit_text_and_selected_voice(monkeypatch):
    import asyncio
    import sys
    from types import SimpleNamespace
    from opensky import edge_speech
    sent = []

    class Communicate:
        def __init__(self, text, voice):
            sent.append((text, voice))

        async def stream(self):
            yield {"type": "audio", "data": b"test"}
            yield {"type": "WordBoundary", "text": "ignored"}

    monkeypatch.setitem(sys.modules, "edge_tts", SimpleNamespace(Communicate=Communicate))
    stop = threading.Event()
    stop.set()
    assert asyncio.run(edge_speech._fetch("not sent", edge_speech.VOICES[0], stop)) == b""
    assert sent == []
    stop.clear()
    assert asyncio.run(edge_speech._fetch("preview text", edge_speech.VOICES[0], stop)) == b"test"
    assert sent == [("preview text", "zh-CN-XiaoxiaoNeural")]


def test_unpinned_local_pack_install_and_delete(tmp_path, monkeypatch):
    import random

    pack = "test-zh-pack"
    # Deterministic incompressible payload so the bz2 archive exceeds the 1 KB integrity floor.
    rng = random.Random(42)
    payload = bytes(rng.getrandbits(8) for _ in range(2048))
    data = archive([(pack + "/model.onnx", payload), (pack + "/tokens.txt", b"tokens")])
    voice = "local:zh-CN:TestZh"
    monkeypatch.setitem(tts_models.PACKS, voice, (pack, len(data), ""))
    monkeypatch.setattr(tts_models, "config_dir", lambda: tmp_path)
    stop = threading.Event()
    dest = tts_models.install(voice, stop, opener=lambda *_a, **_k: io.BytesIO(data))
    assert dest == tts_models.folder(voice)
    assert tts_models.installed(voice)
    assert tts_models.delete(voice) is True
    assert not tts_models.installed(voice)
    assert tts_models.delete(voice) is False


def test_piper_pack_routes_to_piper_on_sherpa_v2(tmp_path, monkeypatch):
    import numpy as np

    pack_dir = tmp_path / "tts-models" / "vits-piper-zh_CN-huayan-medium"
    pack_dir.mkdir(parents=True)
    (pack_dir / "zh_CN-huayan-medium.onnx").write_bytes(b"onnx")
    (pack_dir / "zh_CN-huayan-medium.onnx.json").write_text("{}", encoding="utf-8")
    (pack_dir / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (pack_dir / ".archive-sha256").write_text("a" * 64, encoding="ascii")

    monkeypatch.setattr(tts_models, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(tts_models, "has_sherpa", lambda: True)
    monkeypatch.setattr(tts_models, "has_piper", lambda: True)
    monkeypatch.setattr(tts_models, "_sherpa_major", lambda: 2)

    called = []
    monkeypatch.setattr(
        tts_models,
        "_synthesize_piper",
        lambda text, voice, p: (called.append((text, voice, p)) or np.zeros(4, dtype="float32"), 22050),
    )
    samples, rate = tts_models.synthesize("你好", "local:zh-CN:Huayan")
    assert rate == 22050 and len(samples) == 4
    assert called == [("你好", "local:zh-CN:Huayan", pack_dir)]


def test_sherpa_probe_failure_raises_instead_of_crashing(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        tts_models.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=4294967295, stdout="", stderr="Fatal: bad config\n"),
    )
    with pytest.raises(RuntimeError, match="Fatal: bad config"):
        tts_models._probe_sherpa_tts(
            {"kind": "vits", "model": "m.onnx", "lexicon": "l.txt", "tokens": "t.txt", "data_dir": "", "dict_dir": "", "rule_fsts": ""}
        )


def test_matcha_pack_never_misclassified_as_vits(tmp_path):
    pack = tmp_path / "matcha-icefall-zh-baker"
    pack.mkdir()
    (pack / "model-steps-3.onnx").write_bytes(b"acoustic")
    (pack / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (pack / "lexicon.txt").write_text("a a\n", encoding="utf-8")

    with pytest.raises(ValueError, match="vocoder"):
        tts_models._sherpa_spec(pack)

    (pack / "vocos-22khz-univ.onnx").write_bytes(b"vocoder")
    spec = tts_models._sherpa_spec(pack)
    assert spec["kind"] == "matcha"
    assert spec["acoustic_model"].endswith("model-steps-3.onnx")
    assert spec["vocoder"].endswith("vocos-22khz-univ.onnx")


def test_vits_pack_prefers_full_model_over_int8(tmp_path):
    pack = tmp_path / "vits-melo-tts-zh_en"
    pack.mkdir()
    (pack / "model.int8.onnx").write_bytes(b"int8")
    (pack / "model.onnx").write_bytes(b"full")
    (pack / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    (pack / "lexicon.txt").write_text("a a\n", encoding="utf-8")

    spec = tts_models._sherpa_spec(pack)
    assert spec["kind"] == "vits"
    assert spec["model"].endswith("model.onnx")
    assert any(p.endswith("model.int8.onnx") for p in spec["fallback_models"])

    # Packs that only ship an int8 model still select it cleanly.
    only_int8 = tmp_path / "vits-only-int8"
    only_int8.mkdir()
    (only_int8 / "model.int8.onnx").write_bytes(b"int8")
    (only_int8 / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    spec2 = tts_models._sherpa_spec(only_int8)
    assert spec2["model"].endswith("model.int8.onnx")
    assert spec2["fallback_models"] == []

