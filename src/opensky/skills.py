"""Local skills registry and import helpers for ClearSky (~/.opensky/skills)."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

from opensky.config import config_dir

_FRONTMATTER_RE = re.compile(r"^\s*---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$", re.S)
_SLUG_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff_-]+", re.I)


def skills_dir() -> Path:
    return config_dir() / "skills"


def _linked(path: Path) -> bool:
    """Treat all Windows reparse points (including junctions) as links."""
    try:
        node = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(node.st_mode) or bool(
        getattr(node, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _plain_tree(path: Path) -> bool:
    if _linked(path):
        return False
    if path.is_dir():
        return all(_plain_tree(child) for child in path.iterdir())
    return path.is_file()


def _checked_root() -> Path:
    root = skills_dir()
    if _linked(root):
        raise ValueError("Linked skill directories are not supported")
    return root


def _state_file() -> Path:
    path = _checked_root() / "_state.json"
    if _linked(path):
        raise ValueError("Linked skill registry files are not supported")
    return path


def _load_disabled() -> set[str]:
    path = _state_file()
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        disabled = data.get("disabled", []) if isinstance(data, dict) else []
        return {str(x).strip() for x in disabled if str(x).strip()}
    except Exception:
        return set()


def _save_disabled(disabled: set[str]) -> None:
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"disabled": sorted(disabled)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("-", str(name or "").strip().lower()).strip("-_")
    return slug[:60] or "custom-skill"


_YAML_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*$")


def _parse_frontmatter(header: str) -> dict[str, str]:
    """Parse simple and YAML multiline block-scalar (| / > / indented) frontmatter fields."""
    fields: dict[str, str] = {}
    lines = header.splitlines()
    i = 0
    while i < len(lines):
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#") or raw[0].isspace() or ":" not in raw:
            i += 1
            continue
        key, val = raw.split(":", 1)
        key = key.strip().lower()
        val_stripped = val.strip()
        if not val_stripped or _YAML_BLOCK_SCALAR_RE.match(val_stripped):
            block_lines: list[str] = []
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if nxt.strip() == "":
                    block_lines.append("")
                    i += 1
                    continue
                if nxt[0].isspace():
                    block_lines.append(nxt.strip())
                    i += 1
                    continue
                break
            joined = " ".join(part for part in block_lines if part).strip()
            if joined:
                fields[key] = joined
            continue
        # Plain value that may still wrap across indented continuation lines
        parts = [val_stripped.strip("\"'")]
        i += 1
        while i < len(lines) and lines[i].strip() and lines[i][0].isspace():
            parts.append(lines[i].strip())
            i += 1
        fields[key] = " ".join(p for p in parts if p).strip()
    return fields


def parse_skill_markdown(content: str, fallback_name: str = "custom-skill") -> tuple[str, str, str]:
    """Return (name, description, body) parsed from a SKILL.md string."""
    text = str(content or "").strip()
    name = fallback_name
    description = ""
    body = text
    match = _FRONTMATTER_RE.match(text)
    if match:
        header, body = match.group(1), match.group(2).strip()
        fields = _parse_frontmatter(header)
        if fields.get("name"):
            name = fields["name"]
        if fields.get("description"):
            description = fields["description"]
    if not description:
        for line in body.splitlines():
            clean = line.strip().lstrip("#").strip()
            if clean:
                description = clean[:140]
                break
    return name, description, body


def _read_skill_entry(skill_id: str, md_path: Path, disabled: set[str]) -> dict[str, Any]:
    raw = md_path.read_text(encoding="utf-8", errors="replace")
    name, description, body = parse_skill_markdown(raw, fallback_name=skill_id)
    return {
        "id": skill_id,
        "name": name,
        "description": description,
        "enabled": skill_id not in disabled,
        "path": str(md_path),
        "content": raw,
        "body": body,
    }


def _registered(root: Path):
    if not root.exists():
        return
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith(("_", ".")) or _linked(entry):
            continue
        if entry.is_dir():
            md = entry / "SKILL.md"
            if not _linked(md) and md.is_file():
                yield entry.name, entry, md
        elif entry.is_file() and entry.suffix.lower() == ".md":
            yield entry.stem, entry, entry


def list_skills() -> list[dict[str, Any]]:
    root = _checked_root()
    disabled = _load_disabled()
    return [_read_skill_entry(sid, md, disabled) for sid, _, md in _registered(root)]


def import_skill(
    *,
    source_path: str = "",
    content: str = "",
    name: str = "",
) -> dict[str, Any]:
    """Import a skill from a local file/directory or raw SKILL.md markdown content."""
    root = _checked_root()
    root.mkdir(parents=True, exist_ok=True)
    src_text = str(source_path or "").strip().strip("\"'")
    raw_content = str(content or "").strip()

    if src_text:
        src = Path(src_text).expanduser()
        if _linked(src):
            raise ValueError("Linked import sources are not supported")
        if not src.exists():
            raise FileNotFoundError(f"Skill path not found: {src}")
        if src.is_dir():
            if not _plain_tree(src):
                raise ValueError("Only regular skill assets can be imported")
            skill_md = src / "SKILL.md"
            if not skill_md.is_file():
                raise ValueError(f"Directory does not contain SKILL.md: {src}")
            parsed_name, _, _ = parse_skill_markdown(
                skill_md.read_text(encoding="utf-8", errors="replace"),
                fallback_name=name or src.name,
            )
            slug = _slugify(name or parsed_name or src.name)
            dest = root / slug
            if _linked(dest) or (dest.exists() and not _plain_tree(dest)):
                raise ValueError("Unsafe skill destination")
            if src.resolve() != dest.resolve():
                if dest.exists():
                    if not delete_skill(slug):
                        raise ValueError("Cannot overwrite an unregistered skill directory")
                shutil.copytree(src, dest)
            return _read_skill_entry(slug, dest / "SKILL.md", _load_disabled())
        if src.is_file():
            raw_content = src.read_text(encoding="utf-8", errors="replace")
            if not name:
                name = src.parent.name if src.name.upper() == "SKILL.MD" else src.stem

    if not raw_content:
        raise ValueError("Provide a local SKILL.md path/folder or paste skill markdown content.")

    parsed_name, parsed_desc, body = parse_skill_markdown(raw_content, fallback_name=name or "custom-skill")
    final_name = name.strip() or parsed_name
    slug = _slugify(final_name)
    dest = root / slug
    if _linked(dest) or _linked(dest / "SKILL.md"):
        raise ValueError("Unsafe skill destination")
    dest.mkdir(parents=True, exist_ok=True)
    if not _FRONTMATTER_RE.match(raw_content):
        desc = parsed_desc or f"Custom skill: {final_name}"
        raw_content = f"---\nname: {final_name}\ndescription: {desc}\n---\n\n{body}\n"
    target = dest / "SKILL.md"
    target.write_text(raw_content, encoding="utf-8")
    return _read_skill_entry(slug, target, _load_disabled())


def toggle_skill(skill_id: str, enabled: bool) -> dict[str, Any]:
    sid = str(skill_id or "").strip()
    disabled = _load_disabled()
    if enabled:
        disabled.discard(sid)
    else:
        disabled.add(sid)
    _save_disabled(disabled)
    for item in list_skills():
        if item["id"] == sid:
            return item
    raise ValueError(f"Unknown skill {sid!r}")


def delete_skill(skill_id: str) -> bool:
    # Resolve opaque IDs from the local registry, not as paths from an IPC message.
    if not isinstance(skill_id, str) or not skill_id:
        return False
    root = _checked_root()
    matches = [target for sid, target, _ in _registered(root) if sid == skill_id]
    if len(matches) != 1:
        return False
    target = matches[0]
    if target.parent != root or target.resolve(strict=True).parent != root.resolve(strict=True) or not _plain_tree(target):
        return False
    disabled = _load_disabled()
    original = target.lstat()
    # Move the exact entry out of the registry first; never delete a replacement
    # at its old, user-visible name. Preserve the staged entry if validation fails.
    holding = Path(tempfile.mkdtemp(prefix=".remove-", dir=root))
    staged = holding / "entry"
    try:
        target.rename(staged)
        if not os.path.samestat(original, staged.lstat()) or not _plain_tree(staged):
            raise ValueError("Skill changed during removal; no content was deleted")
        if staged.is_dir():
            shutil.rmtree(staged)
        else:
            staged.unlink()
    finally:
        if not staged.exists() and not _linked(staged):
            holding.rmdir()
    disabled.discard(skill_id)
    _save_disabled(disabled)
    return True


def agent_import_prompt(locale: str = "zh-CN") -> str:
    """Return a copyable prompt so external AI agents can create/import skills directly into ClearSky."""
    directory = str(skills_dir())
    if str(locale or "").lower().startswith("en"):
        return (
            f"Please import or create a skill for ClearSky in this directory:\n"
            f"{directory}\\<skill-name>\\SKILL.md\n\n"
            f"Requirements:\n"
            f"1. Create a subfolder named after the skill (lowercase letters, digits, hyphens) inside `{directory}`.\n"
            f"2. Write a `SKILL.md` file with YAML frontmatter:\n"
            f"---\n"
            f"name: <skill-name>\n"
            f"description: <one-sentence summary of when and how ClearSky should use this skill>\n"
            f"---\n\n"
            f"# Instructions\n"
            f"<clear, actionable step-by-step instructions>\n\n"
            f"3. Keep any helper scripts or reference files in the same subfolder. Once written, ClearSky will detect it automatically in Settings → Skills."
        )
    return (
        f"请帮我将技能导入或创建到 ClearSky 的技能目录中：\n"
        f"{directory}\\<skill-name>\\SKILL.md\n\n"
        f"格式要求：\n"
        f"1. 在 `{directory}` 下新建以技能名命名的子文件夹（建议小写字母、数字或连字符）。\n"
        f"2. 在该文件夹中写入 `SKILL.md`，顶部包含 YAML frontmatter：\n"
        f"---\n"
        f"name: <技能名称>\n"
        f"description: <一句话说明 ClearSky 应在什么场景下使用该技能>\n"
        f"---\n\n"
        f"# 使用说明\n"
        f"<清晰、可执行的步骤或规范>\n\n"
        f"3. 如有配套脚本或参考文件，可一并放入同一子目录。写入完成后，ClearSky 的「设置 → 技能」会自动识别并加载。"
    )


def format_for_prompt(max_chars: int = 6000) -> str:
    """Render enabled skills into a prompt section for the agent."""
    enabled = [s for s in list_skills() if s.get("enabled")]
    if not enabled:
        return ""
    chunks = ["Enabled user skills (apply these workflows and rules when relevant):"]
    used = len(chunks[0])
    for skill in enabled:
        block = f"\n### Skill: {skill['name']}\nDescription: {skill['description']}\n{skill.get('body', '').strip()}"
        if used + len(block) > max_chars:
            break
        chunks.append(block)
        used += len(block)
    return "\n".join(chunks)
