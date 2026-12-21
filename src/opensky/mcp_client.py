"""Lightweight stdio MCP (Model Context Protocol) client using Python stdlib only.

Reads server definitions from `~/.opensky/mcp.json`:

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:/Users/me/Desktop"],
      "env": {},
      "enabled": true
    }
  }
}
```
"""

from __future__ import annotations

import json
import logging
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from opensky import __version__
from opensky.config import config_dir

log = logging.getLogger("opensky.mcp")

MCP_PREFIX = "mcp__"


def mcp_config_file() -> Path:
    return config_dir() / "mcp.json"


@dataclass(frozen=True)
class McpServerConfig:
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    enabled: bool = True


@dataclass(frozen=True)
class McpToolSpec:
    server: str
    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})

    @property
    def qualified_name(self) -> str:
        return f"{MCP_PREFIX}{self.server}__{self.name}"

    def to_openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.qualified_name,
                "description": f"[MCP:{self.server}] {self.description}".strip(),
                "parameters": self.input_schema or {"type": "object", "properties": {}},
            },
        }


def parse_mcp_config(raw: dict[str, Any]) -> list[McpServerConfig]:
    """Parse an `mcp.json` dict into validated `McpServerConfig` objects."""
    servers_obj = raw.get("mcpServers") or raw.get("servers") or {}
    if not isinstance(servers_obj, dict):
        return []
    out: list[McpServerConfig] = []
    for name, entry in servers_obj.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        clean_name = name.strip().replace("__", "_")
        command = str(entry.get("command") or "").strip()
        if not clean_name or not command:
            continue
        raw_args = entry.get("args") or []
        args = [str(a) for a in raw_args] if isinstance(raw_args, list) else []
        raw_env = entry.get("env") or {}
        env = {str(k): str(v) for k, v in raw_env.items()} if isinstance(raw_env, dict) else {}
        enabled = bool(entry.get("enabled", True))
        out.append(McpServerConfig(name=clean_name, command=command, args=args, env=env, enabled=enabled))
    return out


def load_mcp_config(path: Path | None = None) -> list[McpServerConfig]:
    target = path or mcp_config_file()
    if not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return []
        return parse_mcp_config(raw)
    except Exception:
        log.warning("could not read MCP config %s", target, exc_info=True)
        return []


def split_qualified_name(qualified: str) -> tuple[str, str] | None:
    """Split `mcp__<server>__<tool>` into `(server, tool)`, or return None."""
    if not qualified.startswith(MCP_PREFIX):
        return None
    rest = qualified[len(MCP_PREFIX):]
    if "__" not in rest:
        return None
    server, tool = rest.split("__", 1)
    if not server or not tool:
        return None
    return server, tool


class StdioMcpSession:
    """Minimal newline-delimited JSON-RPC 2.0 client over a subprocess's stdio."""

    def __init__(self, cfg: McpServerConfig) -> None:
        self.cfg = cfg
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._next_id = 0
        self.tools: list[McpToolSpec] = []

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def connect(self, *, timeout: float = 10.0) -> list[McpToolSpec]:
        import os

        env = os.environ.copy()
        env.update(self.cfg.env)
        self._proc = subprocess.Popen(
            [self.cfg.command, *self.cfg.args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "ClearSky", "version": __version__},
            },
            timeout=timeout,
        )
        self._notify("notifications/initialized", {})
        res = self._request("tools/list", {}, timeout=timeout)
        raw_tools = res.get("tools") if isinstance(res, dict) else []
        self.tools = [
            McpToolSpec(
                server=self.cfg.name,
                name=str(t.get("name") or ""),
                description=str(t.get("description") or ""),
                input_schema=t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {},
            )
            for t in (raw_tools or [])
            if isinstance(t, dict) and t.get("name")
        ]
        return self.tools

    def call_tool(self, name: str, arguments: dict[str, Any], *, timeout: float = 30.0) -> str:
        res = self._request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if not isinstance(res, dict):
            return str(res)
        content = res.get("content")
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            return "\n".join(parts).strip()
        return json.dumps(res, ensure_ascii=False)

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        if not self.alive or self._proc is None or self._proc.stdin is None:
            return
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        with self._lock:
            self._proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

    def _request(self, method: str, params: dict[str, Any], *, timeout: float = 15.0) -> Any:
        if not self.alive or self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError(f"MCP server {self.cfg.name!r} is not running")
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            msg = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}
            self._proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
            result_box: dict[str, Any] = {}

            def _read() -> None:
                assert self._proc is not None and self._proc.stdout is not None
                for line in self._proc.stdout:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(data, dict) and data.get("id") == req_id:
                        result_box["data"] = data
                        return

            t = threading.Thread(target=_read, daemon=True)
            t.start()
            t.join(timeout=timeout)
            if "data" not in result_box:
                raise TimeoutError(f"MCP server {self.cfg.name!r} timed out waiting for {method}")
            data = result_box["data"]
            if "error" in data and data["error"] is not None:
                raise RuntimeError(f"MCP error from {self.cfg.name!r}: {data['error']}")
            return data.get("result")

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            self._proc.terminate()
            self._proc.wait(timeout=2.0)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass
        self._proc = None


class McpRegistry:
    """Manages active MCP server sessions and exposes their tools in OpenAI format."""

    def __init__(self) -> None:
        self._sessions: dict[str, StdioMcpSession] = {}

    def register_session(self, session: StdioMcpSession) -> None:
        self._sessions[session.cfg.name] = session

    def connect_all(self, configs: list[McpServerConfig] | None = None) -> dict[str, int]:
        items = configs if configs is not None else load_mcp_config()
        connected: dict[str, int] = {}
        for cfg in items:
            if not cfg.enabled:
                continue
            session = StdioMcpSession(cfg)
            try:
                tools = session.connect()
                self._sessions[cfg.name] = session
                connected[cfg.name] = len(tools)
            except Exception:
                log.warning("failed to connect MCP server %s", cfg.name, exc_info=True)
                session.close()
        return connected

    def schemas(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for session in self._sessions.values():
            for tool in session.tools:
                out.append(tool.to_openai_schema())
        return out

    def has_tool(self, qualified_name: str) -> bool:
        parts = split_qualified_name(qualified_name)
        if parts is None:
            return False
        server, tool = parts
        session = self._sessions.get(server)
        return session is not None and any(t.name == tool for t in session.tools)

    def call_tool(self, qualified_name: str, arguments: dict[str, Any]) -> str:
        parts = split_qualified_name(qualified_name)
        if parts is None:
            raise ValueError(f"Invalid MCP tool name: {qualified_name!r}")
        server, tool = parts
        session = self._sessions.get(server)
        if session is None:
            raise KeyError(f"MCP server {server!r} is not connected")
        return session.call_tool(tool, arguments)

    def close_all(self) -> None:
        for session in self._sessions.values():
            session.close()
        self._sessions.clear()
