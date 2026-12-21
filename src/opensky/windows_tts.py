import json
import subprocess
import sys
from functools import lru_cache

PREFIX = "windows:"
PS = ("powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command")
INIT = "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
LIST = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + INIT + "try { $s.GetInstalledVoices() | Where-Object Enabled | ForEach-Object { $_.VoiceInfo.Culture.Name + ':' + $_.VoiceInfo.Name } } finally { $s.Dispose() }"
SPEAK = INIT + "try { $p=[Console]::In.ReadToEnd() | ConvertFrom-Json; $s.SelectVoice([string]$p.voice); $s.Speak([string]$p.text) } finally { $s.Dispose() }"
SPEAK_LINES = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
    + INIT
    + "try { $p=[Console]::In.ReadToEnd() | ConvertFrom-Json; $s.SelectVoice([string]$p.voice); "
    + "for ($i=0; $i -lt $p.lines.Count; $i++) { [Console]::Out.WriteLine($i); [Console]::Out.Flush(); $s.Speak([string]$p.lines[$i]) } "
    + "} finally { $s.Dispose() }"
)


_cached_voices: tuple[str, ...] | None = None


def voices():
    global _cached_voices
    if _cached_voices:
        return _cached_voices
    if sys.platform != "win32":
        return ()
    try:
        result = subprocess.run((*PS, LIST), capture_output=True, encoding="utf-8",
                                timeout=12, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ()
    found = tuple(PREFIX + line.strip() for line in result.stdout.splitlines() if ":" in line)
    if found:
        _cached_voices = found
    return found


def speak(text, voice, stop):
    if voice not in voices():
        raise ValueError("Windows voice is not installed")
    name = voice.split(":", 2)[2]
    with subprocess.Popen((*PS, SPEAK), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        assert proc.stdin is not None
        try:
            proc.stdin.write(json.dumps({"voice": name, "text": text}, ensure_ascii=True).encode("ascii"))
            proc.stdin.close()
            while proc.poll() is None and not stop.wait(0.05):
                pass
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
        if not stop.is_set() and proc.returncode:
            raise RuntimeError("Windows could not play the selected voice")


def speak_lines(lines, voice, stop, on_line=None):
    """Speak multiple lines inside a single PowerShell/SAPI session with zero inter-line startup lag."""
    items = [str(x) for x in lines if str(x).strip()]
    if not items:
        return
    if voice not in voices():
        raise ValueError("Windows voice is not installed")
    name = voice.split(":", 2)[2]
    import threading

    with subprocess.Popen(
        (*PS, SPEAK_LINES),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        assert proc.stdin is not None and proc.stdout is not None

        def _watch_stdout():
            try:
                for raw in proc.stdout:
                    if stop.is_set():
                        break
                    s = raw.decode("utf-8", errors="ignore").strip()
                    if s.isdigit() and on_line is not None:
                        idx = int(s)
                        if 0 <= idx < len(items):
                            on_line(items[idx])
            except Exception:
                pass

        watcher = threading.Thread(target=_watch_stdout, daemon=True)
        watcher.start()
        try:
            proc.stdin.write(json.dumps({"voice": name, "lines": items}, ensure_ascii=True).encode("ascii"))
            proc.stdin.close()
            while proc.poll() is None and not stop.wait(0.03):
                pass
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()
            watcher.join(timeout=0.5)
        if not stop.is_set() and proc.returncode:
            raise RuntimeError("Windows could not play the selected voice")
