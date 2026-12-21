"""Full-duplex realtime multimodal session abstraction.

Provides a provider-agnostic transport interface so ClearSky can upgrade from
turn-based screenshot + cascaded ASR/TTS loops to native audio + video
full-duplex protocols (OpenAI Realtime / GPT-Live, Gemini Live, MiniCPM-o).
"""

from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterator, Literal

RealtimeProvider = Literal["openai_realtime", "gemini_live", "minicpm_o"]


@dataclass(frozen=True)
class RealtimeConfig:
    provider: RealtimeProvider = "openai_realtime"
    endpoint: str = ""
    model: str = ""
    api_key: str = ""
    sample_rate: int = 16_000
    video_fps: float = 1.0
    voice: str = "alloy"
    instructions: str = ""
    tools: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class RealtimeEvent:
    """Normalized event emitted by any full-duplex realtime backend."""

    kind: Literal[
        "session.ready",
        "audio.delta",
        "text.delta",
        "transcript.final",
        "tool.call",
        "barge_in",
        "response.done",
        "error",
        "closed",
    ]
    payload: dict[str, Any] = field(default_factory=dict)


class RealtimeSession(ABC):
    """Base contract for native full-duplex audio + video + tool-calling sessions."""

    def __init__(self, config: RealtimeConfig) -> None:
        self.config = config
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    @abstractmethod
    def connect(self) -> None:
        """Open the bidirectional transport stream and send session configuration."""

    @abstractmethod
    def build_audio_message(self, pcm16_bytes: bytes) -> dict[str, Any]:
        """Encode a PCM16 audio chunk into the provider's wire message."""

    @abstractmethod
    def build_video_frame_message(self, jpeg_bytes: bytes, *, timestamp_ms: int | None = None) -> dict[str, Any]:
        """Encode a JPEG desktop/camera frame into the provider's wire message."""

    @abstractmethod
    def build_tool_result_message(self, call_id: str, output: str) -> dict[str, Any]:
        """Encode a desktop tool execution result back into the live stream."""

    @abstractmethod
    def build_cancel_message(self) -> dict[str, Any]:
        """Encode an immediate barge-in / response cancellation message."""

    @abstractmethod
    def parse_server_message(self, raw: dict[str, Any]) -> list[RealtimeEvent]:
        """Translate a provider wire message into normalized RealtimeEvent objects."""

    def events(self) -> Iterator[RealtimeEvent]:
        return iter(())

    def close(self) -> None:
        self._connected = False


class OpenAIRealtimeAdapter(RealtimeSession):
    """Wire-protocol adapter for OpenAI Realtime / GPT-Live WebSocket sessions."""

    def connect(self) -> None:
        self._connected = True

    def build_session_update(self) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "model": self.config.model or "gpt-realtime",
                "instructions": self.config.instructions,
                "voice": self.config.voice,
                "modalities": ["audio", "text"],
                "tools": self.config.tools,
            },
        }

    def build_audio_message(self, pcm16_bytes: bytes) -> dict[str, Any]:
        return {
            "type": "input_audio_buffer.append",
            "audio": base64.b64encode(pcm16_bytes).decode("ascii"),
        }

    def build_video_frame_message(self, jpeg_bytes: bytes, *, timestamp_ms: int | None = None) -> dict[str, Any]:
        msg: dict[str, Any] = {
            "type": "input_image_buffer.append",
            "mime_type": "image/jpeg",
            "image": base64.b64encode(jpeg_bytes).decode("ascii"),
        }
        if timestamp_ms is not None:
            msg["timestamp_ms"] = timestamp_ms
        return msg

    def build_tool_result_message(self, call_id: str, output: str) -> dict[str, Any]:
        return {
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": call_id,
                "output": output,
            },
        }

    def build_cancel_message(self) -> dict[str, Any]:
        return {"type": "response.cancel"}

    def parse_server_message(self, raw: dict[str, Any]) -> list[RealtimeEvent]:
        kind = str(raw.get("type") or "")
        if kind == "session.created":
            return [RealtimeEvent("session.ready", {"session": raw.get("session", {})})]
        if kind == "response.audio.delta":
            return [RealtimeEvent("audio.delta", {"delta": str(raw.get("delta") or "")})]
        if kind in ("response.text.delta", "response.audio_transcript.delta"):
            return [RealtimeEvent("text.delta", {"delta": str(raw.get("delta") or "")})]
        if kind == "conversation.item.input_audio_transcription.completed":
            return [RealtimeEvent("transcript.final", {"text": str(raw.get("transcript") or "")})]
        if kind == "input_audio_buffer.speech_started":
            return [RealtimeEvent("barge_in", {})]
        if kind == "response.function_call_arguments.done":
            return [
                RealtimeEvent(
                    "tool.call",
                    {
                        "call_id": str(raw.get("call_id") or ""),
                        "name": str(raw.get("name") or ""),
                        "arguments": str(raw.get("arguments") or "{}"),
                    },
                )
            ]
        if kind == "response.done":
            return [RealtimeEvent("response.done", {})]
        if kind == "error":
            return [RealtimeEvent("error", {"error": raw.get("error", {})})]
        return []


class MiniCPMoRealtimeAdapter(RealtimeSession):
    """Wire-protocol adapter for MiniCPM-o / PineaCam streaming full-duplex sessions."""

    def connect(self) -> None:
        self._connected = True

    def build_audio_message(self, pcm16_bytes: bytes) -> dict[str, Any]:
        return {
            "type": "stream.chunk",
            "modality": "audio",
            "sample_rate": self.config.sample_rate,
            "data": base64.b64encode(pcm16_bytes).decode("ascii"),
        }

    def build_video_frame_message(self, jpeg_bytes: bytes, *, timestamp_ms: int | None = None) -> dict[str, Any]:
        msg: dict[str, Any] = {
            "type": "stream.chunk",
            "modality": "video",
            "mime_type": "image/jpeg",
            "data": base64.b64encode(jpeg_bytes).decode("ascii"),
        }
        if timestamp_ms is not None:
            msg["timestamp_ms"] = timestamp_ms
        return msg

    def build_tool_result_message(self, call_id: str, output: str) -> dict[str, Any]:
        return {
            "type": "tool.result",
            "call_id": call_id,
            "output": output,
        }

    def build_cancel_message(self) -> dict[str, Any]:
        return {"type": "stream.interrupt"}

    def parse_server_message(self, raw: dict[str, Any]) -> list[RealtimeEvent]:
        kind = str(raw.get("type") or "")
        if kind == "ready":
            return [RealtimeEvent("session.ready", dict(raw))]
        if kind == "audio":
            return [RealtimeEvent("audio.delta", {"delta": str(raw.get("data") or "")})]
        if kind == "text":
            return [RealtimeEvent("text.delta", {"delta": str(raw.get("text") or "")})]
        if kind == "interrupt":
            return [RealtimeEvent("barge_in", {})]
        if kind == "tool_call":
            return [
                RealtimeEvent(
                    "tool.call",
                    {
                        "call_id": str(raw.get("call_id") or ""),
                        "name": str(raw.get("name") or ""),
                        "arguments": str(raw.get("arguments") or "{}"),
                    },
                )
            ]
        if kind == "done":
            return [RealtimeEvent("response.done", {})]
        if kind == "error":
            return [RealtimeEvent("error", {"message": str(raw.get("message") or "unknown error")})]
        return []


def build_realtime_session(config: RealtimeConfig) -> RealtimeSession:
    """Instantiate the matching full-duplex adapter for *config.provider*."""
    if config.provider == "minicpm_o":
        return MiniCPMoRealtimeAdapter(config)
    return OpenAIRealtimeAdapter(config)
