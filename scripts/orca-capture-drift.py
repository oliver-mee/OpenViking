#!/usr/bin/env python3
"""Count user-role Orca markers in the last two weeks of a local AGFS session store."""

import argparse
import datetime as dt
import json
from collections import Counter
from pathlib import Path
import re


def counts(sessions, peers, markers, cutoff, now):
    current, previous = Counter(), Counter()
    seen = set()
    boundary = now - dt.timedelta(days=7)
    for path in sessions.rglob("messages.jsonl"):
        try:
            # Older files cannot contain messages written during the comparison.
            if path.stat().st_mtime < cutoff.timestamp():
                continue
            stored = path.read_bytes()
        except FileNotFoundError:
            continue  # An active tail can be moved into an archive during the scan.
        lines = stored.splitlines()
        for index, raw in enumerate(lines):
            if not raw.strip():
                continue
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                # A live tail may be growing while we read it.
                if index == len(lines) - 1 and not stored.endswith(b"\n") and path.parent.parent == sessions:
                    continue
                raise
            peer = message.get("peer_id")
            if message.get("role") != "user" or peer not in peers:
                continue
            message_id = message["id"]
            if message_id in seen:
                continue
            when = dt.datetime.fromisoformat(message["created_at"])
            if not cutoff <= when < now:
                continue
            parts = message.get("parts", [])
            texts = (part.get("text", "") for part in parts if part.get("type") == "text")
            if any(markers.search(text) for text in texts):
                seen.add(message_id)
                (current if when >= boundary else previous)[peer] += 1
    return current, previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", required=True, type=Path)
    parser.add_argument("--bot-homes", type=Path, default=Path.home() / ".orca" / "bots")
    parser.add_argument("--frames", required=True, type=Path)
    parser.add_argument("--since", required=True, type=dt.datetime.fromisoformat)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--precheck", action="store_true", help="Exit 0 only when Orca should report an increase.")
    args = parser.parse_args()
    if args.since.utcoffset() is None or not args.sessions.is_dir():
        parser.error("--since needs a timezone and --sessions must be the local AGFS sessions directory.")

    peers = set()
    for path in args.bot_homes.glob("*/.openviking/config.json"):
        peer = json.loads(path.read_text(encoding="utf-8")).get("peer", {}).get("id")
        if peer:
            peers.add(peer)
    if not peers:
        parser.error("No Orca bot peers found. Check --bot-homes.")
    markers = re.compile(json.loads(args.frames.read_text(encoding="utf-8"))["markers"], re.MULTILINE)
    now = dt.datetime.now(dt.timezone.utc)
    current, previous = counts(args.sessions, peers, markers, max(args.since, now - dt.timedelta(days=14)), now)
    report = {
        "checked_at": now.isoformat(),
        "previous_week": sum(previous.values()),
        "last_week": sum(current.values()),
        "by_peer": {peer: {"previous_week": previous[peer], "last_week": current[peer]} for peer in sorted(peers)},
        "increased": any(current[peer] > previous[peer] for peer in peers),
    }
    receipt = json.dumps(report, indent=2) + "\n"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(".tmp")
    temporary.write_text(receipt, encoding="utf-8")
    temporary.replace(args.report)
    print(receipt, end="")
    return int(args.precheck and not report["increased"])


if __name__ == "__main__":
    raise SystemExit(main())
