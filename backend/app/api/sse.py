"""Server-Sent Events: a response that sends events while work is still going on."""

import json
from collections.abc import Awaitable, Callable

import anyio
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

PING_SECONDS = 15

Emit = Callable[[str, dict], Awaitable[None]]


class EventStream(Response):
    """Runs `work`, which sends events through the function it is given.

    When the client disconnects, the work is cancelled where it waits.
    """

    media_type = "text/event-stream"

    # FastAPI reads the default of status_code from here to build /openapi.json, for /docs.
    def __init__(
        self,
        work: Callable[[Emit], Awaitable[None]],
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", **(headers or {})},
        )
        del self.headers["content-length"]
        self._work = work

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers}
        )

        async def write(text: str) -> None:
            await send({"type": "http.response.body", "body": text.encode(), "more_body": True})

        async def emit(event: str, data: dict) -> None:
            await write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n")

        async def ping() -> None:
            # A comment, which clients ignore. Some proxies close a connection that is silent.
            while True:
                await anyio.sleep(PING_SECONDS)
                await write(": ping\n\n")

        async def stop_on_disconnect() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass
            group.cancel_scope.cancel()

        async with anyio.create_task_group() as group:
            group.start_soon(stop_on_disconnect)
            group.start_soon(ping)
            await self._work(emit)
            group.cancel_scope.cancel()
        await send({"type": "http.response.body", "body": b""})
