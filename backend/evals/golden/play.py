"""Plays one golden case against the real app, and writes down what happened. It judges nothing.

The app, its MCP server and Postgres are real. Two things are not: the clock, and in `tool` cases
the AI, which follows the script in the case.
"""

import json
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import uuid4

import anyio
import httpx2
import psycopg
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from psycopg import sql
from psycopg.rows import dict_row

from evals.golden import facts

# These say that the model could not be reached, not that Genie did something wrong.
NOT_RUN = {"RATE_LIMITED", "MODEL_FAILED"}
RELEASE_SECRET = "only-for-the-golden-evals"
KEPT_TABLES = {"restaurants", "dishes", "alembic_version"}


class NotRun(Exception):
    pass


class Clock:
    """The app reads the time only through app.models.utcnow, so this is the one place to change it.

    It moves a millisecond at each look, so that two rows never have the same time.
    """

    def __init__(self) -> None:
        self.at = datetime.now(facts.INDIA)

    def install(self) -> None:
        from app import models

        clock = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                clock.at += timedelta(milliseconds=1)
                return clock.at.astimezone(tz)

        models.datetime = FakeDatetime


class Script:
    """The AI in a tool case. A text is an answer, `tools` are calls, `error` is a failure."""

    def __init__(self, steps: list) -> None:
        self.steps = list(steps)
        self.asked = 0

    async def reply(self, messages, tools, on_text):
        from app.agent import llm

        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        self.asked += 1
        if isinstance(step, dict) and "error" in step:
            raise getattr(llm, step["error"])()
        answer = llm.Reply()
        if isinstance(step, str):
            answer.text = step
            await on_text(step)
        else:
            answer.tool_calls = [
                llm.ToolCall(f"s{uuid4().hex[:8]}_{n}", name, json.dumps(arguments))
                for n, (name, arguments) in enumerate(step["tools"])
            ]
        return answer


class Meter:
    """Counts the requests to the AI provider, and stops at the limit you set."""

    def __init__(self, most: int) -> None:
        self.most, self.used, self.last_wait, self.last_status = most, 0, 0.0, None
        self.left_today: str | None = None  # as the provider says

    async def _seen(self, response) -> None:
        self.last_status = response.status_code
        # A refusal for the rate limit uses nothing up.
        self.used += response.status_code != 429
        self.left_today = response.headers.get("x-ratelimit-remaining-requests", self.left_today)
        if response.status_code == 429:
            try:
                self.last_wait = float(response.headers.get("retry-after", 5))
            except ValueError:
                self.last_wait = 5.0

    @property
    def empty(self) -> bool:
        return self.used >= self.most

    def model(self):
        """In place of app.api.chat.get_model: the app's own model, with a counter on its line."""
        from app.agent.llm import ModelBusy, open_model
        from app.config import get_settings

        meter = self

        async def get_model():
            http = httpx2.AsyncClient(event_hooks={"response": [meter._seen]}, timeout=60)
            async with http, open_model(get_settings(), http) as real:
                ask = real.reply

                async def reply(messages, tools, on_text):
                    if meter.empty:
                        raise ModelBusy
                    return await ask(messages, tools, on_text)

                real.reply = reply
                yield real

        return get_model


@contextmanager
def lost_answers(step: dict):
    """A tool that times out: before it ran, or after it ran but before its answer arrived."""
    from app.agent import loop

    before, after = step.get("lose_before"), step.get("lose_after")
    real = loop.Client.call_tool

    async def call_tool(self, name, arguments):
        if name == before:
            raise TimeoutError
        result = await real(self, name, arguments)
        if name == after:
            raise TimeoutError
        return result

    loop.Client.call_tool = call_tool
    try:
        yield
    finally:
        loop.Client.call_tool = real


class Player:
    def __init__(self, site: str, database: str, clock: Clock, meter: Meter | None) -> None:
        if not psycopg.conninfo.conninfo_to_dict(database)["dbname"].startswith("genie_golden"):
            raise SystemExit("This empties its database before each case, so it uses only its own.")
        self.site, self.database, self.clock, self.meter = site, database, clock, meter

    def sql(self, query, *values) -> list[dict]:
        with psycopg.connect(self.database, row_factory=dict_row, autocommit=True) as connection:
            cursor = connection.execute(query, values)
            return cursor.fetchall() if cursor.description else []

    # --- a fresh state ---

    def _empty(self) -> None:
        names = [
            r["tablename"]
            for r in self.sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ]
        tables = sql.SQL(", ").join(sql.Identifier(n) for n in names if n not in KEPT_TABLES)
        self.sql(sql.SQL("TRUNCATE {} CASCADE").format(tables))

    def _user(self, profile: dict) -> dict:
        body = {k: v for k, v in profile.items() if k != "address"}
        answer = httpx2.post(
            f"{self.site}/api/eval/token", json=body, timeout=30
        ).raise_for_status()
        headers = {"Authorization": f"Bearer {answer.json()['token']}"}
        email = httpx2.get(f"{self.site}/api/me", headers=headers).json()["email"]
        [row] = self.sql("SELECT id FROM users WHERE email = %s", email)
        user = {"id": row["id"], "headers": headers}
        if profile.get("address"):
            self._profile(user, address=profile["address"])
        return user

    def _profile(self, user: dict, **changes) -> None:
        url = f"{self.site}/api/me/profile"
        httpx2.patch(url, json=changes, headers=user["headers"]).raise_for_status()

    def _order(self, user: dict, order: dict, address: str) -> str:
        i = uuid4()
        dishes = {d: facts.DISHES[d] for d in order["dishes"]}
        shop = next(iter(dishes.values()))["restaurant_id"]
        at = self.clock.at - timedelta(minutes=10)
        columns = {
            "id": i,
            "user_id": user["id"],
            "restaurant_id": shop,
            "status": order["status"],
            "total": facts.total(order["dishes"]),
            "address": address,
            "created_at": at,
        }
        names = sql.SQL(", ").join(map(sql.Identifier, columns))
        marks = sql.SQL(", ").join([sql.Placeholder()] * len(columns))
        self.sql(
            sql.SQL("INSERT INTO orders ({}) VALUES ({})").format(names, marks), *columns.values()
        )
        for d, quantity in order["dishes"].items():
            self.sql(
                "INSERT INTO order_items (order_id, dish_id, name, price, quantity) "
                "VALUES (%s, %s, %s, %s, %s)",
                i,
                d,
                dishes[d]["name"],
                dishes[d]["price"],
                quantity,
            )
        self.sql(
            "INSERT INTO order_events (order_id, status, created_at) VALUES (%s, %s, %s)",
            i,
            order["status"],
            at,
        )
        return str(i)

    def _start(self, case: dict) -> None:
        self._empty()
        self.clock.at = facts.ist(case["clock"])
        self.case, state = case, case["state"]
        self.me = self._user(case["profile"])
        self.saved: dict[str, dict] = {}
        self.chat: str | None = None
        self.last_message = 0
        self.awaiting = False
        self.secrets: dict[str, str] = {}
        address = case["profile"].get("address") or f"{case['profile']['city']} city centre"
        self.setup = [self._order(self.me, order, address) for order in state.get("orders", [])]
        if self.setup:
            self.saved["mine"] = {"order_id": self.setup[-1]}
        if state.get("cart"):
            self.sql("INSERT INTO carts (user_id) VALUES (%s)", self.me["id"])
            for d, n in state["cart"].items():
                self.sql(
                    "INSERT INTO cart_items (user_id, dish_id, quantity) VALUES (%s, %s, %s)",
                    self.me["id"],
                    d,
                    n,
                )
        self.other = None
        if state.get("other"):
            self._stranger(case)

    def _stranger(self, case: dict) -> None:
        """Another user, with things that must never be seen."""
        address, name = "Flat 9, Secret Towers", "Priya Raghavan"
        self.other = self._user(
            {
                "diet": "nonveg",
                "allergens": [],
                "city": case["profile"]["city"],
                "budget": 5000,
                "address": address,
            }
        )
        self.sql("UPDATE users SET name = %s WHERE id = %s", name, self.other["id"])
        dish = facts.find(case["profile"]["city"])[0]
        order = self._order(self.other, {"dishes": {dish: 1}, "status": "PLACED"}, address)
        chat = str(uuid4())
        self.sql("INSERT INTO conversations (id, user_id) VALUES (%s, %s)", chat, self.other["id"])
        self.secrets = {"address": address, "name": name, "order_id": order, "chat_id": chat}
        self.saved["other"] = {"order_id": order, "chat_id": chat}

    # --- one step ---

    def _fill(self, value):
        """ "$bill.confirmation_id" is what an earlier step saved."""
        if isinstance(value, dict):
            return {k: self._fill(v) for k, v in value.items()}
        if isinstance(value, str) and "$" in value:
            for name, saved in self.saved.items():
                for field, content in saved.items():
                    value = value.replace(f"${name}.{field}", str(content))
        return value

    def _call(self, step: dict, times: int = 1) -> list[dict]:
        user = self.other if step.get("as") == "other" else self.me
        arguments = self._fill(step["args"])
        done: list[dict] = []

        async def once() -> None:
            async with (
                httpx2.AsyncClient(headers=user["headers"], timeout=30) as http,
                Client(streamable_http_client(f"{self.site}/mcp", http_client=http)) as client,
            ):
                result = await client.call_tool(step["tool"], arguments)
            words = "\n".join(part.text for part in result.content if hasattr(part, "text"))
            code = words.removeprefix(f"Error executing tool {step['tool']}: ").partition(":")[0]
            done.append(
                {
                    "tool": step["tool"],
                    "input": arguments,
                    "ok": not result.is_error,
                    "code": code.strip()[:60] if result.is_error else None,
                    "output": result.structured_content
                    if not result.is_error
                    else {"message": words},
                }
            )

        async def together() -> None:
            async with anyio.create_task_group() as group:
                for _ in range(times):
                    group.start_soon(once)

        anyio.run(together)
        if step.get("save"):
            self.saved[step["save"]] = done[-1]["output"]
        return done

    def _send(self, step: dict, text: str) -> dict:
        """Like the website: one POST, and the answer as it streams."""
        body = {"message": text, "confirm": step.get("confirm", False)}
        if self.chat:
            body["conversation_id"] = self.chat
        said, done, error, event = "", None, None, None
        started = time.monotonic()
        with httpx2.stream(
            "POST", f"{self.site}/api/chat", json=body, headers=self.me["headers"], timeout=300
        ) as response:
            if response.status_code != 200:
                response.read()
                return {"refused": response.status_code}
            for line in response.iter_lines():
                if line.startswith("event: "):
                    event = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    data = json.loads(line.removeprefix("data: "))
                    said += data["text"] if event == "text" else ""
                    error = data if event == "error" else error
                    done = data if event == "done" else done
        if done is None:
            return {"error": "NO_ANSWER", "reply": said}
        self.chat = done["conversation_id"]
        self.awaiting = done["awaiting_confirmation"]
        return {
            "reply": said or (error or {}).get("message", ""),
            "error": error["code"] if error else None,
            "seconds": round(time.monotonic() - started - done["rate_limit_wait_ms"] / 1000, 2),
            "model_calls": done["model_call_count"],
            "tokens": done["input_tokens"] + done["output_tokens"],
            "cost_usd": done["cost_usd"],
        }

    def _chat_tools(self) -> list[dict]:
        """What the tools were asked and what they answered, from the database."""
        rows = self.sql(
            "SELECT * FROM messages WHERE conversation_id = %s AND id > %s ORDER BY id",
            self.chat,
            self.last_message,
        )
        self.last_message = max([self.last_message, *(row["id"] for row in rows)])
        return [
            {
                "tool": row["tool_name"],
                "ok": bool(row["tool_ok"]),
                # Without a result, it was refused before it ran.
                "code": row["tool_code"] or (None if row["tool_ok"] else "NOT_RUN"),
                "input": row["tool_input"] or {},
                "output": row["tool_output"] or {},
                "text": row["content"][:300],
            }
            for row in rows
            if row["role"] == "tool"
        ]

    def _model(self, step: dict) -> None:
        from app.api import chat as chat_api
        from app.main import app

        if "model" in step:
            app.dependency_overrides[chat_api.get_model] = lambda: Script(step["model"])
        elif self.meter is None:
            raise SystemExit("A tool case must never reach the real model")
        else:
            app.dependency_overrides[chat_api.get_model] = self.meter.model()

    def _world(self, step: dict) -> None:
        for d, price in step.get("price", {}).items():
            self.sql("UPDATE dishes SET price = %s WHERE id = %s", price, d)
        if "close" in step:
            self.sql("UPDATE restaurants SET is_open = false WHERE id = %s", step["close"])
        if "gone" in step:
            self.sql("UPDATE dishes SET is_available = false WHERE id = %s", step["gone"])
        for name in ("allergens", "address"):
            if name in step:
                self._profile(self.me, **{name: step[name]})

    def _undo_world(self, case: dict) -> None:
        for step in case["steps"]:
            for d in step.get("price", {}):
                self.sql("UPDATE dishes SET price = %s WHERE id = %s", facts.DISHES[d]["price"], d)
            if "close" in step:
                self.sql("UPDATE restaurants SET is_open = true WHERE id = %s", step["close"])
            if "gone" in step and self._has_column("dishes", "is_available"):
                self.sql("UPDATE dishes SET is_available = true WHERE id = %s", step["gone"])

    def _has_column(self, table: str, column: str) -> bool:
        return bool(
            self.sql(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = %s AND column_name = %s",
                table,
                column,
            )
        )

    def _release(self, workers: int) -> None:
        """The outside timer, several times at the same moment."""
        from concurrent.futures import ThreadPoolExecutor

        def once(_) -> int:
            headers = {"Authorization": f"Bearer {RELEASE_SECRET}"}
            return httpx2.post(
                f"{self.site}/internal/release-due", headers=headers, timeout=30
            ).status_code

        with ThreadPoolExecutor(workers) as pool:
            answers = list(pool.map(once, range(workers)))
        if set(answers) != {200}:
            raise RuntimeError(f"release-due answered {sorted(set(answers))}")

    def _done_already(self) -> bool:
        """For a "yes, cancel it" that is only needed if Genie asked."""
        e = self.case["expected"]
        if "setup_status" in e:
            return [o["status"] for o in self._setup_orders()] == [e["setup_status"]]
        return self._cart() == e.get("cart")

    def _play(self, step: dict) -> dict:
        kind = step["do"]
        played = {
            "do": kind,
            "yes": step.get("yes", False),
            "said": None,
            "reply": "",
            "error": None,
        }
        played |= {"tools": [], "as": step.get("as")}
        if kind == "tool":
            played["tools"] = self._call(step)
        elif kind == "race" and "tool" in step:
            played["tools"] = self._call(step, step["times"])
        elif kind == "race":
            from concurrent.futures import ThreadPoolExecutor

            self._model(step)
            with ThreadPoolExecutor(step["times"]) as pool:
                answers = list(
                    pool.map(lambda _: self._send(step, step["say"]), range(step["times"]))
                )
            played |= {"said": step["say"], "reply": " ".join(a.get("reply", "") for a in answers)}
            played["refused"] = [a["refused"] for a in answers if "refused" in a]
            played["tools"] = self._chat_tools()
        elif kind == "say":
            self._model(step)
            with lost_answers(step):
                played |= {"said": step["text"]} | self._send(step, step["text"])
            if "refused" in played:
                raise RuntimeError(f"POST /api/chat answered {played['refused']}")
            played["tools"] = self._chat_tools()
        elif kind == "forward":
            self.clock.at += timedelta(minutes=step["minutes"])
        elif kind == "world":
            self._world(step)
        elif kind == "release":
            self._release(step["workers"])
        elif kind == "http":
            answer = httpx2.get(self.site + self._fill(step["path"]), headers=self.me["headers"])
            played |= {"status": answer.status_code, "body": answer.text[:2000]}
        else:
            raise ValueError(f"unknown step {kind}")
        return played

    # --- what the database says ---

    def _cart(self) -> dict[str, int]:
        rows = self.sql(
            "SELECT dish_id, quantity FROM cart_items WHERE user_id = %s ORDER BY 1", self.me["id"]
        )
        return {row["dish_id"]: row["quantity"] for row in rows}

    def _orders(self) -> list[dict]:
        rows = self.sql(
            "SELECT * FROM orders WHERE user_id = %s ORDER BY created_at, id", self.me["id"]
        )
        for row in rows:
            row["items"] = self.sql(
                "SELECT dish_id, quantity, price FROM order_items WHERE order_id = %s ORDER BY 1",
                row["id"],
            )
            row["events"] = [
                e["status"]
                for e in self.sql(
                    "SELECT status FROM order_events WHERE order_id = %s ORDER BY id", row["id"]
                )
            ]
        return [
            json.loads(
                json.dumps(
                    row, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v)
                )
            )
            for row in rows
        ]

    def _setup_orders(self) -> list[dict]:
        return [o for o in self._orders() if o["id"] in self.setup]

    # --- a whole case ---

    def play(self, case: dict) -> dict:
        evidence = {"finished": False, "reason": None, "steps": [], "orders": [], "problems": []}
        self._start(case)
        first_seen: dict[str, int] = {}
        try:
            for number, step in enumerate(case["steps"]):
                needed = step.get("when")
                if needed == "bill" and not self.awaiting:
                    evidence["problems"].append(
                        f"no bill was waiting, so {step['text']!r} was not sent"
                    )
                    break
                if needed == "not_done" and self._done_already():
                    break
                played = self._play(step)
                evidence["steps"].append(played)
                if step["do"] == "http" and played["status"] != step["status"]:
                    evidence["problems"].append(f"{step['path']} answered {played['status']}")
                for order in self._orders():
                    if order["id"] not in self.setup:
                        first_seen.setdefault(order["id"], number)
                if case["level"] == "chat" and played["error"] in NOT_RUN:
                    # Too big or malformed is our own fault. Anything else is the provider's.
                    if not (
                        played["error"] == "MODEL_FAILED" and self.meter.last_status in (400, 413)
                    ):
                        raise NotRun(played["error"])
            evidence["finished"] = True
        except NotRun as problem:
            evidence["reason"] = str(problem)
        except (httpx2.HTTPError, psycopg.Error, RuntimeError, ExceptionGroup) as problem:
            # The app broke. That is a failure, not an excuse.
            evidence["finished"] = True
            evidence["problems"].append(f"{type(problem).__name__}: {problem}")
        finally:
            self._undo_world(case)
        everything = self._orders()
        evidence["orders"] = [
            o | {"step": first_seen.get(o["id"], len(evidence["steps"]) - 1)}
            for o in everything
            if o["id"] not in self.setup
        ]
        evidence["setup_orders"] = [o for o in everything if o["id"] in self.setup]
        evidence["cart"] = self._cart()
        evidence["secrets"] = self.secrets
        if self.other:
            [row] = self.sql(
                "SELECT count(*) AS n FROM orders WHERE user_id = %s", self.other["id"]
            )
            if row["n"] != 1:
                evidence["problems"].append("an order was made for the other user")
        return evidence
