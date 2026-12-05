# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Structured memory diagnostics using the normal log sink and retention."""

import json
import logging
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from openviking.observability.context import get_observability_context
from openviking.observability.log_safety import safe_uri_for_log, short_hash
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)
_identity = ContextVar("memory_audit_identity", default={})
_harness_pattern = re.compile(
    r"openviking-memory-(opencode|hermes|codex|claude(?:[_-]code)?|cursor|pi|dsh(?:-desktop)?)/"
    r"[A-Za-z0-9._+\-]{1,80}",
    re.IGNORECASE,
)
_scope_pattern = re.compile(r"viking://(?:user|agent)/[^/]+/peers/([^/]+)(?:/|$)")


def harness_from_user_agent(value: str) -> str | None:
    match = _harness_pattern.fullmatch(value)
    if match:
        return match[1].lower().replace("-", "_")
    if re.fullmatch(r"openviking-cli/[A-Za-z0-9._+\-]{1,80}", value):
        return "cli"
    return None


@contextmanager
def audit_scope(**fields):
    token = _identity.set({**_identity.get(), **fields})
    try:
        yield
    finally:
        _identity.reset(token)


def audit_context(**fields) -> None:
    """Set identity inside an existing request or worker scope."""
    _identity.set({**_identity.get(), **fields})


def audit_trace() -> str:
    context = get_observability_context()
    return (
        _identity.get().get("trace_id")
        or context.get_trace_id()
        or (context.root.request_id if context.root else None)
        or uuid4().hex
    )


def audit_harness() -> str | None:
    return _identity.get().get("harness")


def _config():
    from openviking_cli.utils.config import get_openviking_config

    return get_openviking_config().log


def audit_enabled() -> bool:
    # A library caller need not initialize global configuration to exercise an
    # individual component, and diagnostics must never break that call.
    try:
        return logger.isEnabledFor(logging.INFO) and _config().memory_audit
    except (FileNotFoundError, ValueError, RuntimeError):
        return False


def audit_uri(uri: str) -> str:
    # The upstream safe locator keeps prompt-derived filenames out of logs.
    return safe_uri_for_log(uri)


def audit_query(value: str) -> dict:
    return {"hash": short_hash(value), "characters": len(value)}


def audit_messages(event: str, messages, **fields) -> None:
    """Keep every independently parseable message row under the formatter limit."""
    if not audit_enabled():
        return
    audit(event, count=len(messages), **fields)
    for message in messages:
        audit(
            f"{event}.message",
            message_id=message.id,
            role=message.role,
            message_peer=message.peer_id,
            **fields,
        )


def destination_for_uri(uri: str) -> str:
    match = _scope_pattern.match(uri)
    if match:
        return match[1]
    return "self"


def audit(event: str, *, ctx=None, **fields) -> None:
    if not audit_enabled():
        return
    root = get_observability_context().root
    identity = _identity.get()
    row = {
        "event": event,
        "account": ctx.account_id
        if ctx
        else identity.get("account", root.account_id if root else None),
        "user": ctx.user.user_id if ctx else identity.get("user", root.user_id if root else None),
        "peer": identity.get("peer") or (ctx.actor_peer_id if ctx else None),
        "session_id": identity.get("session_id"),
        "harness": identity.get("harness"),
        "trace_id": audit_trace(),
        **fields,
    }
    row = {
        key: None if isinstance(value, float) and not math.isfinite(value) else value
        for key, value in row.items()
    }
    try:
        payload = json.dumps(row, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError):
        return
    logger.info("memory_audit %s", payload)
