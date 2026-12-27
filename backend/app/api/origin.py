"""Did this request come from a page of our own website?"""

from urllib.parse import urlsplit

from fastapi import Request

from app.api.errors import Refused
from app.config import get_settings


def _is_ours(origin: str) -> bool:
    settings = get_settings()
    given = urlsplit(origin)
    for url in (settings.public_url, settings.website_url):
        ours = urlsplit(str(url or ""))
        if ours.netloc and (given.scheme, given.netloc) == (ours.scheme, ours.netloc):
            return True
    # On a developer's computer the port varies, such as 5173 for the Vite server.
    return settings.is_local and given.hostname in {"localhost", "127.0.0.1"}


def require_our_origin(request: Request) -> None:
    """Browsers put the page's site in Origin, and no page can fake it. Missing is refused too."""
    if not _is_ours(request.headers.get("origin", "")):
        raise Refused(403, "WRONG_ORIGIN", "This request did not come from our website")
