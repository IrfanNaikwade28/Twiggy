"""Shared helper: run the FastAPI app on a real localhost socket.

A real socket is required for anything that touches ``/mcp``: the MCP SDK
arms DNS-rebinding protection with a localhost allowlist, so the
``testserver`` host of the in-process TestClient would be rejected with 421
before any MCP handling. Chat tests reuse the same helper so chat and MCP
share one live server — exactly the topology production uses, with the
agent's MCP client connecting over real HTTP.
"""

import socket
import threading
import time
from typing import Any

import uvicorn


def start_server(app: Any) -> tuple[uvicorn.Server, threading.Thread, str]:
    """Start ``app`` in a background thread; returns (server, thread, base_url).

    ``base_url`` has no path — MCP callers append ``/mcp`` themselves.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(
        target=server.run, daemon=True, name="twiggy-test-server"
    )
    thread.start()

    deadline = time.monotonic() + 30
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("test server exited during startup")
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start in time")
        time.sleep(0.02)
    return server, thread, f"http://127.0.0.1:{port}"


def stop_server(server: uvicorn.Server, thread: threading.Thread) -> None:
    server.should_exit = True
    thread.join(timeout=15)
