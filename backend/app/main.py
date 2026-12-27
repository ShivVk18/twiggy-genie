"""The web app. Run: uv run uvicorn app.main:app --reload"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api import auth, chat, groups, health, me, pages, shop, voice, web
from app.mcp.server import http_app, mcp
from app.services.errors import AppError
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
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(web.router)
app.include_router(me.router)
app.include_router(shop.router)
app.include_router(chat.router)
app.include_router(voice.router)
app.include_router(groups.router)
pages.add_pages(app)
# Last, because a mount at "/" takes every request that no route above it matched.
app.mount("/", http_app())


@app.exception_handler(AppError)
def app_error(_: Request, error: AppError) -> JSONResponse:
    return JSONResponse({"code": error.code, "message": error.message}, status_code=error.status)


@app.exception_handler(RequestValidationError)
def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's default answer repeats the input, which could be a password. This one does not."""
    problems = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    return JSONResponse({"detail": problems}, status_code=422)
