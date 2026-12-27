"""MCP ↔ Gemini tool bridge.

Converts the *live* MCP tool definitions into Gemini function declarations
and converts MCP tool results into the JSON payloads Gemini consumes.
There is no second set of ordering tools here: every declaration comes from
``list_tools`` on the real server, and every result comes from ``call_tool``.

Schema handling is deliberately conservative: MCP input schemas are Pydantic
JSON schemas, while Gemini accepts a subset of JSON Schema. ``sanitize_schema``
keeps only the supported keywords, resolves local ``$refs``, drops nullable
``anyOf`` wrappers (optionality is expressed by ``required``) and guarantees an
object root — malformed input can never crash a turn.
"""

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from google.genai import types

# Keywords Gemini's function-declaration schema supports (conservative subset).
_ALLOWED_KEYS = frozenset(
    {
        "type",
        "description",
        "properties",
        "required",
        "items",
        "enum",
        "default",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "pattern",
        "nullable",
    }
)

_MAX_SCHEMA_DEPTH = 8

# The MCP SDK prefixes deliberate ToolError messages with this text.
_TOOL_ERROR_PREFIX = re.compile(r"^Error executing tool \w+: ")


@dataclass
class MCPToolInfo:
    """A tool as discovered from the MCP server."""

    name: str
    description: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Schema conversion
# ---------------------------------------------------------------------------


def sanitize_schema(schema: Any) -> dict[str, Any]:
    """Normalize an MCP input schema into a Gemini-safe object schema."""
    raw = dict(schema) if isinstance(schema, dict) else {}
    defs = raw.get("$defs") or raw.get("definitions") or {}
    body = {
        k: v
        for k, v in raw.items()
        if k not in ("$defs", "definitions", "$schema", "title")
    }
    cleaned = _clean_node(body, defs, depth=0)

    if cleaned.get("type") != "object":
        properties = cleaned.get("properties")
        cleaned = {
            "type": "object",
            "properties": properties if isinstance(properties, dict) else {},
        }

    # ``required`` must only reference properties that survived sanitization.
    required = cleaned.get("required")
    if isinstance(required, list):
        kept = [r for r in required if r in cleaned["properties"]]
        if kept:
            cleaned["required"] = kept
        else:
            cleaned.pop("required", None)
    return cleaned


def _clean_node(node: Any, defs: dict[str, Any], depth: int) -> dict[str, Any]:
    if not isinstance(node, dict) or depth > _MAX_SCHEMA_DEPTH:
        return {"type": "object", "properties": {}}

    # Resolve local references ($ref: "#/$defs/Foo").
    ref = node.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        target = defs.get(name)
        if isinstance(target, dict):
            node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
        else:
            node = {k: v for k, v in node.items() if k != "$ref"}

    # Unwrap anyOf/oneOf: drop null branches, keep a single concrete branch.
    for combinator in ("anyOf", "oneOf"):
        branches = node.get(combinator)
        if isinstance(branches, list):
            concrete = [
                b
                for b in branches
                if isinstance(b, dict) and b.get("type") not in ("null", None)
            ]
            if len(concrete) == 1:
                merged = {**concrete[0]}
                for key in ("description", "nullable"):
                    if key in node and key not in merged:
                        merged[key] = node[key]
                node = merged
            else:
                node = {k: v for k, v in node.items() if k != combinator}

    # Normalize type lists like ["string", "null"].
    type_value = node.get("type")
    if isinstance(type_value, list):
        concrete_types = [t for t in type_value if t != "null"]
        node = dict(node)
        if "null" in type_value:
            node["nullable"] = True
        node["type"] = concrete_types[0] if concrete_types else "object"

    cleaned: dict[str, Any] = {}
    for key, value in node.items():
        if key not in _ALLOWED_KEYS:
            continue
        if key == "properties" and isinstance(value, dict):
            cleaned[key] = {
                prop: _clean_node(child, defs, depth + 1)
                for prop, child in value.items()
                if isinstance(child, dict)
            }
        elif key == "items":
            cleaned[key] = _clean_node(value, defs, depth + 1) if isinstance(value, dict) else {"type": "string"}
        elif key == "required" and isinstance(value, list):
            cleaned[key] = [str(r) for r in value if isinstance(r, str)]
        elif key == "description" and not isinstance(value, str):
            continue
        else:
            cleaned[key] = value

    if "type" not in cleaned:
        # No explicit type: infer object when properties exist, else drop.
        if "properties" in cleaned:
            cleaned["type"] = "object"
        else:
            cleaned.pop("properties", None)
    return cleaned


def to_function_declaration(tool: MCPToolInfo) -> types.FunctionDeclaration:
    """One MCP tool → one Gemini function declaration.

    Uses the SDK's native JSON-Schema field (``parameters_json_schema``);
    the sanitized schema is already a valid object schema.
    """
    return types.FunctionDeclaration(
        name=tool.name,
        description=tool.description or "",
        parameters_json_schema=sanitize_schema(tool.input_schema),
    )


def to_function_declarations(
    tools: list[MCPToolInfo],
) -> list[types.FunctionDeclaration]:
    declarations = [to_function_declaration(t) for t in tools if t.name]
    # Stable order keeps prompts deterministic across turns.
    declarations.sort(key=lambda d: d.name or "")
    return declarations


# ---------------------------------------------------------------------------
# Result conversion
# ---------------------------------------------------------------------------


def parse_tool_error_text(text: str) -> Any:
    """Extract the JSON payload from an MCP tool error message.

    The SDK prefixes deliberate errors with ``Error executing tool <name>: ``;
    everything after it is the backend's JSON payload. Returns the parsed
    payload when possible, otherwise the raw text.
    """
    payload_text = _TOOL_ERROR_PREFIX.sub("", text.strip(), count=1)
    if payload_text.startswith("{"):
        try:
            return json.loads(payload_text)
        except ValueError:
            return payload_text
    return payload_text


def _first_text(result: Any) -> str:
    parts = getattr(result, "content", None) or []
    texts = [p.text for p in parts if getattr(p, "text", None)]
    return "\n".join(texts)


def tool_result_payload(name: str, result: Any) -> dict[str, Any]:
    """Convert an MCP ``CallToolResult`` into the payload shown to Gemini.

    Business failures keep their machine-readable payload (``error``,
    ``message``, ``status_code``) so the model — and our guardrails — can act
    on the exact error code instead of guessing.
    """
    if getattr(result, "is_error", False):
        text = _first_text(result)
        parsed = parse_tool_error_text(text)
        if isinstance(parsed, dict) and parsed.get("error"):
            return {
                "is_error": True,
                "error": parsed.get("error"),
                "message": parsed.get("message") or text,
                "status_code": parsed.get("status_code"),
            }
        message = parsed if isinstance(parsed, str) and parsed else text
        return {"is_error": True, "error": "tool_error", "message": message or name}

    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return {"is_error": False, "result": structured}
    return {"is_error": False, "result": _first_text(result)}


def unknown_tool_payload(name: str) -> dict[str, Any]:
    """A synthetic failure for a tool name the model invented.

    Returned to the model (not raised) so it can correct itself instead of
    the turn failing.
    """
    return {
        "is_error": True,
        "error": "unknown_tool",
        "message": f"no tool named '{name}' exists; use one of the provided tools",
    }


# ---------------------------------------------------------------------------
# Gemini part / content construction
# ---------------------------------------------------------------------------


def function_call_part(call: Any) -> types.Part:
    """A stored/requested function call as a Gemini model part.

    Accepts either a ``FunctionCallRequest`` or a stored trace entry dict.
    """
    if isinstance(call, dict):
        call_id = call.get("id")
        name = call.get("name") or ""
        args = call.get("arguments") or {}
        signature = call.get("thought_signature")
    else:
        call_id = getattr(call, "id", None)
        name = getattr(call, "name", "") or ""
        args = getattr(call, "args", None) or {}
        signature = getattr(call, "thought_signature", None)
    return types.Part(
        function_call=types.FunctionCall(
            id=call_id,
            name=name,
            args=dict(args),
        ),
        thought_signature=signature,
    )


def function_response_part(
    call_id: str | None, name: str, response: dict[str, Any]
) -> types.Part:
    return types.Part.from_function_response(name=name, response=response, id=call_id)


def text_part(text: str) -> types.Part:
    return types.Part.from_text(text=text)


# ---------------------------------------------------------------------------
# Conversation history → Gemini contents
# ---------------------------------------------------------------------------

# Per-tool-result cap when history is replayed to the model (full payloads
# stay in the database and in the API responses; only the LLM view is cut).
_MAX_LLM_RESULT_CHARS = 4000


def truncate_payload(payload: Any, limit: int = _MAX_LLM_RESULT_CHARS) -> Any:
    """Bound one tool payload for the model without losing its shape."""
    try:
        text = json.dumps(payload, default=str, ensure_ascii=False)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return {"truncated": True, "preview": str(payload)[:limit]}
    if len(text) <= limit:
        return payload
    return {"truncated": True, "preview": text[:limit]}


def model_content(text: str, calls: Iterable[Any]) -> types.Content:
    """One model turn: optional text followed by its function calls."""
    parts: list[types.Part] = []
    if text:
        parts.append(text_part(text))
    parts.extend(function_call_part(call) for call in calls)
    return types.Content(role="model", parts=parts)


def response_content(parts: Sequence[types.Part]) -> types.Content:
    """Function responses — Gemini requires them right after the call turn."""
    return types.Content(role="user", parts=list(parts))


def history_to_contents(
    messages: Sequence[Any], max_result_chars: int = _MAX_LLM_RESULT_CHARS
) -> list[types.Content]:
    """Rebuild interleaved Gemini history from stored messages.

    Each stored assistant message replays as ``model(function_calls)`` then
    ``user(function_responses)`` per tool round, followed by its final text —
    the exact alternation the API requires. The history always starts with a
    user message, and consecutive user messages are merged.
    """
    pending = [m for m in messages if (m.content or m.tool_calls)]
    while pending and pending[0].role != "user":
        pending.pop(0)

    contents: list[types.Content] = []

    def _append_user(part: types.Part) -> None:
        if contents and contents[-1].role == "user":
            contents[-1].parts.append(part)
        else:
            contents.append(types.Content(role="user", parts=[part]))

    for message in pending:
        if message.role == "user":
            if message.content:
                _append_user(text_part(message.content))
            continue

        trace = message.tool_calls or []
        grouped: dict[int, list[dict[str, Any]]] = {}
        for entry in trace:
            grouped.setdefault(int(entry.get("round") or 0), []).append(entry)

        for entries in grouped.values():
            call_parts = [function_call_part(e) for e in entries]
            if call_parts:
                contents.append(types.Content(role="model", parts=call_parts))
            response_parts = [
                function_response_part(
                    e.get("id"),
                    e.get("name") or "",
                    truncate_payload(e.get("payload") or {}, max_result_chars),
                )
                for e in entries
            ]
            if response_parts:
                contents.append(types.Content(role="user", parts=response_parts))

        if message.content:
            contents.append(types.Content(role="model", parts=[text_part(message.content)]))
    return contents
