"""Agent-layer errors carrying a machine-readable code and HTTP status.

Mirrors ``CommerceError``: the API layer converts these into HTTP responses;
nothing here ever exposes API keys, stack traces or SQL.
"""


class AgentError(Exception):
    """A failure the chat API can report with a stable error code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")
