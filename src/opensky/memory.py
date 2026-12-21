"""Local persistent memory store for ClearSky (~/.opensky/memories.json)."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from opensky.config import config_dir

MAX_MEMORIES = 100

_MEMORY_CUES = re.compile(
    r"(?:"
    r"记住|记一下|帮我记|别忘了|以后都|以后请|下次都|从现在起|"
    r"我叫|我的名字是|我是做|我喜欢|我偏好|我习惯|我常用|我默认用|"
    r"\b(?:remember(?:\s+that)?|don'?t\s+forget|from\s+now\s+on|always\s+use|my\s+name\s+is|i\s+prefer|i\s+usually|i\s+always)\b"
    r")",
    re.I,
)

_LEADING_CUE = re.compile(
    r"^\s*(?:(?:请|帮我|麻烦)?(?:记住|记一下|别忘了)[：:，,\s]*|(?:please\s+)?remember(?:\s+that)?[:,\s]*)",
    re.I,
)


def memory_file() -> Path:
    return config_dir() / "memories.json"


def _load_raw() -> list[dict[str, Any]]:
    path = memory_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and item.get("id")]
    except Exception:
        return []
    return []


def _save_raw(items: list[dict[str, Any]]) -> None:
    path = memory_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items[:MAX_MEMORIES], ensure_ascii=False, indent=2), encoding="utf-8")


def list_memories() -> list[dict[str, Any]]:
    """Return all saved memories, newest updated first."""
    items = _load_raw()
    items.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
    return items


def add_memory(
    title: str,
    detail: str,
    *,
    summary: str = "",
    source: str = "auto",
) -> dict[str, Any]:
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()[:80]
    clean_detail = str(detail or "").strip()[:4000]
    if not clean_title and clean_detail:
        clean_title = clean_detail.splitlines()[0][:48]
    if not clean_title:
        raise ValueError("Memory title or detail is required")
    clean_summary = re.sub(r"\s+", " ", str(summary or "")).strip()[:140]
    if not clean_summary:
        clean_summary = clean_detail.splitlines()[0][:100] if clean_detail else clean_title

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    items = _load_raw()
    norm_title = clean_title.lower()
    norm_detail = clean_detail.lower()
    for existing in items:
        if (
            str(existing.get("title", "")).strip().lower() == norm_title
            or (norm_detail and str(existing.get("detail", "")).strip().lower() == norm_detail)
        ):
            existing["title"] = clean_title
            existing["summary"] = clean_summary
            existing["detail"] = clean_detail or existing.get("detail", "")
            existing["updated_at"] = now
            _save_raw(items)
            return existing

    entry = {
        "id": uuid.uuid4().hex[:10],
        "title": clean_title,
        "summary": clean_summary,
        "detail": clean_detail or clean_title,
        "created_at": now,
        "updated_at": now,
        "source": source,
    }
    items.insert(0, entry)
    _save_raw(items)
    return entry


def delete_memory(memory_id: str) -> bool:
    mid = str(memory_id or "").strip()
    if not mid:
        return False
    items = _load_raw()
    kept = [item for item in items if item.get("id") != mid]
    if len(kept) == len(items):
        return False
    _save_raw(kept)
    return True


def clear_memories() -> int:
    items = _load_raw()
    count = len(items)
    if count:
        _save_raw([])
    return count


def maybe_remember(user_text: str, answer: str = "") -> dict[str, Any] | None:
    """Automatically extract and persist a memory when the user states an enduring fact or preference."""
    text = re.sub(r"\s+", " ", str(user_text or "")).strip()
    if len(text) < 4 or not _MEMORY_CUES.search(text):
        return None
    stripped = _LEADING_CUE.sub("", text).strip(" 。.!?！？")
    if len(stripped) < 2:
        stripped = text
    title = stripped[:36] + ("…" if len(stripped) > 36 else "")
    detail_lines = [f"用户表达：{text}"]
    clean_answer = str(answer or "").strip()
    if clean_answer and clean_answer not in ("Done.", "Stopped."):
        detail_lines.append(f"助手确认：{clean_answer[:600]}")
    return add_memory(title=title, summary=stripped[:100], detail="\n".join(detail_lines), source="auto")


def format_for_prompt(limit: int = 12) -> str:
    """Render saved memories into a concise block for the agent system prompt."""
    items = list_memories()[:limit]
    if not items:
        return ""
    lines = ["Saved user memories (use these preferences and facts when relevant):"]
    for item in items:
        title = str(item.get("title") or "").strip()
        summary = str(item.get("summary") or item.get("detail") or "").strip()
        if title and summary and summary != title:
            lines.append(f"- {title}: {summary}")
        elif title:
            lines.append(f"- {title}")
    return "\n".join(lines)
