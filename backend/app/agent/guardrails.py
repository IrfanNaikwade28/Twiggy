"""Server-side order-confirmation guardrails.

The confirmation state machine lives on the ``Conversation`` row — bound to
the authenticated user and that conversation — and is enforced here, in
backend code, *before* any ``place_order`` call reaches the MCP server. The
model's memory of the chat is never consulted for authorization.

State machine::

    empty ──preview ok──▶ awaiting ──approval──▶ approved ──place ok──▶ empty
                            │  ▲                    │
       high-value preview   │  │ approval           │ non-approval message
                            ▼  │                    ▼
                        awaiting_extra ──2nd approval──▶ approved

While ``approved``, a successful re-preview of the *same* cart keeps the
approval (see ``record_preview``); a re-preview of a different cart demotes
back to ``awaiting``.

Invalidation (back to ``empty``, pending confirmation dropped):
- a cart mutation succeeds (``add_to_cart``, ``update_cart_item``,
  ``remove_from_cart``) — the cart no longer matches the preview
- ``preview_order`` fails (stale confirmation)
- ``place_order`` succeeds (confirmation consumed) or fails with a
  confirmation/cart error
- the user rejects, or the preview expires (checked at placement time)

Approval/rejection classification is deterministic text matching, not model
output: the model can never turn a "no" into an authorization.
"""

import re
from datetime import datetime
from typing import Any

from app.models import Conversation
from app.models.base import ensure_utc

# --- deterministic message classification ----------------------------------

_REJECTION_RE = re.compile(
    r"^\s*(?:"
    r"no+|nope|nah|n(?![a-z])|"
    r"cancel(?:\s+(?:it|that|the\s+order|my\s+order))?|stop|"
    r"never\s*mind|nevermind|don'?t|do\s+not|"
    r"i\s+(?:do\s+not|don'?t|changed\s+my\s+mind)|"
    r"not\s+now|reject|decline|i'?m\s+(?:good|fine|not\s+hungry)|"
    r"no\s+thanks|no\s+thank\s+you"
    r")\b",
    re.IGNORECASE,
)

_APPROVAL_RE = re.compile(
    r"^\s*(?:"
    r"yes|yep|yeah|y(?![a-z])|ok|okay|sure|"
    r"confirm(?:ed|ing)?|approve|proceed|go\s+ahead|"
    r"place\s+(?:it|my|the|this)\s+order|place\s+order|order\s+it|book\s+it|"
    r"do\s+it|that\s+works|looks?\s+good|please\s+place\s+it"
    r")\b",
    re.IGNORECASE,
)

# A message that mixes approval with a change request is NOT an approval:
# "yes, but remove the dessert" must never authorize placement.
_CHANGE_RE = re.compile(
    r"\b(?:"
    r"remove|delete|change|update|instead|add|swap|replace|wait|actually|"
    r"but|hold\s+on|never\s+mind|different|another|also|less|more|edit|"
    r"make\s+it|try\s+again|change\s+of\s+mind"
    r")\b",
    re.IGNORECASE,
)


def classify_message(text: str) -> str:
    """``"reject"`` | ``"approve"`` | ``"neutral"`` for one user message."""
    message = (text or "").strip()
    if not message:
        return "neutral"
    if _REJECTION_RE.match(message):
        return "reject"
    if _APPROVAL_RE.match(message) and not _CHANGE_RE.search(message):
        return "approve"
    return "neutral"


# --- state transitions ------------------------------------------------------


def invalidate(conversation: Conversation) -> None:
    """Drop any pending confirmation (cart changed, placed, stale, ...)."""
    conversation.confirmation_state = "empty"
    conversation.pending_confirmation_id = None
    conversation.pending_total = None
    conversation.pending_requires_extra = False
    conversation.pending_expires_at = None
    conversation.approved_at = None


def _mark_approved(conversation: Conversation, now: datetime) -> None:
    conversation.confirmation_state = "approved"
    conversation.approved_at = now


def apply_user_message(conversation: Conversation, text: str, now: datetime) -> str:
    """Fold the latest user message into the confirmation state.

    Returns the classification so the caller can shape its reply. Approval
    only ever *advances* a state that already holds a preview; a general
    message never creates authorization from nothing.
    """
    verdict = classify_message(text)
    state = conversation.confirmation_state or "empty"
    if verdict == "reject":
        invalidate(conversation)
    elif verdict == "approve":
        if state == "awaiting":
            if conversation.pending_requires_extra:
                # High-value: this is the FIRST approval; a second,
                # separate approval of the total is still required.
                conversation.confirmation_state = "awaiting_extra"
            else:
                _mark_approved(conversation, now)
        elif state == "awaiting_extra":
            _mark_approved(conversation, now)
        # "approved" stays approved; "empty" stays empty (an approval with
        # no preview is meaningless and must not authorize anything).
    else:  # neutral: subject change or small talk
        if state == "approved":
            # The approval was for a previous message; a new unrelated
            # message demotes it so placement needs fresh approval.
            conversation.confirmation_state = "awaiting"
            conversation.approved_at = None
    return verdict


def _as_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    if isinstance(value, str):
        try:
            return ensure_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def record_preview(conversation: Conversation, result: dict[str, Any]) -> None:
    """Store a successful ``preview_order`` result as the pending confirmation.

    Normally a fresh preview resets to ``awaiting``: it supersedes any
    earlier approval, because the cart it describes may differ.

    Exception — re-previewing while already ``approved`` keeps the approval
    when the new preview describes the same cart (identical subtotal). Any
    cart mutation invalidates the approval *before* a preview can run
    (``note_tool_outcome``), and ``place_order`` re-validates the
    confirmation against the live cart anyway, so an equal subtotal means
    the user approved exactly this content. Dropping the approval here would
    make the documented flow unplaceable: the model is instructed to show a
    complete preview and to use the confirmation_id "returned by
    preview_order", so it commonly re-previews in the approval turn itself.
    A differing (or unreadable) subtotal demotes to ``awaiting`` and
    requires fresh approval.
    """
    was_approved = conversation.confirmation_state == "approved"
    was_awaiting_extra = conversation.confirmation_state == "awaiting_extra"
    previous_total = conversation.pending_total

    conversation.pending_confirmation_id = str(result.get("confirmation_id") or "") or None
    try:
        # Prefer ``total``; the current preview exposes ``subtotal``.
        conversation.pending_total = float(result.get("total") or result.get("subtotal") or 0)
    except (TypeError, ValueError):
        conversation.pending_total = None
    conversation.pending_requires_extra = bool(result.get("requires_extra_confirmation"))
    conversation.pending_expires_at = _as_utc(result.get("expires_at"))

    same_cart = (
        previous_total is not None
        and conversation.pending_total is not None
        and abs(previous_total - conversation.pending_total) < 0.005
    )
    if was_approved and same_cart:
        conversation.confirmation_state = "approved"  # approved_at unchanged
    elif was_awaiting_extra and same_cart:
        # High-value first approval also survives a same-cart re-preview.
        conversation.confirmation_state = "awaiting_extra"
    else:
        conversation.confirmation_state = "awaiting"
        conversation.approved_at = None


# --- placement gating -------------------------------------------------------

_BLOCKED_MESSAGES = {
    "confirmation_required": (
        "call preview_order, show the user the complete preview and wait for "
        "their explicit approval before placing"
    ),
    "extra_confirmation_required": (
        "the order total needs a second, separate explicit confirmation from "
        "the user for this high-value amount"
    ),
    "confirmation_expired": (
        "the preview confirmation expired; call preview_order again and show "
        "the user a fresh preview"
    ),
    "confirmation_id_mismatch": (
        "the confirmation_id does not match the latest preview; use the id "
        "returned by the most recent preview_order call"
    ),
}

# place_order failures that make the pending confirmation unusable.
_CONFIRMATION_INVALIDATING_ERRORS = frozenset(
    {
        "cart_changed",
        "confirmation_expired",
        "invalid_confirmation",
        "confirmation_already_used",
        "confirmation_rejected",
    }
)


def check_place_allowed(
    conversation: Conversation, arguments: dict[str, Any] | None, now: datetime
) -> str | None:
    """``None`` when ``place_order`` may run; otherwise a stable error code.

    This runs before the MCP call: an unapproved, expired, mismatched or
    cross-conversation confirmation never reaches the commerce backend.
    """
    state = conversation.confirmation_state or "empty"
    if state == "empty" or not conversation.pending_confirmation_id:
        return "confirmation_required"
    if state == "awaiting":
        return "confirmation_required"
    if state == "awaiting_extra":
        return "extra_confirmation_required"
    # state == "approved"
    expires = _as_utc(conversation.pending_expires_at)
    if expires is not None and now >= expires:
        return "confirmation_expired"
    requested = (arguments or {}).get("confirmation_id")
    if not requested or str(requested) != conversation.pending_confirmation_id:
        return "confirmation_id_mismatch"
    return None


def blocked_payload(code: str) -> dict[str, Any]:
    """The error payload handed back to the model instead of a tool call."""
    return {
        "is_error": True,
        "error": code,
        "message": _BLOCKED_MESSAGES.get(code, "the order cannot be placed yet"),
        "status_code": 409,
    }


def note_tool_outcome(
    conversation: Conversation,
    name: str,
    payload: dict[str, Any],
    now: datetime,
) -> None:
    """Update confirmation state from an executed tool's outcome.

    Called after every tool so invalidation is committed even if the turn
    crashes later.
    """
    failed = bool(payload.get("is_error"))
    if name == "preview_order":
        if not failed and isinstance(payload.get("result"), dict):
            record_preview(conversation, payload["result"])
        else:
            # A failed preview means the pending confirmation no longer
            # describes a placeable cart.
            invalidate(conversation)
    elif name == "add_to_cart":
        if not failed:
            invalidate(conversation)
    elif name in ("update_cart_item", "remove_from_cart"):
        if not failed:
            # The cart no longer matches any previewed confirmation.
            invalidate(conversation)
    elif name == "place_order":
        if not failed:
            invalidate(conversation)  # confirmation consumed
        elif payload.get("error") in _CONFIRMATION_INVALIDATING_ERRORS:
            invalidate(conversation)


# --- false-success correction ----------------------------------------------

_PLACED_CLAIM = re.compile(
    r"\b(?:(?:your|the|this|my)\s+)?order\s+"
    r"(?:(?:was|has\s+been|is)\s+)?(?:successfully\s+)?placed\b"
    r"|\bplaced\s+(?:your|the|this)\s+order\b"
    r"|\b(?:your|the)\s+order\s+(?:is\s+)?confirmed\b",
    re.IGNORECASE,
)

_CANCELLED_CLAIM = re.compile(
    r"\b(?:(?:your|the|this)\s+)?order\s+"
    r"(?:(?:was|has\s+been|is)\s+)?(?:successfully\s+)?cancell?ed\b"
    r"|\bcancell?ed\s+(?:your|the)\s+order\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(
    r"\b(?:not|never|no|cannot|can't|couldn'?t|can\s+not|failed|unable|didn'?t|"
    r"wasn'?t|wouldn'?t|haven'?t|hasn'?t|weren'?t|unless|before|beforehand|"
    r"isn'?t|aren'?t)\b",
    re.IGNORECASE,
)

_NEGATION_WINDOW = 70


def _claim_is_negated(text: str, match: re.Match[str]) -> bool:
    window = text[max(0, match.start() - _NEGATION_WINDOW) : match.start()]
    return bool(_NEGATION_RE.search(window))


def _succeeded(trace: list[dict[str, Any]], name: str) -> bool:
    return any(
        entry.get("name") == name and not (entry.get("payload") or {}).get("is_error")
        for entry in trace
    )


def correct_false_success(text: str, trace: list[dict[str, Any]]) -> str:
    """Append a correction when the reply claims an order outcome the tools
    did not actually achieve. A failed ``place_order`` can never be reported
    to the user as a success."""
    if not text:
        return text
    corrections: list[str] = []
    for match in _PLACED_CLAIM.finditer(text):
        if _claim_is_negated(text, match) or _succeeded(trace, "place_order"):
            continue
        corrections.append(
            "Correction: no order was placed — the place_order tool did not succeed."
        )
        break
    for match in _CANCELLED_CLAIM.finditer(text):
        if _claim_is_negated(text, match) or _succeeded(trace, "cancel_order"):
            continue
        corrections.append(
            "Correction: the order was not cancelled — the cancel_order tool "
            "did not succeed."
        )
        break
    if not corrections:
        return text
    return f"{text}\n\n" + "\n".join(corrections)


__all__ = [
    "apply_user_message",
    "blocked_payload",
    "check_place_allowed",
    "classify_message",
    "correct_false_success",
    "invalidate",
    "note_tool_outcome",
    "record_preview",
]
