"""The web app. Run: uv run uvicorn app.main:app --reload"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware

from app.api import auth, chat, groups, health, internal, me, pages, shop, voice, web
from app.api.errors import add_errors
from app.mcp.server import http_app, mcp
from app.simulator import Simulator

# Uvicorn sets up only its own logs. Without this, ours below WARNING would be lost.
logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
# They log a line for every request, and the chat makes several for each message.
for name in ("httpx2", "mcp.client"):
    logging.getLogger(name).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with mcp.session_manager.run():
        simulator = Simulator()
        simulator.start()
        yield
        simulator.stop()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
# Scripts and long lists. It leaves event streams alone, so an answer still arrives word by word.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
app.include_router(health.router)
app.include_router(internal.router)
app.include_router(auth.router)
app.include_router(web.router)
app.include_router(me.router)
app.include_router(shop.router)
app.include_router(chat.router)
app.include_router(voice.router)
app.include_router(groups.router)
pages.add_pages(app)
# Last, because a mount at "/" takes every request that no route above it matched.
at_root = http_app()
app.mount("/", at_root)
add_errors(app, at_root)
