"""Recognize Orca prompt frames using the hook plugin's shared grammar."""

import json
import re
from pathlib import Path

_FRAMES = json.loads(Path(__file__).with_name("orca-frames.json").read_text(encoding="utf-8"))
_MATCH = {
    key: re.compile(_FRAMES[key]).fullmatch
    for key in (
        "rulesName", "needsYouFooter", "mailHeader", "mailFooter", "ownerItemSubject",
        "ownerItemAnswer", "automationHeader", "automationLine", "automationEarlier",
    )
}
_FENCED = [re.compile(pattern).fullmatch for pattern in _FRAMES["fenced"]]
_SINGLE = [re.compile(pattern).fullmatch for pattern in _FRAMES["singleLine"]]
_OPENING = re.compile(r"<{3,}").fullmatch
_MARKERS = re.compile(_FRAMES["markers"], re.MULTILINE)


def _at(lines, index):
    return lines[index] if index < len(lines) else ""


def _fence_end(lines, start):
    opening = _at(lines, start)
    if not _OPENING(opening):
        return -1
    closing = ">" * len(opening)
    for i in range(start + 1, len(lines)):
        if lines[i] == closing:
            return i + 1
        if closing in lines[i] or lines[i] == opening:
            break
    return -1


def _file_soul_snapshots():
    for path in (Path.home() / ".orca" / "bots").glob("*/SOUL.md"):
        try:
            soul = path.read_text(encoding="utf-8").strip()
            if soul:
                yield soul
        except (OSError, UnicodeError):
            continue


def _soul_end(lines, start, snapshots):
    if _at(lines, start + 1) != "":
        return -1
    for snapshot in snapshots():
        body = re.split(r"\r?\n", snapshot)
        end = start + 2 + len(body)
        if _at(lines, end) == "" and lines[start + 2:end] == body:
            return end
    return -1


def _rule_end(lines, start):
    if (_at(lines, start + 1) != "" or not _MATCH["rulesName"](_at(lines, start + 2))
            or _at(lines, start + 3) != "" or _at(lines, start + 4) != "## Tools"):
        return -1
    seen_rules = False
    for i in range(start + 5, len(lines)):
        line = lines[i]
        if line == _FRAMES["rulesFooter"] and seen_rules:
            return i + 1
        if line == "## Rules":
            seen_rules = True
        elif line.startswith(("[", "──── From:", "## ")):
            break
    return -1


def _item_mail(lines, start, separator, answers):
    payload = lines[separator - 1]
    if not payload.startswith("[Payload: ") or not payload.endswith("]"):
        return False
    try:
        items = json.loads(payload[10:-1])["botItems"]
    except (ValueError, TypeError, KeyError):
        return False
    if not isinstance(items, list) or not items:
        return False
    subject = lines[start + 1]
    if not subject.startswith("Subject: Your owner "):
        return True
    if not _MATCH["ownerItemSubject"](subject) or not re.fullmatch(r"Your owner changed .+:", lines[start + 2]):
        return False
    comments = {str(item.get("eventId")) for item in items if isinstance(item, dict) and item.get("kind") == "commented"}
    i = start + 3
    while i < separator - 1:
        if not _OPENING(lines[i]):
            i += 1
            continue
        end = _fence_end(lines, i)
        if end < 0 or end >= separator:
            return False
        event = _MATCH["ownerItemAnswer"](lines[i - 1])
        if not event or event[1] not in comments:
            return False
        answers.extend([*lines[i + 1:end - 1], ""])
        i = end
    return True


def _mail_block(lines, start):
    if not _at(lines, start + 1).startswith("Subject: "):
        return None
    separator = start + 2
    while separator < len(lines) and lines[separator] != _FRAMES["mailSeparator"]:
        if _MATCH["mailHeader"](lines[separator]):
            return None
        if _OPENING(lines[separator]):
            end = _fence_end(lines, separator)
            if end < 0:
                return None
            separator = end
        else:
            separator += 1
    if separator == len(lines):
        return None
    answers = []
    end = separator + 1
    item = lines[start] == _FRAMES["itemHeader"]
    if item and not _item_mail(lines, start, separator, answers):
        return None
    footer = end + 1 if _at(lines, end) == "" else end
    if _MATCH["mailFooter"](_at(lines, footer)):
        end = footer + 1
    elif not item:
        return None
    return end, answers


def _automation_end(lines, start):
    i = start + 1
    if _MATCH["automationEarlier"](_at(lines, i)):
        i += 1
    while i < len(lines) and _MATCH["automationLine"](lines[i]):
        if lines[i].endswith("]") and not _MATCH["automationLine"](_at(lines, i + 1)):
            return i + 1
        i += 1
    return -1


def _block_at(lines, i, snapshots):
    line = lines[i]
    if _MATCH["mailHeader"](line):
        return _mail_block(lines, i)
    end = -1
    if any(matches(line) for matches in _SINGLE):
        end = i + 1
    elif line == _FRAMES["rulesHeader"]:
        end = _rule_end(lines, i)
    elif line == _FRAMES["soulRefresh"]:
        end = _soul_end(lines, i, snapshots)
    elif line == _FRAMES["memoryRefresh"] and _at(lines, i + 1) == "" and _at(lines, i + 2) == _FRAMES["memoryHeader"]:
        end = _fence_end(lines, i + 3)
    elif line == _FRAMES["memoryDiff"]:
        next_line = i + 1
        if _at(lines, next_line) == "Added:":
            next_line = _fence_end(lines, next_line + 1)
        if next_line >= 0 and _at(lines, next_line) == "Removed:":
            next_line = _fence_end(lines, next_line + 1)
        if next_line > i + 1:
            end = next_line
    elif line == _FRAMES["needsYouHeader"]:
        fence = _fence_end(lines, i + 1)
        if fence >= 0 and _MATCH["needsYouFooter"](_at(lines, fence)):
            end = fence + 1
    elif any(matches(line) for matches in _FENCED):
        end = _fence_end(lines, i + 1)
    elif _MATCH["automationHeader"](line):
        end = _automation_end(lines, i)
    return (end, []) if end >= 0 else None


def strip_orca_input(text, *, snapshots=_file_soul_snapshots):
    """Remove complete host frames and recover owner replies from item mail."""
    if not _MARKERS.search(text):
        return text
    chunks = re.findall(r"[^\n]*\n|[^\n]+$", text)
    lines = [re.sub(r"\r?\n$", "", chunk) for chunk in chunks]
    output = []
    changed = False
    code = ""
    i = 0
    while i < len(lines):
        delimiter = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", lines[i])
        if delimiter:
            marker, tail = delimiter.groups()
            if not code:
                code = marker
            elif marker[0] == code[0] and len(marker) >= len(code) and not tail.strip():
                code = ""
        elif not code and (block := _block_at(lines, i, snapshots)):
            i, answers = block
            changed = True
            if answers:
                output.append("\n".join(answers))
            continue
        output.append(chunks[i])
        i += 1
    return re.sub(r"^(?:\r?\n)+|(?:\r?\n)+$", "", "".join(output)) if changed else text
