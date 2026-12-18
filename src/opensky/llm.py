"""One client for every provider: the OpenAI-compatible chat completions API, or a vendor CLI."""

from __future__ import annotations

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
