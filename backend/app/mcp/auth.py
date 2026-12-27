"""Bearer-token gate for the MCP endpoint.

The MCP sub-application is mounted into the FastAPI app, so FastAPI
dependencies (``get_current_user``) never run for it. This pure-ASGI
middleware fills that gap: every HTTP request aimed at ``/mcp`` must carry a
valid ``Authorization: Bearer`` header, validated with the *same*
authentication service the REST API uses, before the request reaches the MCP
transport.

Identity never comes from a tool argument, from a query string or from a
module-level variable: the token is read from the current request's own
headers and resolved against the database for that request only.
"""

from __future__ import annotations

import asyncio
import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import db as db_module
from app.services import auth as auth_service

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"

_AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}

# The same failures the REST API reports, with stable machine-readable codes.
AUTH_ERROR_CODES = {
    "missing bearer token": "missing_bearer_token",
    "invalid token": "invalid_token",
    "token has been revoked": "token_revoked",
    "token has expired": "token_expired",
}


def _is_mcp_path(path: str) -> bool:
    """``/mcp`` and anything below it — never a REST route."""
    return path == MCP_PATH or path.startswith(f"{MCP_PATH}/")


def extract_bearer(headers: list[tuple[bytes, bytes]]) -> str | None:
    """The raw token from an ASGI ``Authorization: Bearer`` header, if any."""
    for name, value in headers:
        if name.lower() != b"authorization":
            continue
        scheme, _, raw = value.decode("latin-1").partition(" ")
        if scheme.lower() != "bearer":
            return None
        token = raw.strip()
        return token or None
    return None


async def validate_token(raw: str) -> None:
    """Raise ``auth_service.AuthError`` unless the token authenticates a user.

    Runs the synchronous database lookup off the event loop; each call opens
    and closes its own session, so concurrent requests never share one.
    """

    def _check() -> None:
        db = db_module.SessionLocal()
        try:
            auth_service.authenticate(db, raw)
        finally:
            db.close()

    await asyncio.to_thread(_check)


async def _reject(
    scope: Scope,
    receive: Receive,
    send: Send,
    *,
    status_code: int,
    error: str,
    message: str,
) -> None:
    """RFC 6750 style failure response (401 carries ``WWW-Authenticate``)."""
    headers = _AUTH_HEADERS if status_code == 401 else None
    await JSONResponse(
        {"error": error, "message": message, "status_code": status_code},
        status_code=status_code,
        headers=headers,
    )(scope, receive, send)


class BearerAuthMiddleware:
    """Reject unauthenticated requests to ``/mcp`` before they reach MCP."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _is_mcp_path(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        raw = extract_bearer(list(scope.get("headers") or []))
        if raw is None:
            await _reject(
                scope,
                receive,
                send,
                status_code=401,
                error="missing_bearer_token",
                message="missing bearer token",
            )
            return

        try:
            await validate_token(raw)
        except auth_service.AuthError as exc:
            await _reject(
                scope,
                receive,
                send,
                status_code=exc.status_code,
                error=AUTH_ERROR_CODES.get(exc.detail, "unauthorized"),
                message=exc.detail,
            )
            return
        except Exception:
            # Never leak database or authentication internals to the client.
            logger.exception("MCP bearer token validation failed")
            await _reject(
                scope,
                receive,
                send,
                status_code=500,
                error="internal_error",
                message="authentication failed",
            )
            return

        await self.app(scope, receive, send)
