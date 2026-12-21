"""Tests for native full-duplex realtime adapters, fast intent heuristics, and screen diff bbox."""

from __future__ import annotations

from PIL import Image, ImageDraw

from opensky.llm import fast_classify_addressed
from opensky.realtime import (
    MiniCPMoRealtimeAdapter,
    OpenAIRealtimeAdapter,
    RealtimeConfig,
    build_realtime_session,
)
from opensky.screen import changed_bbox


def test_openai_realtime_adapter_encode_and_parse():
    cfg = RealtimeConfig(provider="openai_realtime", model="gpt-realtime", voice="alloy", instructions="Be concise.")
    sess = build_realtime_session(cfg)
    assert isinstance(sess, OpenAIRealtimeAdapter)
    sess.connect()
    assert sess.connected is True

    audio_msg = sess.build_audio_message(b"\x01\x02\x03\x04")
    assert audio_msg["type"] == "input_audio_buffer.append"
    assert audio_msg["audio"]

    video_msg = sess.build_video_frame_message(b"\xff\xd8\xff", timestamp_ms=1234)
    assert video_msg["type"] == "input_image_buffer.append"
    assert video_msg["timestamp_ms"] == 1234

    tool_msg = sess.build_tool_result_message("call_1", "Clicked OK")
    assert tool_msg["item"]["call_id"] == "call_1"
    assert sess.build_cancel_message() == {"type": "response.cancel"}

    evs = sess.parse_server_message({"type": "input_audio_buffer.speech_started"})
    assert len(evs) == 1 and evs[0].kind == "barge_in"

    tool_evs = sess.parse_server_message(
        {"type": "response.function_call_arguments.done", "call_id": "c1", "name": "click", "arguments": '{"x":10,"y":20}'}
    )
    assert tool_evs[0].kind == "tool.call"
    assert tool_evs[0].payload["name"] == "click"


def test_minicpm_o_realtime_adapter_encode_and_parse():
    cfg = RealtimeConfig(provider="minicpm_o", sample_rate=16000)
    sess = build_realtime_session(cfg)
    assert isinstance(sess, MiniCPMoRealtimeAdapter)

    chunk = sess.build_video_frame_message(b"jpeg", timestamp_ms=500)
    assert chunk["type"] == "stream.chunk" and chunk["modality"] == "video"
    assert sess.build_cancel_message() == {"type": "stream.interrupt"}

    evs = sess.parse_server_message({"type": "text", "text": "收到"})
    assert len(evs) == 1 and evs[0].kind == "text.delta" and evs[0].payload["delta"] == "收到"


def test_changed_bbox_detects_localized_change():
    a = Image.new("RGB", (200, 100), (20, 20, 20))
    b = a.copy()
    assert changed_bbox(a, b) is None

    draw = ImageDraw.Draw(b)
    draw.rectangle([40, 20, 80, 50], fill=(240, 240, 240))
    box = changed_bbox(a, b)
    assert box == (40, 20, 81, 51)


def test_fast_classify_addressed_heuristics():
    assert fast_classify_addressed("嗯") is False
    assert fast_classify_addressed("哈哈哈") is False
    assert fast_classify_addressed("yeah") is False
    assert fast_classify_addressed("帮我打开浏览器") is True
    assert fast_classify_addressed("open settings") is True
    assert fast_classify_addressed("你明天有空吗") is None


def test_crop_changed_region_and_agent_stagnation_recovery(executor):
    from opensky.agent import Agent
    from opensky.screen import Screenshot, crop_changed_region
    from opensky.tools import ToolBox
    from conftest import FakeClient, reply, tool_call

    base = Image.new("RGB", (400, 300), (30, 30, 30))
    changed = base.copy()
    ImageDraw.Draw(changed).rectangle([60, 50, 140, 110], fill=(240, 240, 240))
    res = crop_changed_region(base, changed)
    assert res is not None
    crop_img, (x1, y1, x2, y2) = res
    assert x1 <= 60 and y1 <= 50 and x2 >= 140 and y2 >= 110
    assert crop_img.width == x2 - x1 and crop_img.height == y2 - y1

    # Full-screen change skips redundant crop
    full_change = Image.new("RGB", (400, 300), (220, 220, 220))
    assert crop_changed_region(base, full_change) is None

    # Agent injects [Recovery hint: ...] after 2 stagnant clicks on an unchanging screen
    client = FakeClient([
        reply(calls=[tool_call("1", "click", '{"x": 50, "y": 50}')]),
        reply(calls=[tool_call("2", "click", '{"x": 50, "y": 50}')]),
        reply("Switched strategy and finished."),
    ])
    box = ToolBox(executor, capture=lambda: Screenshot(image=base.copy(), scale=1.0, left=0, top=0), sleep=lambda _s: None)
    agent = Agent(client, "test-model", box, settle_seconds=0)
    ans = agent.run("click the button")
    assert ans == "Switched strategy and finished."
    # Check that the 3rd request received the stagnation recovery hint
    last_req_msgs = client.requests[-1]["messages"]
    assert any(
        isinstance(m.get("content"), list)
        and any("Recovery hint" in str(p.get("text", "")) for p in m["content"])
        for m in last_req_msgs
    )
