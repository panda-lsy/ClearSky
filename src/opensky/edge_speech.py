# Edge read-aloud is an online service. Never called by discovery or warm-up.
import asyncio
import importlib.util
import shutil
import subprocess

PREFIX = "edge:"
VOICES = (
    "edge:zh-CN-XiaoxiaoNeural",
    "edge:zh-CN-YunxiNeural",
    "edge:zh-CN-XiaoyiNeural",
    "edge:zh-CN-YunjianNeural",
    "edge:en-US-AriaNeural",
    "edge:en-US-GuyNeural",
)


def available():
    return bool(importlib.util.find_spec("edge_tts") and shutil.which("ffmpeg")
                and importlib.util.find_spec("sounddevice") and importlib.util.find_spec("numpy"))


async def _fetch(text, voice, stop):
    import edge_tts

    if stop.is_set():
        return b""

    async def stream():
        audio = bytearray()
        async for chunk in edge_tts.Communicate(text, voice.removeprefix(PREFIX)).stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk["data"])
                if len(audio) > 8 * 1024 * 1024:
                    raise RuntimeError("Edge TTS audio exceeds size limit")
        return bytes(audio)

    task = asyncio.create_task(stream())
    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 25
        while not task.done():
            if stop.is_set():
                return b""
            if loop.time() >= deadline:
                raise TimeoutError("Edge TTS network timeout")
            await asyncio.sleep(0.05)
        return task.result()
    finally:
        if not task.done():
            task.cancel()


def synthesize(text, voice, stop):
    import numpy as np

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or voice not in VOICES or stop.is_set():
        return [], 24000
    data = asyncio.run(_fetch(text, voice, stop))
    if not data or stop.is_set():
        return [], 24000
    decoded = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-f", "mp3", "-i", "pipe:0",
         "-f", "f32le", "-ac", "1", "-ar", "24000", "pipe:1"],
        input=data, capture_output=True, check=True, timeout=8,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return np.frombuffer(decoded.stdout, dtype="<f4"), 24000
