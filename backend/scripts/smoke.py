"""Checks a running site from the outside: uv run python -m scripts.smoke --url https://MY-DOMAIN

It uses no AI model. Each run leaves three test users and one order of ₹343 behind.
"""

import argparse
import re
import sys
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
PROFILE = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
DAIRY_DISH = "D0153"


def need(truth: object, problem: object) -> None:
    if not truth:
        raise AssertionError(problem)


class Smoke:
    def __init__(self, url: str) -> None:
        self.url = url
        self.http = httpx2.AsyncClient(base_url=url, timeout=30)
        self.failed = 0
        self.token = ""
        self.confirmation = ""
        self.order_id = ""

    async def check(self, name: str, step: Callable) -> None:
        try:
            await step()
            problem = None
        except Exception as error:  # one broken line must not hide the others
            while isinstance(error, ExceptionGroup):
                error = error.exceptions[0]
            problem = f"{type(error).__name__}: {error}".removeprefix("AssertionError: ")
        self.failed += problem is not None
        print(f"{'FAIL' if problem else 'PASS'}  {name}{f'  ({problem})' if problem else ''}")

    async def new_token(self, **profile) -> str:
        answer = await self.http.post("/api/eval/token", json=PROFILE | profile)
        need(answer.status_code == 200, f"{answer.status_code}: {answer.text[:200]}")
        return answer.json()["token"]

    @asynccontextmanager
    async def mcp(self, token: str):
        headers = {"Authorization": f"Bearer {token}"}
        async with (
            httpx2.AsyncClient(headers=headers, timeout=30) as http,
            Client(streamable_http_client(f"{self.url}/mcp", http_client=http)) as client,
        ):
            yield client

    async def call(self, tool: str, token: str = "", **arguments) -> tuple[bool, dict | str]:
        async with self.mcp(token or self.token) as client:
            result = await client.call_tool(tool, arguments)
        words = " ".join(part.text for part in result.content)
        return not result.is_error, words if result.is_error else result.structured_content

    async def works(self, tool: str, **arguments) -> dict:
        worked, answer = await self.call(tool, **arguments)
        need(worked, answer)
        return answer

    # --- the checks, in the order they run ---

    async def health(self) -> None:
        answer = await self.http.get("/health")
        need(answer.status_code == 200 and answer.json() == {"status": "ok"}, answer.text[:200])

    async def page(self, path: str) -> None:
        answer = await self.http.get(path)
        need(answer.status_code == 200, f"{answer.status_code}: {answer.text[:200]}")
        scripts = re.findall(r'src="(/assets/[^"]+\.js)"', answer.text)
        need(scripts, "the page names no script")
        script = await self.http.get(scripts[0])
        need(script.status_code == 200, f"{scripts[0]} answered {script.status_code}")

    async def eval_token(self) -> None:
        self.token = await self.new_token()
        need(self.token.startswith("twg_"), "this is not one of our tokens")

    async def mcp_needs_a_token(self) -> None:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        accept = {"Accept": "application/json, text/event-stream"}
        answer = await self.http.post("/mcp", json=body, headers=accept)
        need(answer.status_code == 401, f"it answered {answer.status_code}, not 401")

    async def tools(self) -> None:
        async with self.mcp(self.token) as client:
            found = {tool.name for tool in (await client.list_tools()).tools}
        need(TOOLS <= found, f"missing: {sorted(TOOLS - found)}")

    async def search(self) -> None:
        found = await self.works("search_restaurants", query="dosa")
        need(found["restaurants"], "nothing found for dosa")

    async def add(self) -> None:
        cart = await self.works("add_to_cart", dish_id="D0001")
        need([item["dish_id"] for item in cart["items"]] == ["D0001"], cart)

    async def preview(self) -> None:
        bill = await self.works("preview_order")
        need(bill["total"] == 343, f"the total is {bill['total']}, not 343")
        self.confirmation = bill["confirmation_id"]

    async def invented_confirmation(self) -> None:
        worked, answer = await self.call("place_order", confirmation_id="cnf_invented")
        need(not worked and "INVALID_CONFIRMATION" in answer, answer)

    async def place(self) -> None:
        order = await self.works("place_order", confirmation_id=self.confirmation)
        need(order["placed"] is True, order)
        self.order_id = order["order_id"]

    async def track(self) -> None:
        order = await self.works("track_order", order_id=self.order_id)
        need(order["status"] in {"PLACED", "ACCEPTED"}, order)

    async def stream(self) -> None:
        """The order takes 80 seconds, so an answer within 10 was not held back by a proxy."""
        headers = {"Authorization": f"Bearer {self.token}"}
        started = time.monotonic()
        path = f"/api/orders/{self.order_id}/events"
        async with self.http.stream("GET", path, headers=headers) as answer:
            need(answer.status_code == 200, f"it answered {answer.status_code}")
            async for line in answer.aiter_lines():
                if line.startswith("event: status"):
                    break
            else:
                need(False, "no event came")
        waited = time.monotonic() - started
        need(waited < 10, f"the first event took {waited:.0f} seconds, so a proxy holds them back")

    async def simulator(self) -> None:
        with anyio.move_on_after(40):
            while (await self.works("track_order", order_id=self.order_id))["status"] == "PLACED":
                await anyio.sleep(2)
            return
        need(False, "still PLACED after 40 seconds")

    async def blocked_allergen(self) -> None:
        token = await self.new_token(allergens=["dairy"])
        worked, answer = await self.call("add_to_cart", token, dish_id=DAIRY_DISH)
        need(not worked and "ALLERGEN_BLOCKED" in answer, answer)

    async def other_peoples_order(self) -> None:
        token = await self.new_token()
        worked, answer = await self.call("track_order", token, order_id=self.order_id)
        need(not worked and "ORDER_NOT_FOUND" in answer, answer)

    async def login_limit(self) -> None:
        """5 wrong passwords are allowed. Pretending to be another computer must not give more."""
        body = {"email": f"smoke-{uuid4()}@example.com", "password": "wrong-password"}
        seen = []
        for number in range(6):
            fake = {"X-Forwarded-For": f"203.0.113.{number}"}
            answer = await self.http.post("/api/auth/login", json=body, headers=fake)
            seen.append(answer.status_code)
        need(seen[-1] == 429, f"the answers were {seen}, and the last should be 429")

    async def run(self) -> int:
        async with self.http:
            await self.check("/health", self.health)
            await self.check("the website loads", lambda: self.page("/"))
            await self.check("/chat loads", lambda: self.page("/chat"))
            await self.check("a test token", self.eval_token)
            await self.check("/mcp without a token gives 401", self.mcp_needs_a_token)
            await self.check("all 8 tools are there", self.tools)
            await self.check("search", self.search)
            await self.check("add D0001", self.add)
            await self.check("preview", self.preview)
            await self.check("an invented confirmation id is refused", self.invented_confirmation)
            await self.check("place", self.place)
            await self.check("track", self.track)
            await self.check("streaming is not held back", self.stream)
            await self.check("the order moves on by itself", self.simulator)
            await self.check("a blocked allergen", self.blocked_allergen)
            await self.check("another user cannot see the order", self.other_peoples_order)
            await self.check("a fake IP does not avoid the login limit", self.login_limit)
        return self.failed


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m scripts.smoke", description=__doc__)
    parser.add_argument("--url", required=True, help="such as https://MY-DOMAIN")
    url = parser.parse_args().url.rstrip("/")
    failed = anyio.run(Smoke(url).run)
    print(f"\n{f'{failed} FAILED' if failed else 'All passed'} on {url}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
