"""Shared commerce service exceptions."""

from typing import Any


class CommerceError(Exception):
    """Business-rule failure carrying an HTTP status and structured detail.

    The API layer converts these into HTTPException; services never import
    FastAPI.
    """

    def __init__(self, status_code: int, detail: Any):
        self.status_code = status_code
        self.detail = detail
        super().__init__(str(detail))
