"""FastAPI application entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, cart, chat, health, orders, profile, restaurants
from app.core.config import settings
from app.core.db import engine
from app.core.migrations import run_migrations
from app.mcp.server import build_mcp_app, mcp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# Mounted last (Mount("/") matches every path) and rebuilt by the lifespan
# below, which owns the MCP session manager's lifecycle.
mcp_gateway = build_mcp_app()


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Apply schema migrations, then run the MCP session manager.

    A mounted sub-application's own lifespan never executes, so the host owns
    ``mcp.session_manager.run()`` — without it the first request to ``/mcp``
    fails with "Task group is not initialized". The manager may only be
    started once and is tied to this event loop, hence the rebuild.
    """
    mcp_gateway.rebuild()
    if settings.auto_create_tables:
        run_migrations(engine)
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API",
    description="Commerce API and MCP server for Twiggy Genie.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(chat.router)

# Mount last: Mount("/") matches every path, so nothing registered after it
# would ever be reached. The lifespan above rebuilds and runs its manager.
app.mount("/", mcp_gateway)
