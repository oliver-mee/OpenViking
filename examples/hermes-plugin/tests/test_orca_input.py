"""Run the same redacted archives through Hermes's parser and provider boundary."""
import json
from pathlib import Path

import pytest


_FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "orca-input.json").read_text())


@pytest.mark.parametrize("fixture", _FIXTURES, ids=[fixture["name"] for fixture in _FIXTURES])
def test_orca_input(external_provider, fixture, monkeypatch, tmp_path):
    _, provider, module, _ = external_provider("orca-test")
    prompt, expected = fixture["input"], fixture["expected"]
    role = fixture["role"]
    if soul := fixture.get("soul"):
        soul_path = tmp_path / ".orca/bots/demo/SOUL.md"
        soul_path.parent.mkdir(parents=True)
        soul_path.write_text(soul, encoding="utf-8")

    messages = provider._messages_to_openviking_batch([{"role": role, "content": prompt}])
    if role == "tool":
        assert messages[0]["parts"][0]["tool_output"] == expected
    elif expected:
        assert messages == [{"role": role, "parts": [{"type": "text", "text": expected}]}]
    else:
        assert messages == []

    if role == "user":
        searched = []
        monkeypatch.setattr(provider, "_ensure_client", lambda: True)
        monkeypatch.setattr(provider, "_session_start_memory_context", lambda *args: "")
        monkeypatch.setattr(provider, "_search_prefetch_context", lambda query, **kwargs: searched.append(query) or "")
        provider.prefetch(prompt, session_id="test")
        assert searched == ([expected.strip()] if len(expected.strip()) >= module._RECALL_QUERY_MIN_CHARS else [])
