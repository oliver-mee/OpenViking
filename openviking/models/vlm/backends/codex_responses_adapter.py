# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from openviking.models.model_error import ModelError, ModelErrorKind, model_error_from_status
from openviking.utils.message_format import sanitize_openai_messages

_Route = tuple[object, str, str, bytes]


@dataclass(frozen=True)
class _NativeItem:
    value: dict[str, Any] = field(repr=False)


@dataclass
class _ToolExchange:
    route: _Route = field(repr=False)
    start: int
    items: list[_NativeItem] = field(repr=False)
    call_ids: tuple[str, ...]
    outputs: dict[str, _NativeItem] = field(default_factory=dict, repr=False)
    end: int = 0


class ResponsesTranscript(list[dict[str, Any]]):
    """Ordinary messages plus an in-memory overlay for one tool loop."""

    def __init__(self, messages: Iterable[dict[str, Any]] = ()):
        super().__init__(messages)
        self._pending: _ToolExchange | None = None
        self._completed: list[_ToolExchange] = []
        self._threads: dict[_Route, str] = {}

    def thread_id(self, route: _Route) -> str:
        if route not in self._threads:
            self._threads[route] = uuid4().hex
        return self._threads[route]

    def messages_for_route(self, route: _Route) -> Iterator[dict[str, Any] | _NativeItem]:
        self._pending = None
        start = 0
        for exchange in self._completed:
            if exchange.route != route:
                continue
            yield from sanitize_openai_messages(self[start : exchange.start])
            yield from exchange.items
            yield from (exchange.outputs[call_id] for call_id in exchange.call_ids)
            start = exchange.end
        yield from sanitize_openai_messages(self[start:])

    def add_tool_result(
        self, call_id: str, fallback_messages: list[dict[str, Any]], result: Any
    ) -> None:
        self.extend(fallback_messages)
        exchange = self._pending
        if exchange is None:
            return
        if call_id not in exchange.call_ids or call_id in exchange.outputs:
            self._pending = None
            return
        exchange.outputs[call_id] = _NativeItem(
            {
                "type": "function_call_output",
                "call_id": call_id,
                "output": _convert_tool_output_for_responses(result),
            }
        )
        if len(exchange.outputs) == len(exchange.call_ids):
            exchange.end = len(self)
            self._completed.append(exchange)
            self._pending = None

    def record_completed_turn(self, route: _Route, output: list[Any]) -> None:
        items = []
        call_ids = []
        has_opaque_reasoning = False
        for item in output:
            kind = _item_get(item, "type")
            if kind == "reasoning" and _item_get(item, "encrypted_content"):
                raw = dict(item) if isinstance(item, dict) else item.model_dump(exclude_unset=True)
                raw.pop("status", None)
                raw.setdefault("summary", [])
                if raw.get("content"):
                    raw["content"] = None
                items.append(_NativeItem(raw))
                has_opaque_reasoning = True
            elif kind == "function_call":
                call_id = _item_get(item, "call_id")
                name = _item_get(item, "name")
                arguments = _item_get(item, "arguments")
                if (
                    not isinstance(call_id, str)
                    or not call_id
                    or call_id in call_ids
                    or not isinstance(name, str)
                    or not isinstance(arguments, str)
                ):
                    return
                call_ids.append(call_id)
                items.append(
                    _NativeItem(
                        {
                            "type": "function_call",
                            "call_id": call_id,
                            "name": name,
                            "arguments": arguments,
                        }
                    )
                )
        if has_opaque_reasoning and call_ids:
            self._pending = _ToolExchange(route, len(self), items, tuple(call_ids))


def _convert_content_for_responses(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return str(content) if content else ""
    converted: List[Dict[str, Any]] = []
    for part in content:
        if not isinstance(part, dict):
            continue
        part_type = part.get("type")
        if part_type == "text":
            converted.append({"type": "input_text", "text": part.get("text", "")})
            continue
        if part_type == "image_url":
            image_value = part.get("image_url", {})
            url = image_value.get("url", "") if isinstance(image_value, dict) else str(image_value)
            entry: Dict[str, Any] = {"type": "input_image", "image_url": url}
            if isinstance(image_value, dict) and image_value.get("detail"):
                entry["detail"] = image_value["detail"]
            converted.append(entry)
            continue
        if part_type in {"input_text", "input_image"}:
            converted.append(part)
            continue
        text_value = part.get("text")
        if text_value:
            converted.append({"type": "input_text", "text": text_value})
    return converted or ""


def _convert_tools_for_responses(tools: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(tools, list):
        return None
    converted: List[Dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function")
        if not isinstance(function, dict):
            continue
        name = str(function.get("name", "") or "").strip()
        if not name:
            continue
        converted.append(
            {
                "type": "function",
                "name": name,
                "description": function.get("description", ""),
                "parameters": function.get("parameters", {}),
                "strict": function.get("strict") is True,
            }
        )
    return converted or None


def _stringify_response_payload(value: Any, *, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        text_parts: List[str] = []
        for part in value:
            if not isinstance(part, dict):
                continue
            part_type = part.get("type")
            if part_type in {"text", "input_text", "output_text"}:
                text = part.get("text")
                if text is not None:
                    text_parts.append(str(text))
        if text_parts:
            return "".join(text_parts)
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)


def _convert_tool_output_for_responses(content: Any) -> Any:
    if isinstance(content, list):
        converted = _convert_content_for_responses(content)
        if isinstance(converted, list) and any(
            part.get("type") == "input_image" for part in converted if isinstance(part, dict)
        ):
            return converted
    return _stringify_response_payload(content)


def _convert_tool_call_history(tool_calls: Any) -> List[Dict[str, Any]]:
    if not isinstance(tool_calls, list):
        return []
    converted: List[Dict[str, Any]] = []
    for tool_call in tool_calls:
        if not isinstance(tool_call, dict):
            continue
        function = tool_call.get("function")
        if not isinstance(function, dict):
            continue
        name = str(function.get("name", "") or "").strip()
        if not name:
            continue
        converted.append(
            {
                "type": "function_call",
                "call_id": str(tool_call.get("id", "") or tool_call.get("call_id", "") or ""),
                "name": name,
                "arguments": _stringify_response_payload(function.get("arguments"), default="{}"),
            }
        )
    return converted


def _convert_message_for_responses(message: Dict[str, Any]) -> List[Dict[str, Any]]:
    role = str(message.get("role", "user") or "user")
    content = message.get("content")
    if role == "tool":
        return [
            {
                "type": "function_call_output",
                "call_id": str(message.get("tool_call_id", "") or message.get("call_id", "") or ""),
                "output": _convert_tool_output_for_responses(content),
            }
        ]
    if role == "assistant":
        converted: List[Dict[str, Any]] = []
        converted_content = _convert_content_for_responses(content)
        if converted_content not in ("", []):
            converted.append({"role": "assistant", "content": converted_content})
        converted.extend(_convert_tool_call_history(message.get("tool_calls")))
        return converted
    normalized_role = role if role in {"user", "assistant"} else "user"
    return [{"role": normalized_role, "content": _convert_content_for_responses(content)}]


def _item_get(obj: Any, key: str, default: Any = None) -> Any:
    value = getattr(obj, key, None)
    if value is None and isinstance(obj, dict):
        value = obj.get(key, default)
    return default if value is None else value


def _build_chat_completion_like_response(
    final_response: Any, model: str, finish_reason: Optional[str]
) -> Any:
    text_parts: List[str] = []
    tool_calls: List[Any] = []
    for item in getattr(final_response, "output", []) or []:
        item_type = _item_get(item, "type")
        if item_type == "message":
            for part in _item_get(item, "content", []) or []:
                if _item_get(part, "type") in {"output_text", "text"}:
                    text_parts.append(str(_item_get(part, "text", "")))
            continue
        if item_type == "function_call" and finish_reason is None:
            tool_calls.append(
                SimpleNamespace(
                    id=_item_get(item, "call_id", ""),
                    type="function",
                    function=SimpleNamespace(
                        name=_item_get(item, "name", ""),
                        arguments=_item_get(item, "arguments", "{}"),
                    ),
                )
            )
    usage_raw = getattr(final_response, "usage", None)
    usage = None
    if usage_raw is not None:
        input_details = _item_get(usage_raw, "input_tokens_details")
        output_details = _item_get(usage_raw, "output_tokens_details")
        usage = SimpleNamespace(
            prompt_tokens=getattr(usage_raw, "input_tokens", 0),
            completion_tokens=getattr(usage_raw, "output_tokens", 0),
            total_tokens=getattr(usage_raw, "total_tokens", 0),
            prompt_tokens_details={"cached_tokens": _item_get(input_details, "cached_tokens")}
            if input_details is not None
            else None,
            completion_tokens_details={
                "reasoning_tokens": _item_get(output_details, "reasoning_tokens")
            }
            if output_details is not None
            else None,
        )
    message = SimpleNamespace(
        role="assistant",
        content="".join(text_parts).strip() or None,
        tool_calls=tool_calls or None,
    )
    choice = SimpleNamespace(
        index=0,
        message=message,
        finish_reason=finish_reason or ("tool_calls" if tool_calls else "stop"),
    )
    return SimpleNamespace(
        choices=[choice],
        model=model,
        usage=usage,
    )


def _build_final_response_from_stream_events(
    completed_response: Any,
    collected_output_items: List[Any],
    collected_text_deltas: List[str],
    has_function_calls: bool,
) -> Any:
    output = getattr(completed_response, "output", None) if completed_response is not None else None
    if output:
        return completed_response

    fallback_output: List[Any] = []
    if collected_output_items:
        fallback_output = list(collected_output_items)
    elif collected_text_deltas and not has_function_calls:
        fallback_output = [
            SimpleNamespace(
                type="message",
                role="assistant",
                status="completed",
                content=[SimpleNamespace(type="output_text", text="".join(collected_text_deltas))],
            )
        ]

    return SimpleNamespace(
        output=fallback_output,
        usage=getattr(completed_response, "usage", None)
        if completed_response is not None
        else None,
    )


class CodexCompletionsAdapter:
    def __init__(
        self,
        client_factory: Callable[[], Any],
        model: str,
        auth_retry_client_factory: Optional[Callable[[], Any]] = None,
        allow_continuation: bool = False,
    ):
        self._client_factory = client_factory
        self._model = model
        self._auth_retry_client_factory = auth_retry_client_factory
        self._allow_continuation = allow_continuation

    def _create_response(self, **kwargs) -> Any:
        client = self._client_factory()
        messages = kwargs.get("messages") or []
        model = kwargs.get("model") or self._model
        transcript = kwargs.get("_responses_transcript")
        include = (kwargs.get("extra_body") or {}).get("include")
        continuation: tuple[ResponsesTranscript, _Route] | None = None
        if (
            self._allow_continuation
            and isinstance(transcript, ResponsesTranscript)
            and isinstance(include, list)
            and "reasoning.encrypted_content" in include
        ):
            route: _Route = (
                self,
                model,
                str(client.base_url),
                hashlib.sha256(client.api_key.encode()).digest(),
            )
            continuation = (transcript, route)
            messages = transcript.messages_for_route(route)
        instructions_parts: List[str] = []
        input_messages: List[Dict[str, Any]] = []
        for message in messages:
            if isinstance(message, _NativeItem):
                input_messages.append(message.value)
                continue
            if not isinstance(message, dict):
                continue
            role = str(message.get("role", "user") or "user")
            content = message.get("content") or ""
            if role in {"system", "developer"}:
                instructions_parts.append(content if isinstance(content, str) else str(content))
                continue
            input_messages.extend(_convert_message_for_responses(message))
        response_kwargs: Dict[str, Any] = {
            "model": model,
            "instructions": "\n\n".join(part for part in instructions_parts if part).strip()
            or "You are a helpful assistant.",
            "input": input_messages or [{"role": "user", "content": ""}],
            "store": False,
        }
        if continuation is not None:
            transcript, route = continuation
            response_kwargs["include"] = ["reasoning.encrypted_content"]
            response_kwargs["extra_headers"] = {"thread-id": transcript.thread_id(route)}
        tools = _convert_tools_for_responses(kwargs.get("tools"))
        if tools:
            response_kwargs["tools"] = tools
            tool_choice = kwargs.get("tool_choice")
            if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
                tool_choice = {"type": "function", "name": tool_choice["function"]["name"]}
            if tool_choice is not None:
                response_kwargs["tool_choice"] = tool_choice
        response_format = kwargs.get("response_format") or (kwargs.get("extra_body") or {}).get(
            "response_format"
        )
        if response_format:
            if response_format.get("type") == "json_schema":
                response_format = {**response_format["json_schema"], "type": "json_schema"}
            response_kwargs["text"] = {"format": response_format}
        reasoning_effort = kwargs.get("reasoning_effort")
        if reasoning_effort:
            response_kwargs["reasoning"] = {"effort": reasoning_effort}
        collected_output_items: List[Any] = []
        collected_text_deltas: List[str] = []
        has_function_calls = False
        completed_response = None
        finish_reason = None
        try:
            stream = client.responses.create(**response_kwargs, stream=True)
        except Exception as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code is None:
                status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code != 401 or self._auth_retry_client_factory is None:
                raise
            client = self._auth_retry_client_factory()
            stream = client.responses.create(**response_kwargs, stream=True)
        try:
            for event in stream:
                event_type = getattr(event, "type", "")
                if event_type == "response.output_item.done":
                    item = getattr(event, "item", None)
                    if item is not None:
                        collected_output_items.append(item)
                    continue
                if "output_text.delta" in event_type:
                    delta = getattr(event, "delta", "")
                    if delta:
                        collected_text_deltas.append(delta)
                    continue
                if "function_call" in event_type:
                    has_function_calls = True
                    continue
                if event_type in {"response.completed", "response.incomplete", "response.failed"}:
                    completed_response = getattr(event, "response", None)
                    if event_type == "response.failed":
                        error = _item_get(completed_response, "error")
                        raise model_error_from_status(
                            502,
                            "Codex Responses request failed.",
                            provider="openai-codex",
                            code=_item_get(error, "code"),
                        )
                    if event_type == "response.incomplete":
                        details = _item_get(completed_response, "incomplete_details")
                        finish_reason = {
                            "max_output_tokens": "length",
                            "content_filter": "content_filter",
                        }.get(_item_get(details, "reason"))
                        if finish_reason is None:
                            raise ModelError(
                                ModelErrorKind.UNKNOWN,
                                "Codex Responses request was incomplete.",
                                provider="openai-codex",
                            )
                    break
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()
        if completed_response is None:
            raise ModelError(
                ModelErrorKind.TRANSIENT_NETWORK_ERROR,
                "Codex Responses stream ended without a terminal response.",
                provider="openai-codex",
            )
        final_response = _build_final_response_from_stream_events(
            completed_response,
            collected_output_items,
            collected_text_deltas,
            has_function_calls,
        )
        if continuation is not None and finish_reason is None:
            transcript, route = continuation
            transcript.record_completed_turn(route, final_response.output or [])
        return _build_chat_completion_like_response(final_response, model, finish_reason)

    def create(self, **kwargs) -> Any:
        if kwargs.get("stream"):
            raise NotImplementedError("Streaming is not supported for openai-codex.")
        response = self._create_response(**kwargs)
        return response


class CodexChatShim:
    def __init__(self, adapter: CodexCompletionsAdapter):
        self.completions = adapter


class CodexAsyncCompletionsAdapter:
    def __init__(self, sync_adapter: CodexCompletionsAdapter):
        self._sync_adapter = sync_adapter

    async def create(self, **kwargs) -> Any:
        if kwargs.get("stream"):
            raise NotImplementedError("Streaming is not supported for openai-codex.")
        response = await asyncio.to_thread(self._sync_adapter._create_response, **kwargs)
        return response


class CodexAsyncChatShim:
    def __init__(self, adapter: CodexAsyncCompletionsAdapter):
        self.completions = adapter
