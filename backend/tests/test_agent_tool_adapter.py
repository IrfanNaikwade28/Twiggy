"""MCP ↔ Gemini tool bridge tests (no network, no paid API calls).

Covers schema sanitization, function-declaration generation, MCP result
conversion (structured, textual and error payloads), malformed error text,
history reconstruction and payload truncation.
"""

from types import SimpleNamespace

from google.genai import types

from app.agent.tool_adapter import (
    MCPToolInfo,
    function_call_part,
    function_response_part,
    history_to_contents,
    parse_tool_error_text,
    sanitize_schema,
    to_function_declaration,
    to_function_declarations,
    tool_result_payload,
    truncate_payload,
    unknown_tool_payload,
)
from app.models import Message

# The eight real MCP tools, as the server would describe them (condensed).
REAL_TOOLS = [
    MCPToolInfo(
        name="search_restaurants",
        description="Search restaurants.",
        input_schema={
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name."},
                "open_only": {"type": "boolean", "default": False},
                "page": {"type": "integer", "minimum": 1, "default": 1},
            },
            "required": [],
            "title": "search_restaurantsArguments",
            "$schema": "http://json-schema.org/draft-07/schema#",
        },
    ),
    MCPToolInfo(
        name="get_menu",
        description="Read one restaurant's menu.",
        input_schema={
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "minLength": 1, "maxLength": 16},
                "diet": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
                "exclude_allergens": {
                    "anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}],
                    "default": None,
                },
            },
            "required": ["restaurant_id"],
        },
    ),
    MCPToolInfo(
        name="place_order",
        description="Place the order.",
        input_schema={
            "type": "object",
            "properties": {
                "confirmation_id": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 64,
                    "description": "Single-use id from preview_order.",
                }
            },
            "required": ["confirmation_id"],
        },
    ),
]


def structured_result(payload):
    return SimpleNamespace(is_error=False, structured_content=payload, content=[])


def text_result(text, is_error=False):
    return SimpleNamespace(
        is_error=is_error,
        structured_content=None,
        content=[SimpleNamespace(text=text)],
    )


# --- schema sanitization ----------------------------------------------------


def test_schema_keeps_supported_keywords_and_drops_rest():
    cleaned = sanitize_schema(
        {
            "type": "object",
            "title": "Args",
            "$schema": "http://json-schema.org/draft-07/schema#",
            "additionalProperties": False,
            "properties": {
                "n": {"type": "integer", "minimum": 1, "format": "int64", "title": "n"},
            },
            "required": ["n"],
        }
    )
    assert cleaned["type"] == "object"
    assert "title" not in cleaned and "$schema" not in cleaned
    assert "additionalProperties" not in cleaned
    assert cleaned["properties"]["n"] == {"type": "integer", "minimum": 1}


def test_schema_becomes_object_root_when_type_missing():
    cleaned = sanitize_schema({"properties": {"a": {"type": "string"}}, "required": ["a"]})
    assert cleaned["type"] == "object"
    assert cleaned["required"] == ["a"]


def test_schema_non_object_input_yields_minimal_object():
    assert sanitize_schema(None) == {"type": "object", "properties": {}}
    assert sanitize_schema("nonsense") == {"type": "object", "properties": {}}
    assert sanitize_schema({"type": "array", "items": {"type": "string"}}) == {
        "type": "object",
        "properties": {},
    }


def test_schema_unwraps_nullable_anyof():
    cleaned = sanitize_schema(
        {
            "type": "object",
            "properties": {
                "diet": {"anyOf": [{"type": "string"}, {"type": "null"}]},
            },
            "required": ["diet"],
        }
    )
    assert cleaned["properties"]["diet"] == {"type": "string"}
    assert cleaned["required"] == ["diet"]


def test_schema_resolves_local_refs():
    cleaned = sanitize_schema(
        {
            "$defs": {"Id": {"type": "string", "maxLength": 8}},
            "type": "object",
            "properties": {"dish_id": {"$ref": "#/$defs/Id"}},
            "required": ["dish_id"],
        }
    )
    assert cleaned["properties"]["dish_id"] == {"type": "string", "maxLength": 8}


def test_schema_type_list_drops_null_and_marks_nullable():
    cleaned = sanitize_schema(
        {"type": "object", "properties": {"x": {"type": ["string", "null"]}}}
    )
    assert cleaned["properties"]["x"]["type"] == "string"
    assert cleaned["properties"]["x"]["nullable"] is True


def test_schema_drops_required_properties_that_do_not_exist():
    cleaned = sanitize_schema(
        {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a", "ghost"]}
    )
    assert cleaned["required"] == ["a"]


# --- function declarations --------------------------------------------------


def test_function_declaration_generation_from_mcp_tools():
    declarations = to_function_declarations(REAL_TOOLS)
    # Sorted by name, sanitized, and typed as Gemini FunctionDeclarations.
    assert [d.name for d in declarations] == ["get_menu", "place_order", "search_restaurants"]
    assert all(isinstance(d, types.FunctionDeclaration) for d in declarations)
    place = declarations[1]
    assert place.description == "Place the order."
    assert place.parameters_json_schema["required"] == ["confirmation_id"]


def test_function_declaration_single_tool():
    declaration = to_function_declaration(REAL_TOOLS[1])
    schema = declaration.parameters_json_schema
    assert schema["type"] == "object"
    # anyOf/null unwrapped for Gemini.
    assert schema["properties"]["diet"] == {"type": "string"}
    assert "exclude_allergens" in schema["properties"]


def test_function_declaration_tolerates_broken_schema():
    broken = MCPToolInfo(name="weird", description="", input_schema={"type": "object"})
    declaration = to_function_declaration(broken)
    assert declaration.parameters_json_schema["type"] == "object"


# --- result conversion ------------------------------------------------------


def test_tool_result_payload_structured_success():
    payload = tool_result_payload("view_cart", structured_result({"subtotal": 100}))
    assert payload == {"is_error": False, "result": {"subtotal": 100}}


def test_tool_result_payload_text_fallback():
    payload = tool_result_payload("view_cart", text_result("plain text result"))
    assert payload == {"is_error": False, "result": "plain text result"}


def test_tool_result_payload_parses_backend_error_json():
    body = '{"error": "cart_changed", "message": "cart differs", "status_code": 409}'
    result = text_result(f"Error executing tool place_order: {body}", is_error=True)
    payload = tool_result_payload("place_order", result)
    assert payload["is_error"] is True
    assert payload["error"] == "cart_changed"
    assert payload["message"] == "cart differs"
    assert payload["status_code"] == 409


def test_tool_result_payload_handles_malformed_error_text():
    payload = tool_result_payload(
        "view_cart", text_result("Error executing tool view_cart: boom", is_error=True)
    )
    assert payload == {"is_error": True, "error": "tool_error", "message": "boom"}


def test_parse_tool_error_text_without_prefix_returns_raw():
    assert parse_tool_error_text("not json at all") == "not json at all"
    assert parse_tool_error_text('{"error": "x"}') == {"error": "x"}
    # Truncated/corrupt JSON is returned as text, never raised.
    assert parse_tool_error_text('Error executing tool t: {"broken') == '{"broken'


def test_unknown_tool_payload_is_an_error_for_the_model():
    payload = unknown_tool_payload("drop_all_tables")
    assert payload["is_error"] is True
    assert payload["error"] == "unknown_tool"
    assert "drop_all_tables" in payload["message"]


# --- parts and history ------------------------------------------------------


def test_function_call_and_response_parts_round_trip():
    call = function_call_part({"id": "abc", "name": "get_menu", "arguments": {"restaurant_id": "R001"}})
    assert call.function_call.id == "abc"
    assert call.function_call.name == "get_menu"
    assert call.function_call.args == {"restaurant_id": "R001"}

    response = function_response_part("abc", "get_menu", {"is_error": False, "result": {}})
    assert response.function_response.name == "get_menu"
    assert response.function_response.id == "abc"


def test_history_interleaves_calls_and_responses():
    user = Message(role="user", content="add D0001")
    assistant = Message(
        role="assistant",
        content="Added.",
        tool_calls=[
            {
                "round": 1,
                "id": "c1",
                "name": "add_to_cart",
                "arguments": {"dish_id": "D0001"},
                "payload": {"is_error": False, "result": {"subtotal": 343}},
            }
        ],
    )
    contents = history_to_contents([user, assistant])

    assert [c.role for c in contents] == ["user", "model", "user", "model"]
    assert contents[1].parts[0].function_call.name == "add_to_cart"
    assert contents[2].parts[0].function_response.name == "add_to_cart"
    assert contents[3].parts[0].text == "Added."


def test_history_multiple_rounds_keep_pairing():
    user = Message(role="user", content="order food")
    assistant = Message(
        role="assistant",
        content="Done",
        tool_calls=[
            {"round": 1, "id": "a", "name": "search_restaurants", "arguments": {},
             "payload": {"is_error": False, "result": {"items": []}}},
            {"round": 1, "id": "b", "name": "get_menu", "arguments": {},
             "payload": {"is_error": False, "result": {"dishes": []}}},
            {"round": 2, "id": "c", "name": "view_cart", "arguments": {},
             "payload": {"is_error": False, "result": {"items": []}}},
        ],
    )
    contents = history_to_contents([user, assistant])
    roles = [c.role for c in contents]
    # user → model(2 calls) → user(2 responses) → model(1 call) → user → model(text)
    assert roles == ["user", "model", "user", "model", "user", "model"]
    assert len(contents[1].parts) == 2
    assert len(contents[2].parts) == 2


def test_history_starts_at_user_message_and_skips_empty():
    orphan_assistant = Message(role="assistant", content="leftover", tool_calls=None)
    empty_user = Message(role="user", content="", tool_calls=None)
    real_user = Message(role="user", content="hello", tool_calls=None)
    contents = history_to_contents([orphan_assistant, empty_user, real_user])
    assert [c.role for c in contents] == ["user"]
    assert contents[0].parts[0].text == "hello"


def test_history_merges_consecutive_user_messages():
    first = Message(role="user", content="one", tool_calls=None)
    second = Message(role="user", content="two", tool_calls=None)
    contents = history_to_contents([first, second])
    assert len(contents) == 1
    assert [p.text for p in contents[0].parts] == ["one", "two"]


def test_truncate_payload_bounds_large_results():
    small = {"items": list(range(10))}
    assert truncate_payload(small, limit=1000) is small
    big = {"items": ["x" * 100] * 100}
    truncated = truncate_payload(big, limit=500)
    assert truncated["truncated"] is True
    assert len(truncated["preview"]) <= 500
