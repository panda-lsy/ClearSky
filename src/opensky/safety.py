"""Which actions need the user's review before they run.

Skydive pauses for review before actions like sending a message or deleting
files. We do the same: the model flags actions as `sensitive`, and a small set
of rules catch the obvious cases even when it forgets.
"""

from __future__ import annotations

import re

from opensky.actions import normalize_keys

ACTION_TOOLS = {"press", "click", "double_click", "right_click", "drag", "type_text", "press_keys", "scroll", "open", "run_command"}

_RISKY_COMBOS = [
    {"shift", "delete"},
    {"alt", "f4"},
    {"command", "q"},
    {"command", "backspace"},
    {"command", "delete"},
    {"ctrl", "shift", "delete"},
]

_RISKY_OPEN_SUFFIXES = (".exe", ".msi", ".bat", ".cmd", ".ps1", ".sh", ".command", ".app", ".scr", ".vbs")

DEFAULT_RISKY_WORDS = ("rm -rf", "del /", "format ", "drop table", "shutdown", "mkfs")
_RISKY_WORDS = DEFAULT_RISKY_WORDS

# A control with one of these words in its name sends, pays, deletes or is otherwise hard to undo.
_RISKY_CONTROL = re.compile(
    r"\b(?:send|delete|remove|erase|discard|pay|buy|purchase|order|checkout|submit|post|publish|"
    r"transfer|uninstall|reset|sign out|log out)\b|"
    r"(?:发送|删除|移除|清空|清除|丢弃|支付|付款|购买|下单|结算|提交|发布|发表|转账|汇款|卸载|重置|恢复出厂|退出登录|注销)",
    re.I,
)


PERMISSION_MODES = ("approve", "auto", "full", "unrestricted")
_RISKY_SPLIT = re.compile(r"[,，、;；\n]+")


def normalize_permission_mode(value: str | None, *, confirm_all: bool = False) -> str:
    raw = str(value or "").strip().lower()
    if raw in PERMISSION_MODES:
        return raw
    return "approve" if confirm_all else "auto"


def parse_risky_words(raw: str | None) -> tuple[str, ...]:
    out: list[str] = []
    seen: set[str] = set()
    for part in _RISKY_SPLIT.split(str(raw or "")):
        word = part.strip()
        key = word.lower()
        if word and key not in seen:
            seen.add(key)
            out.append(word)
    return tuple(out)


def active_builtin_risky_words(disabled_default_risky_words: tuple[str, ...] = ()) -> tuple[str, ...]:
    disabled = {w.strip().lower() for w in disabled_default_risky_words if w.strip()}
    if not disabled:
        return DEFAULT_RISKY_WORDS
    return tuple(w for w in DEFAULT_RISKY_WORDS if w.strip().lower() not in disabled)


def matches_risky_words(
    args: dict,
    control: str | None = None,
    custom_words: tuple[str, ...] = (),
    *,
    include_builtin: bool = True,
    disabled_default_risky_words: tuple[str, ...] = (),
) -> bool:
    words = [w.lower() for w in custom_words if w.strip()]
    if include_builtin:
        words.extend(active_builtin_risky_words(disabled_default_risky_words))
    if not words:
        return False
    haystacks = [
        str(args.get("text", "")),
        str(args.get("target", "")),
        str(args.get("command", "")),
        str(args.get("reason", "")),
        str(control or ""),
    ]
    joined = "\n".join(haystacks).lower()
    return any(w in joined for w in words)


def risky_control(control: str, custom_words: tuple[str, ...] = ()) -> bool:
    if _RISKY_CONTROL.search(control):
        return True
    low = control.lower()
    return any(w.lower() in low for w in custom_words if w.strip())


def is_action(name: str) -> bool:
    return name in ACTION_TOOLS or requires_desktop_review(name)


def requires_desktop_review(name: str) -> bool:
    return name in {"run_command", "browser_tabs"} or name.startswith("mcp__")


def needs_review(
    name: str,
    args: dict,
    confirm_all: bool = False,
    control: str | None = None,
    *,
    permission_mode: str | None = None,
    custom_risky_words: tuple[str, ...] = (),
    disabled_default_risky_words: tuple[str, ...] = (),
) -> bool:
    """`control` names the listed control the action is on, such as 'button "Send"'."""
    if not is_action(name):
        return False
    # A general shell or external tool is outside our local UI permission model.
    # Names, server hints and model-supplied flags cannot establish a read-only contract.
    if requires_desktop_review(name):
        return True
    mode = normalize_permission_mode(permission_mode, confirm_all=confirm_all)
    if mode == "unrestricted":
        return False
    if mode == "approve":
        return True
    if mode == "full":
        return matches_risky_words(
            args,
            control,
            custom_risky_words,
            include_builtin=True,
            disabled_default_risky_words=disabled_default_risky_words,
        )
    # mode == "auto"
    if args.get("sensitive"):
        return True
    if custom_risky_words and matches_risky_words(args, control, custom_risky_words, include_builtin=False):
        return True
    if name == "press" and control and risky_control(control, custom_risky_words):
        return True
    if name == "press_keys":
        keys = set(normalize_keys(list(args.get("keys", []))))
        return any(combo <= keys for combo in _RISKY_COMBOS)
    if name == "open":
        return str(args.get("target", "")).lower().endswith(_RISKY_OPEN_SUFFIXES)
    if name == "type_text":
        text = str(args.get("text", "")).lower()
        return any(w in text for w in active_builtin_risky_words(disabled_default_risky_words))
    return False


def describe(name: str, args: dict, control: str | None = None) -> str:
    shown = {k: v for k, v in args.items() if k not in ("sensitive", "reason")}
    reason = args.get("reason")
    text = f"{name}({', '.join(f'{k}={v!r}' for k, v in shown.items())})"
    if control:
        text += f" on {control}"
    return f"{text} — {reason}" if reason else text
