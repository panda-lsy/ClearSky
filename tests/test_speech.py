import threading
import time

import pytest

from opensky.speech import MAX_SPOKEN, SAMPLE, Speaker, closing_caption, spoken


class FakeVoice:
    """Stands in for the speech model: one chunk of sound per word."""

    rate = 24000

    def __init__(self, gate=None):
        self.gate = gate  # when set, every word after the first waits for it
        self.said, self.names = [], []

    def prepare(self, name):
        if name == "gone":
            raise OSError("no such voice")

    def stream(self, text, stop, name):
        self.said.append(text)
        self.names.append(name)
        for i, word in enumerate(text.split()):
            if i and self.gate is not None:
                while not self.gate.is_set() and not stop.is_set():
                    time.sleep(0.005)
            if stop.is_set():
                return
            yield word


class FakeOutput:
    """Stands in for the loudspeaker."""

    def __init__(self):
        self.played, self.ended = [], []

    def __call__(self, rate):
        assert rate == FakeVoice.rate
        return self

    def start(self):
        pass

    def write(self, chunk):
        self.played.append(chunk)

    def stop(self):
        self.ended.append("finished")

    def abort(self):
        self.ended.append("cut off")

    def close(self):
        pass


def until(condition, timeout=5):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def speaker(voice, output):
    return Speaker(load=lambda: voice, open_output=output, echo_seconds=0)


def test_a_caption_is_played_to_the_end():
    voice, output = FakeVoice(), FakeOutput()
    s = speaker(voice, output)
    s.say("Notepad is open.")
    until(lambda: output.ended)
    assert output.played == ["Notepad", "is", "open."] and output.ended == ["finished"]
    until(lambda: not s.speaking)


def test_hush_cuts_it_off():
    voice, output = FakeVoice(threading.Event()), FakeOutput()
    s = speaker(voice, output)
    s.say("a very long answer")
    until(lambda: output.played)
    assert s.speaking
    s.hush()
    until(lambda: output.ended)
    assert output.played == ["a"] and output.ended == ["cut off"]
    until(lambda: not s.speaking)


def test_a_caption_is_not_cut_off_by_the_next_and_the_newest_is_said_after_it():
    voice, output = FakeVoice(threading.Event()), FakeOutput()
    s = speaker(voice, output)
    s.say("opening it")
    until(lambda: output.played)
    s.say("outdated")
    s.say("done")
    voice.gate.set()
    until(lambda: len(output.ended) == 2)
    time.sleep(0.05)
    assert output.played == ["opening", "it", "done"] and output.ended == ["finished", "finished"]


def test_hush_also_drops_what_was_waiting():
    voice, output = FakeVoice(threading.Event()), FakeOutput()
    s = speaker(voice, output)
    s.say("one two")
    until(lambda: output.played)
    s.say("waiting")
    s.hush()
    until(lambda: output.ended)
    time.sleep(0.05)
    assert output.played == ["one"] and voice.said == ["one two"]


def test_a_voice_can_be_heard_before_it_is_chosen():
    voice, output, states = FakeVoice(), FakeOutput(), []
    s = speaker(voice, output)
    s.preview("marius", states.append)
    until(lambda: states[-1:] == ["done"])
    assert voice.said == [SAMPLE] and states == ["loading", "speaking", "done"]
    s.say("hello")
    until(lambda: len(output.ended) == 2)
    assert voice.names == ["marius", "alba"]  # captions keep the saved voice
    s.voice = "marius"
    s.say("hello")
    until(lambda: len(output.ended) == 3)
    assert voice.names[-1] == "marius"


def test_hearing_another_voice_cuts_off_the_one_before():
    voice, output = FakeVoice(threading.Event()), FakeOutput()
    s = speaker(voice, output)
    s.preview("anna")
    until(lambda: output.played)
    s.preview("eve")
    until(lambda: output.ended)
    voice.gate.set()
    until(lambda: len(output.ended) == 2)
    assert output.ended == ["cut off", "finished"] and voice.names == ["anna", "eve"]


def test_a_voice_that_cannot_be_fetched_ends_the_preview():
    states = []
    speaker(FakeVoice(), FakeOutput()).preview("gone", states.append)
    until(lambda: states[-1:] == ["done"])
    assert "speaking" not in states


def test_a_voice_that_does_not_load_is_not_fatal():
    def broken():
        raise OSError("no network")

    s = Speaker(load=broken, open_output=FakeOutput(), echo_seconds=0)
    s.say("hello")
    s.warm()
    assert not s.speaking


@pytest.mark.parametrize("text, said", [
    ("**Done.** Open `notes.txt` now", "Done. Open notes.txt now"),
    ("See [the guide](https://example.com/a?b=c).", "See the guide."),
    ("It is at https://example.com/very/long?x=1 today", "It is at a link today"),
    ("- one\n- two\n\n# Title", "one\ntwo\nTitle"),
    ("```\nrm -rf /\n```", ""),
    ("الملف مفتوح الآن", ""),  # the voice speaks English; anything else would come out as noise
    ("", ""),
])
def test_only_what_sounds_right_is_spoken(text, said):
    assert spoken(text) == said


@pytest.mark.parametrize("answer, captions, shown", [
    ("I've opened Excel for you.", [], "I've opened Excel for you."),
    ("It is three o'clock.", ["Looking at the clock."], "It is three o'clock."),
    ("Done.", [], "Done."),
    ("Done.", ["I am OpenSky. How can I help?"], ""),  # adds nothing to what was just said
    ("Opened it.", ["Opened it."], ""),
    ("", [], ""),
])
def test_the_answer_becomes_the_last_caption_unless_it_adds_nothing(answer, captions, shown):
    assert closing_caption(answer, captions) == shown


def test_a_long_caption_stops_at_the_end_of_a_sentence():
    text = spoken("This is a sentence. " * 100)
    assert len(text) <= MAX_SPOKEN and text.endswith("sentence.")


def test_windows_speaker_uses_chinese_and_hush_cancels(monkeypatch):
    import threading
    from opensky import speech

    requested = []
    started = threading.Event()
    stopped = threading.Event()

    def synth(text, voice, stop):
        requested.append((text, voice))
        started.set()
        if stop.wait(2):
            stopped.set()

    monkeypatch.setattr(speech.windows_tts, "speak", synth)
    voice = "windows:zh-CN:Microsoft Huihui Desktop"
    speaker = speech.Speaker(voice)
    speaker.say("你好，已完成。")
    assert started.wait(2)
    assert requested == [("你好，已完成。", voice)]
    speaker.hush()
    assert stopped.wait(2)
    assert speech.closing_caption("操作已完成。", [], multilingual=True) == "操作已完成。"


def test_spoken_strips_emojis_paths_and_backslashes():
    from opensky.speech import split_speech_lines

    raw = (
        "🎉 已保存文件到 C:\\Users\\Example\\.opensky\\skills\\demo\\SKILL.md，"
        "并清理了多余符号 || ~~完成~~ ✅"
    )
    cleaned = spoken(raw, multilingual=True)
    assert "\\" not in cleaned
    assert "🎉" not in cleaned and "✅" not in cleaned
    assert "|" not in cleaned and "~" not in cleaned
    assert "SKILL.md" in cleaned

    posix_cleaned = spoken("Opened /usr/local/bin/python3 now 🚀", multilingual=False)
    assert "/" not in posix_cleaned and "🚀" not in posix_cleaned
    assert "python3" in posix_cleaned

    lines = split_speech_lines("第一行内容已完成。第二行继续处理！", multilingual=True)
    assert lines == ["第一行内容已完成。", "第二行继续处理！"]


def test_speaker_emits_on_line_in_sync_with_tts(monkeypatch):
    from opensky import speech

    events: list[tuple[str, str]] = []
    done = threading.Event()

    def fake_speak(text, _voice, _stop):
        events.append(("speak", text))
        if len([k for k, _ in events if k == "speak"]) == 2:
            done.set()

    monkeypatch.setattr(speech.windows_tts, "speak", fake_speak)
    s = speech.Speaker("windows:zh-CN:Microsoft Huihui Desktop", echo_seconds=0)
    s.say("第一句。第二句。", on_line=lambda line: events.append(("caption", line)))
    assert done.wait(2)
    assert events == [
        ("caption", "第一句。"),
        ("speak", "第一句。"),
        ("caption", "第二句。"),
        ("speak", "第二句。"),
    ]


def test_barge_in_mutes_tts_fast_forwards_captions_and_listens(monkeypatch):
    import numpy as np
    from opensky import speech, voice

    spoken_audio: list[str] = []
    captions: list[str] = []
    first_started = threading.Event()
    all_captions = threading.Event()

    def fake_speak(text, _voice, stop):
        spoken_audio.append(text)
        first_started.set()
        stop.wait(2)

    monkeypatch.setattr(speech.windows_tts, "speak", fake_speak)
    monkeypatch.setattr(speech.Speaker, "_fast_caption_delay", staticmethod(lambda _line: 0.02))

    s = speech.Speaker("windows:zh-CN:Microsoft Huihui Desktop", echo_seconds=0.4)

    def on_line(line: str) -> None:
        captions.append(line)
        if len(captions) == 3:
            all_captions.set()

    s.say("第一句。第二句。第三句。", on_line=on_line)
    assert first_started.wait(2)
    assert s.speaking is True

    # Simulate Recorder detecting sustained user speech during TTS playback
    rec = voice.Recorder()
    rec._arm(None, None, True, None, 0.0)
    rec.deaf = lambda: s.speaking
    rec.on_barge_in = s.mute_to_captions
    loud = np.full((800, 1), int(0.15 * 32768), dtype=np.int16)
    for i in range(voice.BARGE_IN_FRAMES):
        rec._chunk(loud, 0.05 * (i + 1))

    # Voice is muted immediately, recorder kept pre-roll chunks & is now listening,
    # and remaining captions fast-forward silently without calling TTS again.
    assert s.speaking is False
    assert len(rec._chunks) == voice.BARGE_IN_FRAMES
    assert all_captions.wait(2)
    assert captions == ["第一句。", "第二句。", "第三句。"]
    assert spoken_audio == ["第一句。"]
