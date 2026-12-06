import json
from unittest.mock import patch

from openviking.observability.memory_audit import (
    audit,
    audit_query,
    audit_scope,
    audit_uri,
    harness_from_user_agent,
)
from openviking.storage.queuefs.session_commit_msg import SessionCommitMsg


def test_native_harness_signatures_are_bounded():
    assert harness_from_user_agent("openviking-memory-hermes/1.2.3") == "hermes"
    assert harness_from_user_agent("openviking-memory-opencode/1.0.0-ome.1") == "opencode"
    assert harness_from_user_agent("openviking-memory-agent-plugins/1.2.3") == "agent_plugins"
    assert harness_from_user_agent("openviking-cli/0.5.7") == "cli"
    assert harness_from_user_agent(f"openviking-memory-{'a' * 33}/1") is None
    assert harness_from_user_agent("openviking-memory-hermes/1.2.3 unexpected") is None


def test_diagnostics_correlate_without_logging_query_or_path():
    secret = "api-key=fixture-secret"
    target = "viking://user/member/memories/" + secret
    with audit_scope(account="account", user="member", harness="hermes", trace_id="trace"):
        with patch("openviking.observability.memory_audit.audit_enabled", return_value=True):
            with patch("openviking.observability.memory_audit.logger.info") as emit:
                audit("recall.result", query=audit_query(secret), uri=audit_uri(target))
    template, payload = emit.call_args.args
    assert template == "memory_audit %s"
    event = json.loads(payload)
    assert secret not in payload
    assert event["account"] == "account"
    assert event["harness"] == "hermes"
    assert event["trace_id"] == "trace"


def test_queue_audit_identity_is_optional_and_round_trips():
    common = dict(
        task_id="task", session_id="session", session_uri="uri", archive_uri="archive", user={}
    )
    assert SessionCommitMsg.from_dict(common).audit_harness is None
    message = SessionCommitMsg(**common, audit_harness="opencode", audit_trace_id="trace")
    assert SessionCommitMsg.from_dict(message.to_dict()) == message
