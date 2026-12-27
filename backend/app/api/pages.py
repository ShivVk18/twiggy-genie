"""The website: the files that `npm run build` makes in frontend/dist."""

import logging

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.types import Receive, Scope, Send

from app.api.errors import Refused
from app.config import BACKEND_DIR

logger = logging.getLogger(__name__)

DIST = BACKEND_DIR.parent / "frontend" / "dist"
LANDING = {"/": "index.html"}
APP = dict.fromkeys(
    ("/home", "/chat", "/login", "/orders", "/profile", "/group", "/connect"), "app.html"
)
FILES = {"/mascot.png": "mascot.png", "/favicon.svg": "favicon.svg"}

PAGE_HEADERS = {
    # A page names its scripts, so an old copy of it would ask for files that are gone.
    "Cache-Control": "no-cache",
    # If text ever did become HTML by mistake, the browser still would not run it.
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


class Assets(StaticFiles):
    """Each name has a hash of the content in it, so a browser may keep the file for good."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_and_keep(message: dict) -> None:
            if message["type"] == "http.response.start" and message["status"] in {200, 304}:
                kept = (b"cache-control", b"public, max-age=31536000, immutable")
                message["headers"] = [*message["headers"], kept]
            await send(message)

        await super().__call__(scope, receive, send_and_keep)


def _serve(name: str, headers: dict[str, str]):
    def page() -> FileResponse:
        file = DIST / name
        if not file.is_file():
            logger.error("The website is not built. In frontend/: npm run build")
            raise Refused(
                503,
                "WEBSITE_UNAVAILABLE",
                "The website is not available right now. Please try again later",
            )
        return FileResponse(file, headers=headers)

    return page


def add_pages(app: FastAPI) -> None:
    """One route for each page, not a mount at "/", which would take the requests for /mcp."""
    router = APIRouter(include_in_schema=False)
    for path, name in (LANDING | APP).items():
        router.add_api_route(path, _serve(name, PAGE_HEADERS), methods=["GET", "HEAD"])
    for path, name in FILES.items():
        router.add_api_route(
            path, _serve(name, {"Cache-Control": "public, max-age=3600"}), methods=["GET", "HEAD"]
        )
    app.include_router(router)
    app.mount("/assets", Assets(directory=DIST / "assets", check_dir=False))
