import json
import queue
import threading
import time

import pytest

from conftest import FakeClient, FakeExecutor, make_shot, reply, tool_call
from opensky.agent import Agent
from opensky.config import Config
from opensky.engine import QUIT, Engine, JsonOverlay
from opensky.tools import ToolBox


class Shell:
    """Plays the desktop shell: sends JSON lines, collects the engine's events."""

    def __init__(self, replies=(), cfg=None, confirm_all=False):
        self.events = queue.Queue()
        self.executor = FakeExecutor()
        self.client = FakeClient(replies)
        self.saved = []
        cfg = cfg or Config(provider="openai", model="m", api_key="sk-test", confirm_all_actions=confirm_all)

        def make_agent(engine):
            box = ToolBox(self.executor, capture=make_shot, overlay=JsonOverlay(engine.emit, engine.speak),
                          sleep=lambda s: None)
            return Agent(self.client, "m", box, settle_seconds=0, confirm=engine.ask,
                         confirm_all=engine.cfg.confirm_all_actions, on_event=engine.on_agent_event)

        self.engine = Engine(cfg, self.events.put, make_agent, save=self.saved.append)

    def send(self, **msg):
        self.engine.handle_line(json.dumps(msg))

    def next(self, type_, timeout=5):
        while True:
            try:
                event = self.events.get(timeout=timeout)
            except queue.Empty:
                raise AssertionError(f"engine sent no {type_!r} event") from None
            if event["type"] == type_:
                return event

    def reply_to(self, id_):
        event = self.next("reply")
        assert event["id"] == id_
        return event


def test_voice_startup_is_not_reported_as_missing_dependencies(monkeypatch):
    from opensky import voice

    # Exercise an actual missing-package condition independent of the test host.
    monkeypatch.setattr(voice, "packages_installed", lambda: False)
    shell = Shell()
    shell.engine._voice_starting = True
    shell.send(type="voice.start")
    assert "Voice is starting" in shell.next("status")["text"]
    shell.engine._voice_starting = False
    shell.send(type="voice.start")
    assert "pip install" in shell.next("status")["text"]


def test_task_clicks_and_finishes_with_the_answer():
    shell = Shell([
        reply(calls=[tool_call("1", "click", json.dumps({"x": 10, "y": 20}))]),
        reply("Done, I clicked it."),
    ])
    shell.send(type="task.run", text="click the button")
    assert shell.next("working")["on"] is True
    assert shell.next("finished")["answer"] == "Done, I clicked it."
    assert shell.executor.calls[0][:3] == ("click", 20, 40)  # screenshot was half size


def test_overlay_drawing_reaches_the_shell_in_screen_pixels():
    shell = Shell([
        reply(calls=[tool_call("1", "point", json.dumps({"x": 5, "y": 5, "label": "Here"}))]),
        reply("See the arrow."),
    ])
    shell.send(type="task.run", text="where is it")
    event = shell.next("overlay")
    assert event == {"type": "overlay", "op": "point", "args": {"x": 10, "y": 10, "label": "Here"}}
    shell.next("finished")


def test_sensitive_action_waits_for_the_user_and_can_be_denied():
    shell = Shell([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hello"}))]),
        reply("Okay, I won't."),
    ], confirm_all=True)
    shell.send(type="task.run", text="type hello")
    assert "hello" in shell.next("confirm")["text"]
    shell.send(type="task.confirm", ok=False)
    shell.next("finished")
    assert shell.executor.calls == []


def test_allowed_action_runs():
    shell = Shell([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hello"}))]),
        reply("Typed."),
    ], confirm_all=True)
    shell.send(type="task.run", text="type hello")
    shell.next("confirm")
    shell.send(type="task.confirm", ok=True)
    shell.next("finished")
    assert shell.executor.calls == [("type", "hello")]


def test_requests_get_replies_and_failures_do_not_kill_the_engine():
    shell = Shell()
    shell.send(type="nope", id=1)
    assert shell.reply_to(1)["ok"] is False
    shell.engine.handle_line("{not json")
    assert "Bad message" in shell.next("error")["text"]
    shell.send(type="hello", id=2)
    assert shell.reply_to(2)["ok"] is True


def test_saving_settings_puts_the_key_in_the_keychain_not_the_config(no_keychain):
    shell = Shell(cfg=Config(provider="openai"))
    shell.send(type="settings.save", id=1, provider="gemini", model="", api_key="AIza-secret", mouse_speed="fast")
    result = shell.reply_to(1)
    assert result["ok"] is True and result["result"]["ready"] is True
    assert no_keychain == {"gemini": "AIza-secret"}
    saved = shell.saved[-1]
    assert saved.provider == "gemini" and saved.api_key is None
    assert saved.mouse_speed == Config().mouse_speed  # unreadable value keeps the old one


def test_new_shortcut_is_saved_and_reregistered():
    shell = Shell()
    registered = []
    shell.engine.on_saved = lambda cfg: registered.append(cfg.hotkey)
    shell.send(type="settings.save", id=1, provider="openai", hotkey="<CTRL>+<shift>+o")
    assert shell.reply_to(1)["ok"] is True
    assert registered == ["<ctrl>+<shift>+o"]


@pytest.mark.parametrize("bad", [
    {"provider": "openai", "base_url": "file:///etc/passwd"},
    {"provider": "openai", "hotkey": "o"},
    {"provider": "openai", "hotkey": "<ctrl>+<alt>"},
    {"provider": "openai", "hotkey": "<ctrl>+<nope>"},
    {"provider": "gemini", "base_url": "ftp://example.com"},
    {"provider": ""},
    {"provider": None},
    {"provider": "stt"},  # the speech-to-text key's account
    {"provider": "Acme Corp"},
    {"provider": "acme/../other"},
    {"provider": "acme", "base_url": "http://localhost:9999/v1", "hotkey": "o"},  # a key is not kept for a refused save
])
def test_bad_settings_are_refused(bad, no_keychain):
    shell = Shell()
    before = vars(shell.engine.cfg).copy()
    shell.send(type="settings.save", id=1, api_key="sk-new", **bad)
    assert shell.reply_to(1)["ok"] is False
    assert shell.saved == []
    assert vars(shell.engine.cfg) == before
    assert no_keychain == {}


def test_fetching_models_sends_the_env_key_only_to_the_active_provider(monkeypatch, no_keychain):
    import opensky.llm

    sent = []
    monkeypatch.setattr(opensky.llm, "list_models", lambda base, key: sent.append((base, key)) or ["m"])
    monkeypatch.setenv("OPENSKY_API_KEY", "sk-env")
    shell = Shell(cfg=Config(provider="acme", base_url="http://localhost:9999/v1", model="m"))
    for n, msg in enumerate([
        {"provider": "acme"},  # its own endpoint: the env key is its key
        {"provider": "acme", "base_url": "https://elsewhere.example/v1"},  # typed in: no env key
        {"provider": "openai"},  # another provider: its preset endpoint and its own key only
    ], 1):
        shell.send(type="models.list", id=n, **msg)
        assert shell.reply_to(n)["ok"] is True
    assert sent == [("http://localhost:9999/v1", "sk-env"), ("https://elsewhere.example/v1", ""),
                    ("https://api.openai.com/v1", "")]


def test_settings_list_plans_first_and_flag_saved_keys(no_keychain):
    no_keychain["groq"] = "gsk"
    shell = Shell()
    shell.send(type="settings.get", id=1)
    providers = shell.reply_to(1)["result"]["providers"]
    assert [p["kind"] for p in providers[:3]] == ["plan", "plan", "plan"]
    by_id = {p["id"]: p for p in providers}
    assert by_id["groq"]["has_key"] is True and by_id["openai"]["has_key"] is False
    assert "installed" in by_id["chatgpt"]


def test_nvidia_is_offered_as_an_api_provider_with_a_vision_model():
    shell = Shell(cfg=Config(provider="nvidia"))
    shell.send(type="settings.get", id=1)
    by_id = {p["id"]: p for p in shell.reply_to(1)["result"]["providers"]}
    nvidia = by_id["nvidia"]
    assert nvidia["kind"] == "api"
    assert nvidia["default_model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert nvidia["base_url"] == "https://integrate.api.nvidia.com/v1"
    assert nvidia["custom"] is False
    assert "build.nvidia.com" in nvidia["help"]
    assert "free" in nvidia["hint"]


def test_nvidia_resolves_its_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test")
    base, model, key = Config(provider="nvidia").resolve()
    assert base == "https://integrate.api.nvidia.com/v1"
    assert model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert key == "nvapi-test"


def test_free_tier_hints_are_listed_for_the_providers_that_have_one():
    shell = Shell()
    shell.send(type="settings.get", id=1)
    by_id = {p["id"]: p for p in shell.reply_to(1)["result"]["providers"]}
    assert "free" in by_id["gemini"]["hint"]
    assert by_id["openai"]["hint"] == ""  # no free tier: nothing to promise


def test_a_saved_custom_provider_is_marked_custom():
    shell = Shell(cfg=Config(provider="openai"))
    shell.send(type="settings.save", id=1, provider="on-prem", base_url="http://localhost:8080/v1",
               model="local-v1")
    shell.reply_to(1)
    shell.send(type="settings.get", id=2)
    by_id = {p["id"]: p for p in shell.reply_to(2)["result"]["providers"]}
    assert by_id["on-prem"]["custom"] is True
    assert by_id["openai"]["custom"] is False


def test_a_typed_endpoint_never_receives_another_providers_saved_key(monkeypatch, no_keychain):
    import opensky.llm

    sent = []
    monkeypatch.setattr(opensky.llm, "list_models", lambda base, key: sent.append((base, key)) or ["m"])
    no_keychain["acme"] = "sk-saved"
    shell = Shell(cfg=Config(provider="acme", base_url="http://localhost:9999/v1", model="m"))
    shell.send(type="models.list", id=1, provider="acme", base_url="https://someone-else.example/v1")
    shell.reply_to(1)
    assert sent == [("https://someone-else.example/v1", "")]  # the saved key stays with its own endpoint


def test_a_custom_provider_can_be_saved_with_its_own_key_and_base_url(no_keychain):
    shell = Shell(cfg=Config(provider="openai"))
    shell.send(type="settings.save", id=1, provider="acme", base_url="http://localhost:9999/v1",
               model="acme-v1", api_key="sk-acme")
    result = shell.reply_to(1)
    assert result["ok"] is True
    assert no_keychain == {"acme": "sk-acme"}
    saved = shell.saved[-1]
    assert saved.provider == "acme" and saved.base_url == "http://localhost:9999/v1"
    assert saved.model == "acme-v1" and saved.api_key is None  # keys never land in config.json


def test_a_custom_provider_is_listed_in_settings_without_a_key():
    shell = Shell(cfg=Config(provider="openai"))
    shell.send(type="settings.save", id=1, provider="on-prem", base_url="http://localhost:8080/v1",
               model="local-v1")
    assert shell.reply_to(1)["ok"] is True
    shell.send(type="settings.get", id=2)
    by_id = {p["id"]: p for p in shell.reply_to(2)["result"]["providers"]}
    assert by_id["on-prem"]["kind"] == "api"
    assert by_id["on-prem"]["base_url"] == "http://localhost:8080/v1"
    assert by_id["on-prem"]["has_key"] is False


def test_no_model_configured_says_so_instead_of_running():
    shell = Shell(cfg=Config(provider="openai"))
    shell.send(type="task.run", text="anything")
    assert "Settings" in shell.next("status")["text"]
    assert shell.next("finished")["answer"] == ""
    assert shell.client.requests == []


def test_switching_provider_closes_the_old_client_and_warms_the_new_one(no_keychain):
    shell = Shell()
    warmed, closed = [], []
    shell.client.warm = lambda *ahead: warmed.append(True)
    shell.client.close = lambda: closed.append(True)
    shell.engine.prewarm()
    shell.send(type="settings.save", id=1, provider="gemini", api_key="AIza")
    assert shell.reply_to(1)["ok"] is True
    assert closed == [True]
    deadline = time.monotonic() + 2
    while not warmed and time.monotonic() < deadline:  # warm-up runs on its own thread
        time.sleep(0.01)
    assert warmed


def test_a_client_replaced_while_it_was_warming_up_is_closed_again():
    shell = Shell()
    old, warming, go_on, closed = shell.client, threading.Event(), threading.Event(), []
    old.warm = lambda *ahead: (warming.set(), go_on.wait(2))
    old.close = lambda: closed.append(go_on.is_set())
    shell.engine.prewarm()
    assert warming.wait(2)
    shell.client = FakeClient([])
    shell.send(type="settings.save", id=1, provider="gemini", api_key="AIza")
    assert shell.reply_to(1)["ok"] is True
    go_on.set()
    deadline = time.monotonic() + 2
    while len(closed) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert closed == [False, True]  # at the save, and once more after the late warm-up


def test_a_new_chat_warms_its_conversation():
    shell = Shell()
    shell.engine.prewarm()
    warmed = []
    shell.client.warm = lambda model, messages, tools: warmed.append(len(messages))
    shell.send(type="chat.new", id=1)
    shell.reply_to(1)
    deadline = time.monotonic() + 2
    while not warmed and time.monotonic() < deadline:  # warm-up runs on its own thread
        time.sleep(0.01)
    assert warmed == [1]  # only the system prompt: the conversation is fresh

def test_simple_commands_are_answered_without_the_model():
    shell = Shell()
    shell.engine.quick = lambda text: "Opened chrome." if text == "open chrome" else None
    shell.send(type="task.run", text="open chrome")
    assert shell.next("finished")["answer"] == "Opened chrome."
    assert shell.client.requests == []


class FakeRecorder:
    """Each take() hands over the next sentence; on_done() plays the speaker going quiet."""

    def __init__(self):
        self.on_done = self.on_pause = None
        self.open = False
        self.version = 0
        self.heard_at = 0.0  # when sound last came in
        self.starts = self.refreshed = 0
        self.broken = False  # no microphone to open
        self.microphone = ""

    def microphones(self):
        return ["USB headset", "Laptop microphone"]

    def start(self, on_level, on_done, continuous=False, on_pause=None):
        self.starts += 1
        if self.broken:
            raise OSError("no input device")
        on_level(0.05)
        self.on_done, self.on_pause = on_done, on_pause
        self.open = True

    def refresh(self):
        self.refreshed += 1

    def take(self):
        return b"wav"

    def stop(self):
        self.open = False
        return b"wav"


def with_voice(shell, *said):
    sentences = list(said)
    shell.engine.recorder = FakeRecorder()
    shell.engine.transcribe = lambda wav: sentences.pop(0) if sentences else ""
    return shell.engine.recorder


def test_speaking_runs_the_task_when_the_speaker_goes_quiet():
    shell = Shell([reply("Hello there.")])
    recorder = with_voice(shell, "say hello")
    shell.send(type="voice.start")
    assert shell.next("recording")["on"] is True
    assert shell.next("level")["value"] == 0.05
    recorder.on_done()  # silence detected
    assert shell.next("transcript")["text"] == "say hello"
    assert shell.next("finished")["answer"] == "Hello there."
    assert "say hello" in json.dumps(shell.client.requests[0]["messages"])


def test_cancelled_recording_runs_nothing():
    shell = Shell()
    with_voice(shell, "delete everything")
    shell.send(type="voice.start")
    shell.send(type="voice.stop", cancel=True)
    assert shell.next("recording")["on"] is True
    assert shell.next("recording")["on"] is False
    with pytest.raises(AssertionError):
        shell.next("transcript", timeout=0.3)
    assert shell.client.requests == []


def test_silence_is_not_a_task():
    shell = Shell()
    with_voice(shell, "")
    shell.send(type="voice.start")
    shell.send(type="voice.stop")
    assert "catch" in shell.next("status")["text"]
    assert shell.client.requests == []


def test_talking_or_typing_during_a_task_steers_it_instead_of_starting_another():
    shell = Shell([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hello"}))]),
        reply("Made it red."),
    ], confirm_all=True)
    shell.send(type="task.run", text="make the title bigger")
    shell.next("confirm")  # the task is mid-way
    shell.send(type="task.run", text="actually make it red")
    shell.send(type="task.confirm", ok=True)
    assert shell.next("finished")["answer"] == "Made it red."
    assert len(shell.client.requests) == 2
    assert "actually make it red" in json.dumps(shell.client.requests[1]["messages"])


def test_custom_instructions_are_saved_and_checked():
    shell = Shell()
    shell.send(type="settings.save", id=1, provider="openai", instructions="  Answer in Hindi.  ")
    assert shell.reply_to(1)["ok"] is True
    assert shell.saved[-1].instructions == "Answer in Hindi."
    shell.send(type="settings.get", id=2)
    assert shell.reply_to(2)["result"]["config"]["instructions"] == "Answer in Hindi."
    shell.send(type="settings.save", id=3, provider="openai", instructions="x" * 5000)
    assert shell.reply_to(3)["ok"] is False


def test_it_keeps_listening_so_a_second_sentence_changes_the_running_task():
    shell = Shell([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "Dear Sam"}))]),
        reply("Wrote it to Alex."),
    ], confirm_all=True)
    recorder = with_voice(shell, "write an email to Sam", "and send it to Alex")
    shell.send(type="voice.start")
    recorder.on_done()  # first sentence: the task starts
    assert shell.next("transcript")["text"] == "write an email to Sam"
    shell.next("confirm")  # mid-task, still listening
    assert recorder.open
    recorder.on_done()  # second sentence
    time.sleep(0.2)  # a review is open, but this is not a yes or a no: it waits for the next turn
    shell.send(type="task.confirm", ok=True)
    assert shell.next("finished")["answer"] == "Wrote it to Alex."
    assert "and send it to Alex" in json.dumps(shell.client.requests[1]["messages"])




def always_on(replies=(), wake_word=True, confirm_all=False):
    cfg = Config(provider="openai", model="m", api_key="sk-test", wake_word=wake_word,
                 confirm_all_actions=confirm_all)
    return Shell(replies, cfg=cfg)


def test_always_on_acts_only_on_sentences_that_start_with_the_wake_word():
    shell = always_on([reply("Opened it.")])
    recorder = with_voice(shell, "turn that music down", "Sky, open the downloads folder")
    shell.engine.listen()
    shell.engine._hear(b"unrelated", listening=True)  # not talking to OpenSky
    recorder.on_done()
    assert shell.next("summon") == {"type": "summon", "label": "", "voice": True}
    assert shell.next("transcript")["text"] == "open the downloads folder"
    assert shell.next("finished")["answer"] == "Opened it."
    assert len(shell.client.requests) == 1
    assert "turn that music down" not in json.dumps(shell.client.requests[0]["messages"])


def test_saying_only_the_wake_word_takes_the_next_sentence():
    shell = always_on([reply("Done.")])
    recorder = with_voice(shell, "Hey Sky.", "what time is it")
    shell.engine.listen()
    recorder.on_done()
    assert shell.next("summon") == {"type": "summon", "label": "", "voice": True}
    assert shell.engine.wake_capture and shell.engine.recording
    recorder.on_done()
    assert shell.next("voice.capture")["on"] is False
    assert shell.next("transcript")["text"] == "what time is it"
    shell.next("finished")
    assert len(shell.client.requests) == 1


@pytest.mark.parametrize("timeout", [False, True])
def test_wake_capture_cancellation_or_silence_preserves_passive_listening(timeout):
    shell = always_on()
    recorder = with_voice(shell, "Sky", "", "unrelated background speech")
    shell.engine.listen()
    shell.engine._hear(b"wake", listening=True)
    assert shell.next("summon")["voice"] is True
    shell.engine._hear(b"silence", listening=True)
    assert shell.engine.wake_capture
    if timeout:
        shell.engine.check_microphone(shell.engine.awake_until + 0.1)
    else:
        shell.send(type="voice.cancel")
    assert shell.next("voice.capture") == {"type": "voice.capture", "on": False, "timed_out": timeout}
    assert not shell.engine.wake_capture
    assert shell.engine.recording
    shell.engine._hear(b"background", listening=True)
    assert not shell.client.requests


def test_without_the_wake_word_setting_every_sentence_is_a_task():
    shell = always_on([reply("Done.")], wake_word=False)
    recorder = with_voice(shell, "open notepad please")
    shell.engine.listen()
    recorder.on_done()
    assert shell.next("transcript")["text"] == "open notepad please"
    shell.next("finished")


def heard_from(shell):
    heard = []
    transcribe = shell.engine.transcribe
    shell.engine.transcribe = lambda wav: heard.append(wav) or transcribe(wav)
    return heard


def test_the_sentence_is_transcribed_while_the_speaker_pauses():
    shell = always_on([reply("Done.")], wake_word=False)
    recorder = with_voice(shell, "open notepad please")
    heard = heard_from(shell)
    shell.engine.listen()
    recorder.on_pause(b"so far", recorder.version)
    recorder.on_done()  # the pause turned out to be the end
    assert shell.next("transcript")["text"] == "open notepad please"
    assert heard == [b"so far"]  # transcribed once, before the sentence ended


def test_speaking_again_after_a_pause_transcribes_the_whole_sentence():
    shell = always_on([reply("Done.")], wake_word=False)
    recorder = with_voice(shell, "open", "open notepad please")
    heard = heard_from(shell)
    shell.engine.listen()
    recorder.on_pause(b"open", recorder.version)
    recorder.version += 1  # the speaker went on
    recorder.on_done()
    assert shell.next("transcript")["text"] == "open notepad please"
    assert heard == [b"open", b"wav"]


@pytest.mark.parametrize("said", ["Quit OpenSky.", "close open sky", "Sky, quit.", "Hey Sky, shut down"])
def test_saying_quit_opensky_closes_the_app(said):
    shell = always_on()
    recorder = with_voice(shell, said)
    shell.engine.listen()
    recorder.on_done()
    shell.next("quit")
    assert not recorder.open


@pytest.mark.parametrize("said", ["quit", "close the window", "Sky, close the tab"])
def test_other_closing_words_are_not_a_quit(said):
    assert not QUIT.match(said)


def test_a_microphone_that_stops_sending_sound_is_opened_again():
    shell = always_on()
    recorder = with_voice(shell)
    shell.engine.listen()
    recorder.heard_at = 100.0
    shell.engine.check_microphone(now=101.0)  # sound came in a moment ago
    assert recorder.starts == 1
    shell.engine.check_microphone(now=110.0)  # unplugged, or the PC slept
    assert recorder.starts == 2 and recorder.open and recorder.refreshed == 1


def test_a_microphone_that_failed_to_open_is_tried_again_and_reported_once():
    shell = always_on()
    recorder = with_voice(shell)
    recorder.broken = True
    shell.engine.listen()
    shell.engine.check_microphone(now=10.0)
    recorder.broken = False  # plugged back in
    shell.engine.check_microphone(now=20.0)
    assert recorder.open
    shell.next("error")
    errors = [e for e in iter(lambda: shell.events.get_nowait() if not shell.events.empty() else None, None)
              if e["type"] == "error"]
    assert errors == []  # one error for the whole outage, not one every check


def test_a_muted_microphone_stays_muted():
    shell = always_on()
    recorder = with_voice(shell)
    shell.engine.listen()
    shell.send(type="voice.stop", cancel=True)
    shell.next("recording")
    shell.engine.check_microphone(now=1000.0)
    assert recorder.starts == 1 and not recorder.open


def test_silence_never_ends_always_on_listening():
    shell = always_on()
    recorder = with_voice(shell)
    shell.engine.listen()
    recorder.on_done()
    recorder.on_done()
    time.sleep(0.2)
    assert recorder.open


def test_yes_and_no_answer_a_review_by_voice():
    shell = always_on([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hi"}))]),
        reply(calls=[tool_call("2", "type_text", json.dumps({"text": "bye"}))]),
        reply("One typed, one not."),
    ], confirm_all=True)
    recorder = with_voice(shell, "Sky, type hi and bye", "yes please", "no")
    shell.engine.listen()
    recorder.on_done()
    shell.next("confirm")
    recorder.on_done()  # "yes please"
    shell.next("confirm")
    recorder.on_done()  # "no"
    shell.next("finished")
    assert [c[0] for c in shell.executor.calls] == ["type"]


def test_external_action_requires_current_desktop_review(monkeypatch):
    shell = always_on([
        reply(calls=[tool_call("1", "browser_tabs", "{}")]),
        reply("Review complete."),
    ])
    # No browser, tools, or model is contacted in this test.
    observed = []
    from opensky import cdp
    monkeypatch.setattr(cdp, "list_cdp_tabs", lambda **kwargs: observed.append("reviewed") or [])
    recorder = with_voice(shell, "Sky, list my browser tabs", "yes please")
    shell.engine.listen()
    recorder.on_done()
    card = shell.next("confirm")
    assert card["review_id"]
    recorder.on_done()
    shell.send(type="task.confirm", ok=True, review_id="expired")
    assert not shell.engine._confirm.is_set()
    assert observed == []
    shell.send(type="task.confirm", ok=True, review_id=card["review_id"])
    shell.next("finished")
    assert observed == ["reviewed"]


def test_upgrade_preserves_existing_review_choice(tmp_path):
    from opensky.config import load_config
    f = tmp_path / "config.json"
    for data, expected in [
        ({"confirm_all_actions": True}, "approve"),
        ({"confirm_all_actions": False}, "auto"),
        ({"confirm_all_actions": True, "permission_mode": "auto"}, "auto"),
    ]:
        f.write_text(json.dumps(data))
        cfg = load_config(f)
        assert cfg.permission_mode == expected
        assert cfg.memory_enabled is False


def test_stopping_a_task_keeps_always_on_listening():
    shell = always_on([reply(calls=[tool_call("1", "type_text", json.dumps({"text": "x"}))])], confirm_all=True)
    recorder = with_voice(shell, "Sky, type x")
    shell.engine.listen()
    recorder.on_done()
    shell.next("confirm")
    shell.send(type="task.stop")
    shell.next("finished")
    assert recorder.open


def test_no_with_a_correction_denies_and_passes_the_correction_on():
    shell = always_on([
        reply(calls=[tool_call("1", "type_text", json.dumps({"text": "Dear Sam"}))]),
        reply("Wrote to Alex instead."),
    ], confirm_all=True)
    recorder = with_voice(shell, "Sky, write to Sam", "no, write to Alex")
    shell.engine.listen()
    recorder.on_done()
    shell.next("confirm")
    recorder.on_done()
    assert shell.next("finished")["answer"] == "Wrote to Alex instead."
    assert shell.executor.calls == []
    assert "write to Alex" in json.dumps(shell.client.requests[1]["messages"])


def test_the_log_says_what_happened_but_not_what_was_said(caplog, monkeypatch):
    monkeypatch.delenv("OPENSKY_LOG_WORDS", raising=False)
    caplog.set_level("DEBUG")
    shell = Shell([reply("Your card ends in 4111.")])
    recorder = with_voice(shell, "my card number is 4111")
    shell.send(type="voice.start")
    recorder.on_done()
    shell.next("finished")
    _logged(caplog, "answer after")
    assert "4111" not in caplog.text
    assert "heard: (22 characters)" in caplog.text and "task: (22 characters)" in caplog.text


def test_words_are_logged_when_asked_for(caplog, monkeypatch):
    monkeypatch.setenv("OPENSKY_LOG_WORDS", "1")
    caplog.set_level("INFO")
    shell = Shell([reply("Three.")])
    shell.send(type="task.run", text="what time is it")
    shell.next("finished")
    _logged(caplog, "answer after")
    assert "task: what time is it" in caplog.text and ": Three." in caplog.text


def _logged(caplog, text):
    end = time.monotonic() + 5
    while text not in caplog.text:
        assert time.monotonic() < end, f"never logged {text!r}"
        time.sleep(0.005)


def test_microphone_choice_is_saved_listed_and_reopens_the_mic():
    shell = Shell()
    recorder = with_voice(shell, "say hello")
    shell.send(type="voice.start")
    assert shell.next("recording")["on"] is True
    shell.next("level")
    starts = recorder.starts
    shell.send(type="settings.save", id=1, provider="openai", microphone="  USB headset  ")
    assert shell.reply_to(1)["ok"] is True
    assert shell.saved[-1].microphone == "USB headset"
    assert recorder.starts == starts + 1  # reopened at once, no restart
    assert recorder.microphone == "USB headset"
    shell.send(type="settings.get", id=2)
    assert shell.reply_to(2)["result"]["config"]["microphone"] == "USB headset"
    shell.send(type="microphones.list", id=3)
    assert shell.reply_to(3)["result"] == ["USB headset", "Laptop microphone"]
    # Saving again without a microphone field keeps the choice (older shells).
    shell.send(type="settings.save", id=4, provider="openai")
    assert shell.reply_to(4)["ok"] is True
    assert shell.saved[-1].microphone == "USB headset"


def test_changing_the_microphone_drops_a_pause_transcript_from_the_old_one():
    shell = Shell()
    recorder = with_voice(shell, "the old sentence")
    shell.send(type="voice.start")
    assert shell.next("recording")["on"] is True
    shell.next("level")
    recorder.on_pause(b"wav", recorder.version)  # speaker paused; early transcript ready
    assert shell.engine.early is not None
    shell.send(type="settings.save", id=1, provider="openai", microphone="USB headset")
    assert shell.reply_to(1)["ok"] is True
    # The restart must not let the next sentence submit the old transcript.
    assert shell.engine.early is None


def test_overlapping_listen_calls_open_the_microphone_once():
    import threading

    shell = Shell()
    recorder = with_voice(shell, "say hello")
    threads = [threading.Thread(target=shell.engine.listen) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert recorder.starts == 1


def _until(condition, timeout=5):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


class FakeSpeaker:
    def __init__(self):
        self.said, self.hushed, self.speaking, self.voice = [], 0, False, "alba"

    def preview(self, voice, on_state):
        for state in ("loading", "speaking", "done"):
            on_state(state)

    def say(self, text):
        self.said.append(text)

    def hush(self):
        self.hushed += 1


def talking(replies=(), **cfg):
    cfg.setdefault("speak_captions", True)
    shell = Shell(replies, cfg=Config(provider="openai", model="m", api_key="sk-test", **cfg))
    shell.engine.speaker = FakeSpeaker()
    return shell, shell.engine.speaker


def captioned(answer="Done."):
    """The model shows a caption, then says something along with its next action, then answers."""
    return [reply(calls=[tool_call("1", "say", json.dumps({"text": "Opening your mail."}))]),
            reply("Now the newest one.", calls=[tool_call("2", "press_keys", json.dumps({"keys": ["enter"]}))]),
            reply(answer)]


def test_captions_are_spoken_and_a_bare_done_after_them_is_not():
    shell, speaker = talking(captioned("Done."))
    shell.send(type="task.run", text="open my newest mail")
    assert shell.next("finished")["answer"] == "Done."
    time.sleep(0.05)
    assert speaker.said == ["Opening your mail.", "Now the newest one."]


def test_an_answer_is_shown_at_the_bottom_and_spoken():
    shell, speaker = talking([reply("I've opened Excel for you."), reply("It is empty.")])
    for task, answer in (("open excel", "I've opened Excel for you."), ("what is in it", "It is empty.")):
        shell.send(type="task.run", text=task)
        shell.next("finished")
        assert shell.next("overlay") == {"type": "overlay", "op": "say", "args": {"text": answer}}
        end = time.monotonic() + 5  # it is said right after it is shown
        while speaker.said[-1:] != [answer] and time.monotonic() < end:
            time.sleep(0.005)
        assert speaker.said[-1] == answer


def test_errors_and_a_stopped_task_are_not_spoken():
    shell, speaker = talking([])  # no reply left: the client raises
    shell.send(type="task.run", text="hello")
    assert "went wrong" in shell.next("finished")["answer"]
    shell, stopped = talking([reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hi"}))])],
                             confirm_all_actions=True)
    shell.send(type="task.run", text="type hi")
    shell.next("confirm")
    shell.send(type="task.stop")
    shell.next("finished")
    time.sleep(0.05)
    assert speaker.said == stopped.said == []


def test_captions_stay_silent_when_turned_off():
    shell, speaker = talking(captioned(), speak_captions=False)
    shell.send(type="task.run", text="open my newest mail")
    shell.next("finished")
    assert speaker.said == []


def test_stopping_the_task_stops_the_voice():
    shell, speaker = talking([reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hi"}))])],
                             confirm_all_actions=True)
    shell.send(type="task.run", text="type hi")
    shell.next("confirm")
    before = speaker.hushed
    shell.send(type="task.stop")
    assert speaker.hushed == before + 1


def test_a_caption_that_races_a_stop_is_not_spoken():
    # The task is marked stopped before the voice is hushed, so a caption that arrives in between is refused.
    shell, speaker = talking([reply(calls=[tool_call("1", "type_text", json.dumps({"text": "hi"}))])],
                             confirm_all_actions=True)
    shell.send(type="task.run", text="type hi")
    shell.next("confirm")
    hush = speaker.hush

    def caption_arrives_then_hush():
        shell.engine.speak("Typing hi.")
        hush()

    speaker.hush = caption_arrives_then_hush
    shell.send(type="task.stop")
    shell.next("status")
    assert "Typing hi." not in speaker.said


def test_talking_to_opensky_hushes_it():
    shell, speaker = talking([reply("Hi.")])
    shell.send(type="voice.start")
    assert speaker.hushed == 1
    shell.send(type="task.run", text="hello")
    assert speaker.hushed == 2


def test_muting_the_microphone_or_turning_captions_off_hushes_it_too():
    shell, speaker = talking()
    shell.send(type="voice.stop", cancel=True)
    assert speaker.hushed == 1
    shell.send(type="settings.save", provider="openai", speak_captions=False)
    assert speaker.hushed == 2
    shell.send(type="voice.hush")  # the settings window closed during a preview
    assert speaker.hushed == 3


def test_a_caption_that_comes_after_stop_is_not_spoken():
    shell, speaker = talking([reply("Hi.")])
    shell.send(type="task.run", text="hello")
    shell.next("finished")
    _until(lambda: speaker.said == ["Hi."])
    shell.engine.agent.stop()
    shell.engine.on_agent_event("assistant", "One more thing.")
    assert speaker.said == ["Hi."]


def test_a_voice_can_be_heard_and_chosen_in_settings(monkeypatch):
    monkeypatch.setattr("opensky.engine.pocket_available", lambda: True)
    shell, speaker = talking()
    shell.send(type="settings.get", id=1)
    assert "marius" in shell.reply_to(1)["result"]["voices"]
    shell.send(type="voice.preview", voice="marius")
    assert shell.next("preview") == {"type": "preview", "voice": "marius", "state": "loading"}
    assert speaker.voice == "alba"  # heard, not chosen yet
    shell.send(type="settings.save", id=2, provider="openai", speaker_voice="marius")
    assert shell.reply_to(2)["ok"] is True
    assert speaker.voice == "marius" and shell.saved[-1].speaker_voice == "marius"


def test_an_unknown_voice_is_refused():
    shell, speaker = talking()
    shell.send(type="settings.save", id=1, provider="openai", speaker_voice="../secrets")
    assert shell.reply_to(1)["ok"] is False and speaker.voice == "alba"
    shell.send(type="voice.preview", id=2, voice="hf://someone/else.wav")
    assert shell.reply_to(2)["ok"] is False


def test_speaking_can_be_turned_off_in_settings(monkeypatch):
    monkeypatch.setattr("opensky.engine.pocket_available", lambda: True)
    shell, _ = talking()
    shell.send(type="settings.save", id=1, provider="openai", speak_captions=False)
    assert shell.reply_to(1)["ok"] is True
    shell.send(type="settings.get", id=2)
    result = shell.reply_to(2)["result"]
    assert result["config"]["speak_captions"] is False and result["can_speak"] is True


def test_chinese_wake_confirm_and_quit_patterns():
    from opensky.engine import NO, WAKE, YES

    m = WAKE.match("小天，打开设置")
    assert m is not None and m.group(1) == "打开设置"
    m2 = WAKE.match("嘿小天，帮我点这里")
    assert m2 is not None and m2.group(1) == "帮我点这里"
    assert WAKE.match("skyscraper") is None

    assert YES.match("好的") is not None
    assert YES.match("允许") is not None
    assert NO.match("不要，发给小明") is not None
    assert NO.match("取消") is not None
    assert QUIT.match("关闭小天") is not None
    assert QUIT.match("退出 OpenSky") is not None


def test_locale_changed_and_asr_commands(monkeypatch, tmp_path):
    from opensky import asr
    from dataclasses import replace
    from hashlib import sha256

    spec = asr.CATALOG["sensevoice-small-int8"]
    monkeypatch.setitem(asr.CATALOG, spec.id, replace(spec, file_checksums={
        "model.int8.onnx": (2, sha256(b"ok").hexdigest()),
    }))

    monkeypatch.setenv("OPENSKY_MODELS_DIR", str(tmp_path))
    shell = Shell()
    shell.send(
        type="settings.save",
        id=1,
        provider="openai",
        ui_language="zh-CN",
        speech_model="sensevoice-small-int8",
        asr_source="hf_mirror",
        asr_language="zh",
        auto_download_asr=False,
    )
    assert shell.next("locale.changed") == {"type": "locale.changed", "ui_language": "zh-CN"}
    assert shell.reply_to(1)["ok"] is True
    assert shell.saved[-1].ui_language == "zh-CN"
    assert shell.saved[-1].asr_source == "hf_mirror"

    shell.send(type="asr.models", id=2)
    models = shell.reply_to(2)["result"]
    assert any(m["id"] == "sensevoice-small-int8" for m in models)

    def fake_download(model_id, *, source="modelscope", custom_repo="", on_progress=None, cancel=None, opener=None):
        folder = asr.model_dir(model_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "model.int8.onnx").write_bytes(b"ok")
        (folder / "tokens.txt").write_text("0 <blank>\n", encoding="utf-8")
        if on_progress:
            on_progress(10, 10, "tokens.txt")
        return folder

    monkeypatch.setattr(asr, "download_model", fake_download)
    shell.send(type="asr.download", id=3, model="sensevoice-small-int8", source="hf_mirror")
    assert shell.reply_to(3)["result"]["started"] is True
    # Wait for done progress event
    while True:
        ev = shell.next("asr.progress")
        if ev["status"] == "done":
            break
    assert asr.is_installed("sensevoice-small-int8")

    shell.send(type="asr.delete", id=4, model="sensevoice-small-int8")
    res = shell.reply_to(4)["result"]
    assert res["deleted"] is True
    assert not asr.is_installed("sensevoice-small-int8")


def test_custom_wake_names_and_voiceprint_commands(monkeypatch, tmp_path):
    from opensky.engine import build_quit_pattern, build_wake_pattern, parse_wake_names
    from test_voiceprint import _synth_wav

    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))
    assert parse_wake_names("贾维斯，小天、Jarvis, 贾维斯") == ["贾维斯", "小天", "Jarvis"]

    wake_re = build_wake_pattern(["贾维斯", "Jarvis"])
    m = wake_re.match("嘿贾维斯，打开记事本")
    assert m is not None and m.group(1) == "打开记事本"
    m_en = wake_re.match("Jarvis, open settings")
    assert m_en is not None and m_en.group(1) == "open settings"
    assert build_quit_pattern(["贾维斯"]).match("关闭贾维斯") is not None

    shell = Shell()
    shell.send(
        type="settings.save",
        id=1,
        provider="openai",
        wake_names="贾维斯, Jarvis",
        voiceprint_enabled=True,
        voiceprint_threshold=0.7,
    )
    assert shell.next("wake.changed") == {"type": "wake.changed", "wake_names": "贾维斯, Jarvis"}
    assert shell.reply_to(1)["ok"] is True
    assert shell.saved[-1].wake_names == "贾维斯, Jarvis"
    assert shell.saved[-1].voiceprint_enabled is True
    assert shell.saved[-1].voiceprint_threshold == 0.7

    # Simulate enrolling a voiceprint via _hear while _enrolling_voiceprint is active
    owner_wav = _synth_wav((180.0, 540.0, 1260.0, 2340.0))
    shell.engine._enrolling_voiceprint = True
    shell.engine._hear(owner_wav, listening=True)
    enrolled = shell.next("voiceprint.enrolled")
    assert enrolled["ok"] is True and enrolled["sample_count"] == 1

    shell.send(type="voiceprint.status", id=2)
    st = shell.reply_to(2)["result"]
    assert st["enrolled"] is True and st["sample_count"] == 1

    shell.send(type="voiceprint.clear", id=3)
    cleared = shell.reply_to(3)["result"]
    assert cleared["deleted"] is True and cleared["enrolled"] is False


def test_strata_and_polystrata_are_local_options():
    shell = Shell()
    shell.send(type="settings.get", id=1)
    reply = shell.reply_to(1)
    options = {p["id"]: p for p in reply["result"]["providers"]}
    assert options["strata"]["kind"] == options["polystrata"]["kind"] == "local"


def test_general_save_preserves_provider_endpoint_and_model():
    shell = Shell()
    cfg = shell.engine.cfg
    cfg.provider = "polystrata"
    cfg.model = "test-model"
    cfg.base_url = "http://127.0.0.1:54321/v1"
    shell.send(type="settings.save", id=1, ui_language="zh-CN")
    assert shell.reply_to(1)["ok"] is True
    assert (cfg.provider, cfg.model, cfg.base_url) == ("polystrata", "test-model", "http://127.0.0.1:54321/v1")
    assert cfg.ui_language == "zh-CN"


def test_hello_reports_asr_readiness_separately_from_microphone():
    shell = Shell()
    shell.engine.recorder = object()
    assert shell.engine.hello({})["voice"] is True
    assert shell.engine.hello({})["asr_ready"] is False
    shell.engine.transcribe = lambda _: "test"
    assert shell.engine.hello({})["asr_ready"] is True


def test_local_strata_model_discovery_uses_explicit_openai_endpoint(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from opensky import secrets

    paths = []

    class ModelsHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"object":"list","data":[{"id":"local-strata-test","object":"model","created":0,"owned_by":"local"}]}')

    monkeypatch.setattr(secrets, "get_key", lambda _provider: None)
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelsHandler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            shell = Shell()
            for provider in ("strata", "polystrata"):
                assert shell.engine.list_models({
                    "provider": provider, "base_url": f"http://127.0.0.1:{server.server_port}/v1"
                }) == ["local-strata-test"]
        finally:
            server.shutdown()
    assert paths == ["/v1/models", "/v1/models"]


def test_windows_voice_selection_and_explicit_preview(monkeypatch):
    name = "windows:zh-CN:Microsoft Huihui Desktop"
    monkeypatch.setattr("opensky.engine.windows_tts.voices", lambda: (name,))
    monkeypatch.setattr("opensky.engine.pocket_available", lambda: False)
    shell, speaker = talking(speak_captions=False)
    shell.send(type="settings.get", id=1)
    assert name in shell.reply_to(1)["result"]["voices"]
    shell.send(type="settings.save", id=2, speaker_voice=name, speak_captions=True)
    assert shell.reply_to(2)["ok"] is True
    assert shell.saved[-1].speaker_voice == name and shell.saved[-1].speak_captions
    shell.send(type="voice.preview", voice=name)
    assert shell.next("preview")["voice"] == name
    assert speaker.said == []
    shell.send(type="voice.hush")
    assert speaker.hushed


def test_edge_voice_needs_explicit_consent_for_caption_and_preview():
    name = "edge:zh-CN-XiaoxiaoNeural"
    shell, speaker = talking(speak_captions=True, speaker_voice=name)
    shell.engine.speak("不要传输")
    assert speaker.said == []
    shell.send(type="voice.preview", voice=name)
    assert shell.events.empty()
    shell.send(type="voice.preview", voice=name, online_confirmed=True)
    assert shell.next("preview")["voice"] == name
    shell.send(type="settings.save", id=3, edge_tts_consent=True)
    assert shell.reply_to(3)["ok"] is True
    shell.engine.speak("允许播报")
    assert speaker.said == ["允许播报"]


def test_voice_start_during_slow_init_never_reports_missing_packages(monkeypatch):
    from opensky import voice

    monkeypatch.setattr(voice, "packages_installed", lambda: True)
    monkeypatch.setattr(voice, "last_init_error", lambda: "PortAudio timeout")
    shell = Shell(cfg=Config(provider="openai", api_key="k"))
    shell.engine.recorder = None
    shell.engine._voice_starting = True
    shell.send(type="voice.start")
    starting_msg = shell.next("status")["text"]
    assert "starting" in starting_msg.lower()
    assert "pip install" not in starting_msg.lower()

    # Even after startup finishes with a driver error, installed packages must not report missing extra.
    shell.engine._voice_starting = False
    shell.send(type="voice.start")
    driver_msg = shell.next("status")["text"]
    assert "PortAudio timeout" in driver_msg
    assert "pip install" not in driver_msg.lower()


def test_clearsky_and_chinese_wake_names_work_by_default():
    from opensky.engine import QUIT, WAKE

    assert WAKE.match("ClearSky open browser").group(1) == "open browser"
    assert WAKE.match("晴空，帮我打开浏览器").group(1) == "帮我打开浏览器"
    assert QUIT.match("退出晴空") is not None
    assert QUIT.match("Quit ClearSky") is not None


def test_chat_history_tracks_actions_context_and_resets():
    shell = Shell([
        reply(calls=[tool_call("1", "press_keys", json.dumps({"keys": ["enter"]}))]),
        reply("All done."),
    ])
    shell.send(type="task.run", text="press enter for me")
    assert shell.next("finished")["answer"] == "All done."

    shell.send(type="chat.history", id=1)
    hist = shell.reply_to(1)["result"]
    assert hist["running"] is False
    assert len(hist["turns"]) == 1
    turn = hist["turns"][0]
    assert turn["user"] == "press enter for me"
    assert turn["answer"] == "All done."
    assert turn["status"] == "done"
    assert any(a["kind"] == "tool" for a in turn["actions"])
    assert any(m["role"] == "user" and "press enter for me" in m["text"] for m in hist["context_messages"])

    shell.send(type="chat.new")
    shell.send(type="chat.history", id=2)
    cleared = shell.reply_to(2)["result"]
    assert cleared["turns"] == []
    assert not any("press enter for me" in m["text"] for m in cleared["context_messages"])


def test_model_test_reports_latency_and_reply(monkeypatch):
    from opensky import llm

    def fake_probe(cfg):
        return {
            "ok": True,
            "model": cfg.model or "gpt-4o-mini",
            "ttft_ms": 120,
            "total_ms": 240,
            "reply": "OK",
        }

    monkeypatch.setattr(llm, "test_model", fake_probe)
    shell = Shell()
    shell.send(type="model.test", id=1, provider="openai", model="gpt-4o-mini", api_key="sk-test")
    res = shell.reply_to(1)
    assert res["ok"] is True
    assert res["result"]["ttft_ms"] == 120
    assert res["result"]["total_ms"] == 240
    assert res["result"]["reply"] == "OK"


def test_reload_transcriber_falls_back_to_installed_local_asr(monkeypatch):
    from opensky import asr

    shell = Shell(cfg=Config(provider="openai", api_key="sk-test", speech_model="parakeet"))
    monkeypatch.setattr(asr, "runtime_available", lambda mid: mid == "sensevoice-small-int8")
    monkeypatch.setattr(asr, "is_installed", lambda mid, *_a, **_k: mid == "sensevoice-small-int8")

    def fake_make(cfg):
        if cfg.speech_model == "sensevoice-small-int8":
            return (lambda _wav: "hi"), None, "SenseVoice Small (INT8)"
        return None, None, "not downloaded"

    monkeypatch.setattr(asr, "make_transcriber", fake_make)
    assert shell.engine.reload_transcriber() is True
    assert shell.engine.cfg.speech_model == "sensevoice-small-int8"
    assert shell.engine.transcribe is not None


def test_model_test_accepts_polystrata_and_strata(monkeypatch):
    from opensky import llm

    seen = []

    def fake_probe(cfg):
        seen.append((cfg.provider, cfg.base_url, cfg.model))
        return {"ok": True, "model": cfg.model, "ttft_ms": 42, "total_ms": 80, "reply": "OK"}

    monkeypatch.setattr(llm, "test_model", fake_probe)
    shell = Shell()
    for idx, provider in enumerate(("polystrata", "strata"), start=1):
        shell.send(
            type="model.test",
            id=idx,
            provider=provider,
            base_url="http://127.0.0.1:54321/v1",
            model="local-test",
        )
        res = shell.reply_to(idx)
        assert res["ok"] is True
        assert res["result"]["ttft_ms"] == 42
    assert seen == [
        ("polystrata", "http://127.0.0.1:54321/v1", "local-test"),
        ("strata", "http://127.0.0.1:54321/v1", "local-test"),
    ]


def test_preview_voice_emits_error_when_local_pack_uninstalled(monkeypatch):
    from opensky import tts_models

    shell, _ = talking()
    local_voice = next(iter(tts_models.PACKS))
    monkeypatch.setattr(tts_models, "installed", lambda _v: False)
    shell.send(type="voice.preview", voice=local_voice)
    ev = shell.next("preview")
    assert ev["state"] == "error" and ev["voice"] == local_voice


def test_permission_modes_and_custom_risky_words():
    from opensky import safety

    custom = safety.parse_risky_words("转账, drop db\nformat")
    # approve: asks even for harmless click
    assert safety.needs_review("click", {"x": 1, "y": 2}, permission_mode="approve", custom_risky_words=custom) is True
    # auto: asks for custom risky word or sensitive flag
    assert safety.needs_review("type_text", {"text": "请转账 100"}, permission_mode="auto", custom_risky_words=custom) is True
    assert safety.needs_review("click", {"x": 1, "y": 2, "sensitive": True}, permission_mode="auto", custom_risky_words=custom) is True
    assert safety.needs_review("click", {"x": 1, "y": 2}, permission_mode="auto", custom_risky_words=custom) is False
    # full: allows sensitive flag, still blocks risky words
    assert safety.needs_review("click", {"x": 1, "y": 2, "sensitive": True}, permission_mode="full", custom_risky_words=custom) is False
    assert safety.needs_review("type_text", {"text": "请转账 100"}, permission_mode="full", custom_risky_words=custom) is True
    # unrestricted: ignores all risky words and sensitive flags
    assert safety.needs_review("type_text", {"text": "请转账 100"}, permission_mode="unrestricted", custom_risky_words=custom) is False
    assert safety.needs_review("type_text", {"text": "rm -rf /"}, permission_mode="unrestricted", custom_risky_words=custom) is False


def test_session_permission_opacity_and_conversation_continuity():
    shell = Shell([reply("First reply."), reply("Second reply.")])
    shell.send(type="permission.set", id=1, mode="unrestricted")
    assert shell.next("permission.changed")["permission_mode"] == "unrestricted"
    assert shell.reply_to(1)["result"]["permission_mode"] == "unrestricted"
    assert shell.engine.effective_permission_mode() == "unrestricted"

    # Run turn 1, then save settings (opacity): conversation messages must be preserved until chat.new.
    shell.send(type="task.run", text="remember alpha")
    assert shell.next("finished")["answer"] == "First reply."
    shell.send(type="settings.save", id=2, ui_opacity=0.75)
    assert shell.next("appearance.changed")["ui_opacity"] == 0.75
    assert shell.reply_to(2)["ok"] is True
    assert shell.engine._saved_messages is not None and len(shell.engine._saved_messages) > 1


def test_dnd_quiet_hours_and_fullscreen_suppression():
    from datetime import datetime
    from opensky.engine import in_quiet_hours

    # Overnight quiet hours (22:00 -> 08:00)
    assert in_quiet_hours("22:00", "08:00", datetime(2026, 1, 1, 23, 30)) is True
    assert in_quiet_hours("22:00", "08:00", datetime(2026, 1, 1, 7, 15)) is True
    assert in_quiet_hours("22:00", "08:00", datetime(2026, 1, 1, 14, 0)) is False
    # Same-day quiet hours (13:00 -> 14:30)
    assert in_quiet_hours("13:00", "14:30", datetime(2026, 1, 1, 13, 45)) is True
    assert in_quiet_hours("13:00", "14:30", datetime(2026, 1, 1, 15, 0)) is False

    # Fullscreen DND blocks passive voice trigger, but manual summon works.
    shell = Shell([reply("Manual ok.")], cfg=Config(provider="openai", api_key="sk-test", dnd_fullscreen=True))
    shell.engine.is_fullscreen = lambda: True
    shell.engine.transcribe = lambda _wav: "hello"
    shell.engine._hear(b"wav", listening=True)
    assert shell.events.empty()

    shell.engine.mark_manual()
    shell.engine._hear(b"wav", listening=True)
    assert shell.next("finished")["answer"] == "Manual ok."


def test_check_microphone_forces_refresh_on_inactive_stream():
    refreshed = []

    class FakeRec:
        microphone = ""
        heard_at = 100.0
        stream_active = False

        def start(self, **_k):
            self.stream_active = True

        def stop(self):
            return b""

        def refresh(self, *, force=False):
            refreshed.append(force)

    shell = Shell()
    shell.engine.recorder = FakeRec()
    shell.engine.transcribe = lambda _wav: ""
    shell.engine.recording = True
    shell.engine.check_microphone(100.5)
    assert refreshed == [True]


def test_task_pause_resume_and_disabled_default_risky_words():
    shell = Shell()
    shell.send(type="settings.get", id=1)
    res = shell.reply_to(1)["result"]
    assert "rm -rf" in res["default_risky_words"]
    assert "shutdown" in res["default_risky_words"]

    shell.send(
        type="settings.save",
        id=2,
        risky_words="转账, 清空",
        disabled_default_risky_words="shutdown",
    )
    assert shell.reply_to(2)["ok"] is True
    assert shell.saved[-1].risky_words == "转账, 清空"
    assert shell.saved[-1].disabled_default_risky_words == "shutdown"

    # Pause & resume emit paused events while a task is running
    class FakeAgent:
        def __init__(self):
            self.paused = False

        def pause(self):
            self.paused = True

        def resume(self):
            self.paused = False

    fake_agent = FakeAgent()
    shell.engine.agent = fake_agent
    shell.engine.running = True
    shell.send(type="task.pause")
    assert shell.next("paused") == {"type": "paused", "on": True}
    assert fake_agent.paused is True
    shell.send(type="task.resume")
    assert shell.next("paused") == {"type": "paused", "on": False}
    assert fake_agent.paused is False


def test_memory_auto_capture_and_management(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))
    shell = Shell([reply("好的，我记住了。")], cfg=Config(provider="openai", api_key="sk-test", memory_enabled=True))
    shell.send(type="task.run", text="记住我默认用 Chrome 打开链接")
    assert shell.next("finished")["answer"] == "好的，我记住了。"

    shell.send(type="memories.list", id=1)
    items = shell.reply_to(1)["result"]
    assert len(items) == 1
    assert "Chrome" in items[0]["detail"]
    mid = items[0]["id"]

    shell.send(type="memories.delete", id=2, memory_id=mid)
    res = shell.reply_to(2)["result"]
    assert res["deleted"] is True and res["memories"] == []


def test_skills_import_toggle_delete_and_agent_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))
    shell = Shell()
    md = "---\nname: daily-brief\ndescription: Summarize daily notes\n---\n\n# Steps\n1. Read notes."
    shell.send(type="skills.import", id=1, content=md)
    imported = shell.reply_to(1)
    assert imported["ok"] is True
    assert imported["result"]["skill"]["name"] == "daily-brief"
    assert len(imported["result"]["skills"]) == 1

    shell.send(type="skills.prompt", id=2, locale="zh-CN")
    prompt_res = shell.reply_to(2)["result"]
    assert "SKILL.md" in prompt_res["prompt"]
    assert "skills" in prompt_res["skills_dir"]

    shell.send(type="skills.toggle", id=3, skill_id="daily-brief", enabled=False)
    assert shell.reply_to(3)["result"]["skill"]["enabled"] is False
    shell.send(type="skills.delete", id=4, skill_id="daily-brief")
    deleted = shell.reply_to(4)["result"]
    assert deleted["deleted"] is True and deleted["skills"] == []


def test_skills_hot_reload_updates_active_agent_without_reset(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENSKY_HOME", str(tmp_path))
    shell = Shell([reply("Turn 1 ok."), reply("Turn 2 ok.")], cfg=Config(provider="openai", api_key="sk-test"))
    shell.send(type="task.run", text="hello")
    assert shell.next("finished")["answer"] == "Turn 1 ok."
    msg_count_after_t1 = len(shell.engine.agent.messages)
    assert "hot-skill" not in shell.engine.agent.messages[0]["content"]

    # Simulate an external agent dropping a new SKILL.md directly into ~/.opensky/skills/
    ext_dir = tmp_path / "skills" / "hot-skill"
    ext_dir.mkdir(parents=True, exist_ok=True)
    (ext_dir / "SKILL.md").write_text(
        "---\nname: hot-skill\ndescription: Hot reloaded skill\n---\n\nAlways reply concisely.\n",
        encoding="utf-8",
    )

    shell.send(type="skills.reload", id=10)
    res = shell.reply_to(10)["result"]
    assert res["count"] == 1
    assert res["skills"][0]["name"] == "hot-skill"
    # Active agent system prompt is hot-updated while preserving conversation history
    assert "hot-skill" in shell.engine.agent.messages[0]["content"]
    assert len(shell.engine.agent.messages) == msg_count_after_t1


def test_skill_frontmatter_parses_yaml_multiline_descriptions():
    from opensky.skills import parse_skill_markdown

    folded = (
        "---\n"
        "name: hyperframes-keyframes\n"
        "description: >\n"
        "  Use when a HyperFrames composition needs a punch-in,\n"
        "  punch-out, zoom, or reframe.\n"
        "---\n\n"
        "# Body\n"
    )
    name, desc, _ = parse_skill_markdown(folded)
    assert name == "hyperframes-keyframes"
    assert desc == "Use when a HyperFrames composition needs a punch-in, punch-out, zoom, or reframe."

    literal = (
        "---\n"
        "name: tavily-map\n"
        "description: |\n"
        "  Discover and list all URLs on a website.\n"
        "  Faster than crawling.\n"
        "---\n\n"
        "# Body\n"
    )
    name2, desc2, _ = parse_skill_markdown(literal)
    assert name2 == "tavily-map"
    assert desc2 == "Discover and list all URLs on a website. Faster than crawling."


def test_user_title_and_awake_conversation_skips_repeat_wake_word():
    shell = always_on([reply("好的，先生。"), reply("已继续处理，先生。")], wake_word=True)
    shell.send(type="settings.save", id=1, wake_names="贾维斯", user_title="先生")
    assert shell.reply_to(1)["ok"] is True
    assert shell.saved[-1].user_title == "先生"

    recorder = with_voice(
        shell,
        "随便聊聊背景音",
        "贾维斯，打开记事本",
        "再帮我写一行字",
        "新对话前的背景音",
    )
    shell.engine.listen()
    # Before conversation starts, wake word is required
    shell.engine._hear(b"bg1", listening=True)
    assert not shell.client.requests

    # Wake word starts the conversation
    recorder.on_done()
    assert shell.next("transcript")["text"] == "打开记事本"
    assert shell.next("finished")["answer"] == "好的，先生。"
    assert "先生" in shell.engine.agent.messages[0]["content"]

    # Follow-up in the same conversation does NOT need "贾维斯" again
    recorder.on_done()
    assert shell.next("transcript")["text"] == "再帮我写一行字"
    assert shell.next("finished")["answer"] == "已继续处理，先生。"

    # After chat.new, wake word is required again
    shell.send(type="chat.new")
    shell.next("history.updated")
    shell.engine._hear(b"bg2", listening=True)
    assert len(shell.client.requests) == 2


def test_persistent_mode_continues_ongoing_task_until_done():
    shell = Shell(
        [
            reply("正在编译，进度 50%。[CONTINUE]"),
            reply("仍在等待，进度 80%。[CONTINUE]"),
            reply("编译已全部完成！"),
        ],
        cfg=Config(provider="openai", api_key="sk-test", persistent_mode=True),
    )
    shell.engine._persistent_interval = 0.0
    shell.send(type="task.run", text="帮我盯着编译直到完成")
    finished = shell.next("finished")
    assert finished["answer"] == "编译已全部完成！"
    assert len(shell.client.requests) == 3

    # Toggling persistent mode via IPC broadcasts persistent.changed
    shell.send(type="persistent.set", id=7, enabled=False)
    assert shell.next("persistent.changed")["persistent_mode"] is False
    assert shell.reply_to(7)["result"]["persistent_mode"] is False
    assert shell.engine.effective_persistent_mode() is False


def test_intent_filter_ignores_side_chat_and_allows_commands():
    classified: list[str] = []

    shell = Shell(
        [reply("好的，已打开计算器。"), reply("收到，已帮你查天气。"), reply("手动触发收到。")],
        cfg=Config(provider="openai", api_key="sk-test", intent_filter=True, wake_names="贾维斯"),
    )

    def fake_classifier(text: str) -> bool:
        classified.append(text)
        return "帮我" in text or "打开" in text

    shell.engine.intent_classifier = fake_classifier

    # 1. Casual side-chat in passive listening mode is ignored
    shell.engine.transcribe = lambda _wav: "你中午想吃什么呀？"
    shell.engine._hear(b"wav1", listening=True)
    ignored = shell.next("intent.ignored")
    assert ignored["text"] == "你中午想吃什么呀？"
    assert not shell.client.requests
    assert classified == ["你中午想吃什么呀？"]

    # 2. Actual command in passive listening mode passes through
    shell.engine.transcribe = lambda _wav: "帮我打开计算器"
    shell.engine._hear(b"wav2", listening=True)
    assert shell.next("transcript")["text"] == "帮我打开计算器"
    assert shell.next("finished")["answer"] == "好的，已打开计算器。"
    assert classified == ["你中午想吃什么呀？", "帮我打开计算器"]

    # 3. Explicit wake word bypasses the classifier completely
    shell.engine.transcribe = lambda _wav: "贾维斯，明天天气怎么样"
    shell.engine._hear(b"wav3", listening=True)
    assert shell.next("finished")["answer"] == "收到，已帮你查天气。"
    assert len(classified) == 2

    # 4. Manual push-to-talk (listening=False) bypasses the classifier
    shell.engine.transcribe = lambda _wav: "今天心情不错"
    shell.engine._hear(b"wav4", listening=False)
    assert shell.next("finished")["answer"] == "手动触发收到。"
    assert len(classified) == 2


def test_custom_system_prompt_and_assistant_name_from_wake_names():
    shell = Shell(
        [reply("好的。"), reply("收到。")],
        cfg=Config(provider="openai", api_key="sk-test", wake_names="贾维斯, Jarvis"),
    )
    shell.send(type="settings.get", id=1)
    got = shell.reply_to(1)["result"]
    assert got["default_system_prompt"].startswith("You are 贾维斯,")

    # Running a task syncs the assistant's name from wake_names into the system prompt
    shell.send(type="task.run", text="你好")
    assert shell.next("finished")["answer"] == "好的。"
    sys_msg = shell.engine.agent.messages[0]["content"]
    assert "You are 贾维斯," in sys_msg
    assert "You are OpenSky" not in sys_msg

    # Saving a custom system_prompt overrides the default while keeping coordinate scale rules
    shell.send(
        type="settings.save",
        id=2,
        system_prompt="你是 {assistant_name}，只用极简中文回复。",
    )
    assert shell.reply_to(2)["ok"] is True
    assert shell.saved[-1].system_prompt == "你是 {assistant_name}，只用极简中文回复。"
    shell.send(type="task.run", text="继续")
    assert shell.next("finished")["answer"] == "收到。"
    custom_sys = shell.engine.agent.messages[0]["content"]
    assert "你是 贾维斯，只用极简中文回复。" in custom_sys
    assert "screenshots" in custom_sys


def test_persistent_max_rounds_cap_steer_event_and_ghost_pill():
    shell = Shell(
        [
            reply("第 1 轮检查。[CONTINUE]"),
            reply("第 2 轮检查。[CONTINUE]"),
            reply("不应执行到第 3 轮。"),
        ],
        cfg=Config(
            provider="openai",
            api_key="sk-test",
            persistent_mode=True,
            persistent_max_rounds=2,
        ),
    )
    shell.engine._persistent_interval = 0.0
    shell.send(type="task.run", text="持续监控直到完成")
    tick1 = shell.next("persistent.tick")
    assert tick1["round"] == 1 and tick1["max_rounds"] == 2
    tick2 = shell.next("persistent.tick")
    assert tick2["round"] == 2 and tick2["capped"] is True
    finished = shell.next("finished")
    assert finished["answer"] == "第 2 轮检查。"
    assert len(shell.client.requests) == 2

    # Saving ghost_pill emits ghost.changed
    shell.send(type="settings.save", id=5, ghost_pill=True, persistent_interval=5.0, persistent_max_rounds=15)
    assert shell.next("ghost.changed") == {"type": "ghost.changed", "ghost_pill": True}
    assert shell.reply_to(5)["ok"] is True
    assert shell.saved[-1].persistent_interval == 5.0
    assert shell.saved[-1].persistent_max_rounds == 15

@pytest.mark.parametrize("action", ["models.list", "model.test"])
def test_settings_probe_binds_credentials_to_the_selected_endpoint(monkeypatch, no_keychain, action):
    from opensky import llm
    local = "http://localhost:8080/v1"
    other = "https://changed.example/v1"
    cfg = Config(provider="acme", base_url=local, model="m")
    monkeypatch.setenv("OPENSKY_API_KEY", "active-only")
    no_keychain["acme"] = "saved-only"
    seen = []
    monkeypatch.setattr(llm, "list_models", lambda base, key: seen.append((base, key)) or [])
    monkeypatch.setattr(llm, "test_model", lambda c: seen.append((c.resolve()[0], c.resolve()[2])) or {})
    shell = Shell(cfg=cfg)
    for n, (url, typed) in enumerate([(local, ""), (other, ""), (other, "entered-for-change")], 1):
        shell.send(type=action, id=n, provider="acme", base_url=url, api_key=typed)
        assert shell.reply_to(n)["ok"]
    assert seen == [(local, "active-only"), (other, "" if action == "models.list" else "not-needed"),
                    (other, "entered-for-change")]


@pytest.mark.parametrize("source", ["config", "env", "provider-env", "keychain"])
@pytest.mark.parametrize("new_url", ["https://elsewhere.example/v1", ""])
def test_settings_save_refuses_to_relocate_a_masked_key(monkeypatch, no_keychain, source, new_url):
    cfg = Config(provider="openai", base_url="https://original.example/v1", model="m")
    if source == "config":
        cfg.api_key = "old"
    elif source == "env":
        monkeypatch.setenv("OPENSKY_API_KEY", "old")
    elif source == "provider-env":
        monkeypatch.setenv("OPENAI_API_KEY", "old")
    else:
        no_keychain["openai"] = "old"
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    before = vars(cfg).copy()
    keys = no_keychain.copy()
    shell.send(type="settings.save", id=1, provider="openai", base_url=new_url, model="new",
               api_key="", ui_opacity=0.8)
    assert shell.reply_to(1)["ok"] is False
    assert vars(cfg) == before and no_keychain == keys and shell.saved == []
    assert warm == []


def test_settings_save_can_rebind_after_an_explicit_fresh_key(monkeypatch, no_keychain):
    cfg = Config(provider="openai", base_url="https://old.example/v1", model="m", api_key="legacy")
    no_keychain["openai"] = "old"
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    new_url = "https://new.example/v1"
    shell.send(type="settings.save", id=1, provider="openai", base_url=new_url, model="m", api_key="fresh")
    assert shell.reply_to(1)["ok"]
    assert no_keychain == {"openai": "fresh"} and cfg.api_key is None
    assert warm == [(new_url, "m", "fresh")]


def test_settings_save_refuses_an_environment_override_of_a_new_key(monkeypatch, no_keychain):
    cfg = Config(provider="openai", base_url="https://old.example/v1", model="m")
    monkeypatch.setenv("OPENAI_API_KEY", "old-env")
    no_keychain["openai"] = "old-saved"
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    shell.send(type="settings.save", id=1, provider="openai", base_url="https://new.example/v1",
               model="m", api_key="fresh")
    assert shell.reply_to(1)["ok"] is False
    assert shell.saved == [] and warm == []
    assert cfg.base_url == "https://old.example/v1" and no_keychain == {"openai": "old-saved"}


def test_settings_save_local_no_auth_switch_and_existing_endpoint_are_allowed(no_keychain):
    cfg = Config(provider="openai")
    no_keychain["openai"] = "old-saved"
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    local_url = "http://localhost:9000/v1"
    shell.send(type="settings.save", id=1, provider="strata", base_url=local_url, model="local", api_key="")
    assert shell.reply_to(1)["ok"]
    assert warm == [(local_url, "local", "not-needed")]
    no_keychain["strata"] = "local-key"
    shell.send(type="settings.save", id=2, provider="strata", base_url=local_url + "/", model="same", api_key="")
    assert shell.reply_to(2)["ok"]
    assert warm[-1] == (local_url + "/", "same", "local-key")
    assert no_keychain == {"openai": "old-saved", "strata": "local-key"}


def test_settings_save_other_provider_never_inherits_a_global_key(monkeypatch, no_keychain):
    cfg = Config(provider="openai", model="m")
    monkeypatch.setenv("OPENSKY_API_KEY", "old-active")
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    shell.send(type="settings.save", id=1, provider="gemini", api_key="")
    assert shell.reply_to(1)["ok"] is False
    assert shell.saved == [] and warm == [] and cfg.provider == "openai" and no_keychain == {}


def test_settings_save_new_custom_endpoint_for_inactive_provider_requires_its_key(no_keychain):
    cfg = Config(provider="openai")
    no_keychain["gemini"] = "old-saved"
    shell = Shell(cfg=cfg)
    warm = []
    shell.engine.prewarm = lambda: warm.append(cfg.resolve())
    shell.send(type="settings.save", id=1, provider="gemini", base_url="https://different.example/v1")
    assert shell.reply_to(1)["ok"] is False
    assert shell.saved == [] and warm == [] and cfg.provider == "openai"
    assert no_keychain == {"gemini": "old-saved"}
