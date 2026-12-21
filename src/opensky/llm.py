"""One client for every provider: the OpenAI-compatible chat completions API, or a vendor CLI."""

from __future__ import annotations

import re

from opensky.config import Config


def make_client(cfg: Config):
    from opensky.bridges import BACKENDS, CliClient

    if cfg.provider in BACKENDS:
        backend = BACKENDS[cfg.provider]
        return backend.client(backend) if backend.client else CliClient(backend)
    from openai import OpenAI

    base_url, _, key = cfg.resolve()
    return OpenAI(base_url=base_url, api_key=key, timeout=120)


def list_models(base_url: str, api_key: str) -> list[str]:
    """Model ids the endpoint offers to this key, for the settings picker."""
    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=15)
    return sorted(m.id for m in client.models.list())


def make_stt_client(cfg: Config):
    from openai import OpenAI

    base_url, key = cfg.resolve_stt()
    return OpenAI(base_url=base_url, api_key=key, timeout=60)


def test_model(cfg: Config) -> dict:
    """Send a minimal probe to the configured LLM and measure TTFT and total latency in ms."""
    import time

    _, model, _ = cfg.resolve()
    client = make_client(cfg)
    started = time.perf_counter()
    ttft_ms: int | None = None
    chunks: list[str] = []

    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": "Reply with OK."}],
        max_tokens=16,
        stream=True,
    )
    if hasattr(response, "choices"):
        ttft_ms = round((time.perf_counter() - started) * 1000)
        msg = response.choices[0].message
        if getattr(msg, "content", None):
            chunks.append(str(msg.content))
    else:
        try:
            for chunk in response:
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    if ttft_ms is None:
                        ttft_ms = round((time.perf_counter() - started) * 1000)
                    chunks.append(str(text))
        finally:
            getattr(response, "close", lambda: None)()

    total_ms = round((time.perf_counter() - started) * 1000)
    if ttft_ms is None:
        ttft_ms = total_ms
    reply_text = "".join(chunks).strip().replace("\r", " ").replace("\n", " ")
    if len(reply_text) > 120:
        reply_text = reply_text[:120] + "…"
    return {
        "ok": True,
        "model": model,
        "ttft_ms": ttft_ms,
        "total_ms": total_ms,
        "reply": reply_text or "OK",
    }


_FAST_CHAT_RE = re.compile(
    r"^(?:嗯+|哦+|啊+|哈+|嘿+|唉+|哎+|呃+|额+|呵+|行吧|好吧|好的好的|没事|算了|随便|对对对|是吗|真的吗|"
    r"uh+|um+|hmm+|huh|oh+|ah+|haha+|yeah|yep|nope|ok(?:ay)?\s*ok(?:ay)?|never\s*mind)[\s,，.。!！?？~～]*$",
    re.I,
)
_FAST_COMMAND_RE = re.compile(
    r"^(?:请?帮我|帮我|给我|替我|请打开|打开|关闭|启动|退出|搜索|查一下|查询|查找|截屏|截图|写一个|写一份|生成|翻译|总结|整理|发送|点击|输入|切换|调大|调小|静音|"
    r"please\s+)?(?:help\s+me|open|close|launch|search|find|look\s+up|take\s+a\s+screenshot|screenshot|write|summarize|translate|click|type|scroll|send)\b",
    re.I,
)
_FAST_COMMAND_ZH_RE = re.compile(
    r"^(?:请?帮我|给我|替我|请?打开|请?关闭|启动|搜索|查一下|查询|查找|截个?屏|截个?图|写一个|写一份|生成|翻译|总结|整理|发给|点击|输入|切换到|调大|调小|静音)",
)


def fast_classify_addressed(text: str) -> bool | None:
    """Zero-latency local heuristic before calling an LLM intent gate.

    Returns True for unambiguous commands, False for pure filler/backchannels,
    or None when the utterance needs LLM classification.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if _FAST_CHAT_RE.match(cleaned):
        return False
    if _FAST_COMMAND_ZH_RE.match(cleaned) or _FAST_COMMAND_RE.match(cleaned):
        return True
    return None


def classify_addressed_to_assistant(
    cfg: Config,
    text: str,
    *,
    assistant_names: list[str] | None = None,
    recent_turns: list[tuple[str, str]] | None = None,
    running: bool = False,
) -> bool:
    """Return True if *text* is directed at the assistant, False if casual side-chat with others.

    Applies a zero-latency local heuristic first, then falls back to an optional
    lightweight model (`cfg.intent_filter_model`) or the main model. Fails open
    (returns True) on ambiguous responses so voice input is never silently dropped.
    """
    fast = fast_classify_addressed(text)
    if fast is not None:
        return fast

    _, main_model, _ = cfg.resolve()
    model = (getattr(cfg, "intent_filter_model", "") or "").strip() or main_model
    client = make_client(cfg)
    names = ", ".join(assistant_names) if assistant_names else "ClearSky, OpenSky, 小天"
    system = (
        f"You are a fast intent gate for a desktop AI voice assistant named {names}. "
        "Determine whether the user's latest spoken utterance is directed AT the assistant "
        "(a command, question, request, correction, or follow-up to the assistant's recent reply) "
        "or is casual side-chat / talking to another person / self-muttering not meant for the assistant.\n"
        "Reply with ONLY one word: COMMAND or CHAT."
    )
    parts: list[str] = []
    if running:
        parts.append("[State: the assistant is currently executing a task]")
    if recent_turns:
        lines = ["[Recent conversation with assistant]"]
        for role, content in recent_turns[-4:]:
            snippet = content.strip().replace("\n", " ")[:180]
            if snippet:
                lines.append(f"{role}: {snippet}")
        if len(lines) > 1:
            parts.append("\n".join(lines))
    parts.append(f"[Latest spoken utterance]\n{text.strip()}")
    user_msg = "\n\n".join(parts)

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ],
        max_tokens=16,
    )
    raw = ""
    if hasattr(response, "choices") and response.choices:
        raw = str(getattr(response.choices[0].message, "content", "") or "").strip()
    verdict = raw.upper()
    if "CHAT" in verdict and "COMMAND" not in verdict:
        return False
    return True
