"""Optional Chrome DevTools Protocol (CDP) helper for direct browser inspection.

Discovers open Chromium tabs exposed via `--remote-debugging-port=9222` using
Python stdlib HTTP only.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CdpTab:
    id: str
    title: str
    url: str
    tab_type: str = "page"
    ws_url: str = ""


def parse_cdp_targets(raw: list[dict[str, Any]]) -> list[CdpTab]:
    """Convert a `/json` response list from Chromium CDP into `CdpTab` objects."""
    tabs: list[CdpTab] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        if item.get("type") not in ("page", None, ""):
            continue
        tabs.append(
            CdpTab(
                id=str(item.get("id") or ""),
                title=str(item.get("title") or ""),
                url=str(item.get("url") or ""),
                tab_type=str(item.get("type") or "page"),
                ws_url=str(item.get("webSocketDebuggerUrl") or ""),
            )
        )
    return tabs


def list_cdp_tabs(port: int = 9222, *, host: str = "127.0.0.1", timeout: float = 2.0) -> list[CdpTab]:
    """Query a local Chromium instance's CDP endpoint for open page tabs."""
    url = f"http://{host}:{int(port)}/json"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not isinstance(data, list):
        return []
    return parse_cdp_targets(data)
