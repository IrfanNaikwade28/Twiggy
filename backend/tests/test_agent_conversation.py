"""Conversation persistence tests (database level, no HTTP).

Covers creation, ownership isolation (identical 404 for foreign and unknown
ids), bounded history with pairing-safe trimming, message append, listing
and the JSON-safe state snapshot.
"""

import json

import pytest

from app.agent import conversation as conv_service
from app.agent.errors import AgentError


def make_user(db_session) -> int:
    from app.services import auth as auth_service

    token = auth_service.create_eval_user(
        db_session, diet="veg", allergens=[], city="Bengaluru", budget=500
    )
    return auth_service.authenticate(db_session, token).id


def test_create_conversation_belongs_to_user(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    assert conversation.user_id == user_id
    assert conversation.confirmation_state == "empty"
    assert conversation.pending_confirmation_id is None
    assert len(conversation.id) == 32  # uuid4 hex: opaque, unguessable


def test_resolve_without_id_creates_new(db_session):
    user_id = make_user(db_session)
    first = conv_service.resolve_conversation(db_session, user_id, None)
    second = conv_service.resolve_conversation(db_session, user_id, None)
    assert first.id != second.id


def test_resolve_returns_own_conversation(db_session):
    user_id = make_user(db_session)
    created = conv_service.create_conversation(db_session, user_id)
    resolved = conv_service.resolve_conversation(db_session, user_id, created.id)
    assert resolved.id == created.id


def test_foreign_conversation_is_not_found(db_session):
    owner = make_user(db_session)
    stranger = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, owner)

    with pytest.raises(AgentError) as foreign:
        conv_service.resolve_conversation(db_session, stranger, conversation.id)
    with pytest.raises(AgentError) as unknown:
        conv_service.resolve_conversation(db_session, stranger, "doesnotexist")

    # Identical status and code: existence cannot be probed across users.
    assert foreign.value.status_code == unknown.value.status_code == 404
    assert foreign.value.code == unknown.value.code == "conversation_not_found"


def test_get_owned_conversation_rejects_foreign_id(db_session):
    owner = make_user(db_session)
    stranger = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, owner)
    with pytest.raises(AgentError) as exc:
        conv_service.get_owned_conversation(db_session, stranger, conversation.id)
    assert exc.value.status_code == 404


def test_multi_turn_persistence_and_ordering(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    conv_service.append_user_message(db_session, conversation, "first")
    conv_service.append_assistant_message(db_session, conversation, "reply 1", [])
    conv_service.append_user_message(db_session, conversation, "second")
    conv_service.append_assistant_message(db_session, conversation, "reply 2", [])

    messages = conv_service.load_messages(db_session, conversation.id, limit=40)
    assert [(m.role, m.content) for m in messages] == [
        ("user", "first"),
        ("assistant", "reply 1"),
        ("user", "second"),
        ("assistant", "reply 2"),
    ]


def test_history_is_bounded_to_limit(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    for index in range(10):
        conv_service.append_user_message(db_session, conversation, f"m{index}")
        conv_service.append_assistant_message(db_session, conversation, f"a{index}", [])

    messages = conv_service.load_messages(db_session, conversation.id, limit=4)
    # Most recent 4, still oldest-first.
    assert [m.content for m in messages] == ["m8", "a8", "m9", "a9"]
    assert messages[0].role == "user"


def test_history_never_starts_mid_tool_exchange(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    conv_service.append_user_message(db_session, conversation, "start")
    conv_service.append_assistant_message(
        db_session,
        conversation,
        "done",
        [{"round": 1, "id": "x", "name": "view_cart", "arguments": {},
          "payload": {"is_error": False, "result": {}}}],
    )
    conv_service.append_user_message(db_session, conversation, "next")
    conv_service.append_assistant_message(db_session, conversation, "ok", [])

    # An even limit that would start on the assistant message must be
    # trimmed back to the first user message of the pair.
    messages = conv_service.load_messages(db_session, conversation.id, limit=3)
    assert messages[0].role == "user"
    assert messages[0].content == "next"


def test_tool_trace_is_stored_and_retrieved(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    trace = [
        {"round": 1, "id": "a", "name": "preview_order", "arguments": {},
         "payload": {"is_error": False, "result": {"confirmation_id": "C1"}}}
    ]
    conv_service.append_assistant_message(db_session, conversation, "preview", trace)
    stored = conv_service.conversation_messages(db_session, conversation.id)[-1]
    assert stored.tool_calls[0]["payload"]["result"]["confirmation_id"] == "C1"


def test_list_conversations_returns_only_own_with_counts(db_session):
    owner = make_user(db_session)
    stranger = make_user(db_session)
    first = conv_service.create_conversation(db_session, owner)
    conv_service.append_user_message(db_session, first, "hi")
    conv_service.append_assistant_message(db_session, first, "hello", [])
    second = conv_service.create_conversation(db_session, owner)
    conv_service.append_user_message(db_session, second, "yo")

    mine = conv_service.list_conversations(db_session, owner)
    assert {c.id for c, _ in mine} == {first.id, second.id}
    counts = dict((c.id, n) for c, n in mine)
    assert counts[first.id] == 2
    assert counts[second.id] == 1

    theirs = conv_service.list_conversations(db_session, stranger)
    assert theirs == []


def test_list_conversations_orders_by_recent_activity(db_session):
    user_id = make_user(db_session)
    older = conv_service.create_conversation(db_session, user_id)
    conv_service.append_user_message(db_session, older, "old")
    newer = conv_service.create_conversation(db_session, user_id)
    conv_service.append_user_message(db_session, newer, "new")

    listed = [c.id for c, _ in conv_service.list_conversations(db_session, user_id)]
    assert listed[0] == newer.id


def test_conversation_state_is_json_safe(db_session):
    user_id = make_user(db_session)
    conversation = conv_service.create_conversation(db_session, user_id)
    conv_service.append_user_message(db_session, conversation, "hi")

    state = conv_service.conversation_state(conversation)
    assert state["confirmation_state"] == "empty"
    assert state["pending_confirmation_id"] is None
    assert state["pending_expires_at"] is None
    # Must survive json.dumps (streaming endpoint serializes events).
    json.dumps(state)
