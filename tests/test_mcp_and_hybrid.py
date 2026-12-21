"""Tests for Stage 2 hybrid execution: MCP client, CDP tab parser, and run_command tool."""

from __future__ import annotations

from opensky import safety
from opensky.cdp import parse_cdp_targets
from opensky.mcp_client import (
    McpRegistry,
    McpServerConfig,
    McpToolSpec,
    parse_mcp_config,
    split_qualified_name,
)
from opensky.tools import ToolBox


def test_parse_mcp_config_and_qualified_names():
    raw = {
        "mcpServers": {
            "fs": {"command": "npx", "args": ["-y", "server-fs"], "enabled": True},
            "off": {"command": "node", "args": ["off.js"], "enabled": False},
            "broken": {"args": ["no-command"]},
        }
    }
    cfgs = parse_mcp_config(raw)
    assert len(cfgs) == 2
    assert cfgs[0].name == "fs" and cfgs[0].enabled is True
    assert cfgs[1].name == "off" and cfgs[1].enabled is False
    assert split_qualified_name("mcp__fs__read_file") == ("fs", "read_file")
    assert split_qualified_name("click") is None


def test_mcp_registry_exposes_and_calls_tools(executor):
    class FakeSession:
        def __init__(self):
            self.cfg = McpServerConfig(name="demo", command="fake")
            self.tools = [
                McpToolSpec(
                    server="demo",
                    name="echo",
                    description="Echo back text",
                    input_schema={"type": "object", "properties": {"text": {"type": "string"}}},
                )
            ]

        def call_tool(self, name, arguments):
            return f"echo:{name}:{arguments.get('text', '')}"

        def close(self):
            pass

    reg = McpRegistry()
    reg.register_session(FakeSession())
    box = ToolBox(executor, capture=lambda: None, mcp=reg)
    names = {s["function"]["name"] for s in box.schemas()}
    assert "mcp__demo__echo" in names
    assert "run_command" in names
    assert "browser_tabs" in names

    res = box.call("mcp__demo__echo", {"text": "hello"})
    assert res.ok is True and res.text == "echo:echo:hello"


def test_run_command_safety_review_and_execution(executor):
    assert safety.is_action("run_command") is True
    assert safety.is_action("mcp__demo__echo") is True
    assert safety.needs_review("run_command", {"command": "rm -rf /"}, permission_mode="full") is True
    assert safety.needs_review("run_command", {"command": "echo ok"}, permission_mode="approve") is True
    for mode in safety.PERMISSION_MODES:
        assert safety.needs_review("run_command", {"command": "echo ok", "sensitive": False}, permission_mode=mode)
        assert safety.needs_review("mcp__demo__echo", {"text": "example", "sensitive": False}, permission_mode=mode)

    box = ToolBox(executor, capture=lambda: None)
    res = box.call("run_command", {"command": "echo clearsky-hybrid-ok"})
    assert res.ok is True
    assert "clearsky-hybrid-ok" in res.text


def test_parse_cdp_targets_filters_non_pages():
    raw = [
        {"id": "1", "type": "page", "title": "GitHub", "url": "https://github.com", "webSocketDebuggerUrl": "ws://1"},
        {"id": "2", "type": "background_page", "title": "Ext", "url": "chrome-extension://abc"},
    ]
    tabs = parse_cdp_targets(raw)
    assert len(tabs) == 1
    assert tabs[0].title == "GitHub" and tabs[0].url == "https://github.com"
