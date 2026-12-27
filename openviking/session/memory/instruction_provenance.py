# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Project native harness instruction envelopes out of user-memory extraction."""

import re
from dataclasses import replace

from openviking.message import Message, TextPart

_CODEX_AGENTS = re.compile(
    r"(?m)^# AGENTS\.md instructions(?: for [^\r\n]+)?\r?\n\r?\n"
    r"<INSTRUCTIONS>\r?\n[\s\S]*?^</INSTRUCTIONS>(?=\r?$)"
)
_ORCA_RULES = (
    "[Orca rules update: your name and the Orca instructions below replace all earlier "
    "Orca instructions (its Tools and Rules sections, or everything before SOUL.md); "
    "SOUL.md, MEMORY.md and the request are unchanged.]"
)
_ORCA_RULES_LEGACY = (
    "[Orca rules update: your name and the Tools and Rules below replace the earlier ones "
    "in your instructions; nothing else changes.]"
)
_ORCA_NAME = re.compile(r"Your name is (.+)\. If SOUL\.md names you differently, use \1\.")
_ORCA_RULES_END = (
    '- "[Orca rules update]" replaces your name and everything before SOUL.md here; '
    "never SOUL.md, MEMORY.md or the current request."
)
_ORCA_GUIDES_END = (
    "- `google-setup` · `composio` · `bot-import` · `orca skills get orchestration` — "
    "Google setup (if `--offer google` says no app/asked), Composio, bot import, multi-worker."
)
_ORCA_RULES_LEGACY_END = (
    '- Orca may later send "[Orca rules update]" with your name and new Tools and Rules: '
    "that copy replaces your name and the Tools and Rules here. It never changes SOUL.md, "
    "MEMORY.md or what your owner asks now."
)
_ORCA_SOUL = "[Your SOUL.md was updated; this replaces your earlier standing instructions. "
_ORCA_SOUL_PERSON = _ORCA_SOUL + "They rank below the user's current request.]"
_ORCA_SOUL_OTHER = _ORCA_SOUL + "They rank below your owner's requests.]"
_ORCA_NEXT_CONTEXT = (
    "[Your MEMORY.md changed outside this chat",
    "[Your memory/ topic files changed outside this chat",
    "[Orca: ",
    "──── From: ",
)
_CODE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _rules_end(lines: list[str], start: int) -> int:
    if lines[start + 1 : start + 2] != [""] or start + 2 >= len(lines):
        return start
    if not _ORCA_NAME.fullmatch(lines[start + 2]):
        return start

    legacy = lines[start] == _ORCA_RULES_LEGACY
    sections = ("## Tools", "## Rules") if legacy else ("## Who you act as", "## Core rules")
    footer = _ORCA_RULES_LEGACY_END if legacy else _ORCA_RULES_END
    section_count = 0
    for index in range(start + 3, len(lines)):
        line = lines[index]
        if section_count < len(sections) and line == sections[section_count]:
            section_count += 1
        elif line == footer and section_count == len(sections):
            if legacy:
                return index + 1
            if lines[index + 1 : index + 3] != ["", "## On-demand guides"]:
                return index + 1
            for guide_index in range(index + 3, len(lines)):
                if lines[guide_index] == _ORCA_GUIDES_END:
                    return guide_index + 1
                if lines[guide_index].startswith(_ORCA_NEXT_CONTEXT + ("## ",)):
                    break
            return index + 1
        elif line.startswith(_ORCA_NEXT_CONTEXT + (_ORCA_SOUL,)):
            break
    return start


def _without_instruction_text(text: str, *, codex: bool, separate_owner_part: bool) -> str:
    chunks = re.findall(r"[^\n]*\n|[^\n]+$", text)
    lines = [chunk.rstrip("\r\n") for chunk in chunks]
    output = []
    fence = ""
    index = 0
    while index < len(lines):
        line = lines[index]
        delimiter = _CODE_FENCE.match(line)
        if delimiter:
            marker, tail = delimiter.groups()
            if not fence:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence) and not tail.strip():
                fence = ""
        elif not fence:
            end = index
            if codex and line.startswith("# AGENTS.md instructions"):
                match = _CODEX_AGENTS.match("".join(chunks[index:]))
                if match:
                    end += match[0].count("\n") + 1
            elif line in (_ORCA_RULES, _ORCA_RULES_LEGACY):
                end = _rules_end(lines, index)
            elif line in (_ORCA_SOUL_PERSON, _ORCA_SOUL_OTHER) and lines[index + 1 : index + 2] == [
                ""
            ]:
                # Orca sends context ahead of the owner's text. Older ACP captures
                # can flatten them, so require a boundary for person-triggered SOUL.
                if line == _ORCA_SOUL_OTHER or separate_owner_part:
                    end = next(
                        (
                            offset
                            for offset in range(index + 2, len(lines))
                            if lines[offset - 1] == ""
                            and lines[offset].startswith(_ORCA_NEXT_CONTEXT)
                        ),
                        len(lines),
                    )
            if end > index:
                index = end
                continue
        output.append(chunks[index])
        index += 1

    return "".join(output)


def user_memory_messages(
    messages: list[Message], *, harness: str | None, session_id: str | None
) -> list[Message]:
    """Keep source indices and original archive parts while preparing user memory."""
    if not harness and session_id:
        prefix = session_id.split("-", 1)[0]
        harness = {"cx": "codex", "oc": "opencode"}.get(prefix)
    if harness not in ("codex", "opencode"):
        return messages

    projected = []
    for message in messages:
        if message.role != "user":
            projected.append(message)
            continue
        parts = []
        changed = False
        for index, part in enumerate(message.parts):
            if isinstance(part, TextPart):
                clean = _without_instruction_text(
                    part.text,
                    codex=harness == "codex",
                    separate_owner_part=harness == "codex" and index + 1 < len(message.parts),
                )
                if clean != part.text:
                    changed = True
                    if clean.strip():
                        parts.append(replace(part, text=clean))
                    continue
            parts.append(part)
        projected.append(replace(message, parts=parts) if changed else message)
    return projected
