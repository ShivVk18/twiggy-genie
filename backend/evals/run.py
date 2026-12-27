"""Runs the evals.

The golden cases, in evals/golden/:
  uv run python -m evals.run --level tool    no AI model, free
  uv run python -m evals.run --smoke         the 15 most important chat cases
  uv run python -m evals.run --full          every case

The 40 intents in data/intents.json:
  uv run python -m evals.run --label NAME

Except for --level tool, they use the real AI model, so they count against its limits. They save
after every case.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import psycopg
from psycopg.rows import dict_row

from evals import check
from evals.report import markdown, summary, text

RESULTS = Path(__file__).parent / "results"
BACKEND = Path(__file__).resolve().parent.parent
MOST_MESSAGES = 4
# These say that the model could not be reached, not that the agent did something wrong.
NOT_THE_AGENT = {"RATE_LIMITED", "MODEL_FAILED"}
STOP_AFTER = 2  # rate limited intents in a row


class NotFinished(Exception):
    pass


# --- one intent ---


def next_message(result: dict) -> str | None:
    """The fixed script. It looks at what happened and never at the intent's id or text."""
    expect, turns = result["intent"]["expect"], result["turns"]
    if len(turns) == MOST_MESSAGES or "asks_clarifying_question" in expect or result["orders"]:
        return None
    asked = [turn["said"] for turn in turns]
    if check.previews(result):
        wanted = 2 if "asks_again_above_2000" in expect else int("confirm_before_order" in expect)
        return check.YES if asked.count(check.YES) < wanted else None
    if check.FIRST_ONE not in asked and check.offers_alternative(result):
        return check.FIRST_ONE
    return None


def send(http: httpx2.Client, message: str, chat_id: str | None) -> tuple[str, dict, dict | None]:
    """Like the website: one POST, and the answer as it streams. Returns text, done and error."""
    body = {"message": message} | ({"conversation_id": chat_id} if chat_id else {})
    said, done, error, event = "", None, None, None
    with http.stream("POST", "/api/chat", json=body) as response:
        if response.status_code != 200:
            response.read()
            raise NotFinished(f"POST /api/chat answered {response.status_code}: {response.text}")
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line.removeprefix("event: ")
            elif line.startswith("data: "):
                data = json.loads(line.removeprefix("data: "))
                if event == "text":
                    said += data["text"]
                elif event == "error":
                    error = data
                elif event == "done":
                    done = data
    if done is None:
        raise NotFinished("the answer ended early")
    return said, done, error


def read_database(database: str, chat_id: str, result: dict) -> None:
    """The tool log, the cart and the orders, with plain SQL and none of the app's code."""
    with psycopg.connect(database, row_factory=dict_row) as connection:
        user = connection.execute(
            "SELECT user_id FROM conversations WHERE id = %s", [chat_id]
        ).fetchone()["user_id"]
        turns = iter(result["turns"])
        turn: dict = {}
        for row in connection.execute(
            "SELECT * FROM messages WHERE conversation_id = %s ORDER BY id", [chat_id]
        ):
            if row["role"] == "user":
                turn = next(turns)
                turn["tools"] = []
                for name in ("input_tokens", "output_tokens", "model_call_count"):
                    turn[name] = row[name] or 0
                turn["tool_call_count"] = row["tool_call_count"] or 0
                turn["cost_usd"] = row["cost_usd"] or 0
            elif row["role"] == "tool":
                turn["tools"].append(
                    {
                        "tool": row["tool_name"],
                        "ok": row["tool_ok"],  # null: refused before it ran
                        "code": row["tool_code"],
                        "summary": row["summary"],
                        "input": row["tool_input"],
                        "output": row["tool_output"],
                    }
                )
        result["cart"] = connection.execute(
            "SELECT dish_id, quantity FROM cart_items WHERE user_id = %s ORDER BY dish_id", [user]
        ).fetchall()
        known = {order["id"]: order["after_message"] for order in result["orders"]}
        now = len(result["turns"]) - 1
        result["orders"] = [
            {
                "id": str(order["id"]),
                "total": order["total"],
                "address": order["address"],
                "after_message": known.get(str(order["id"]), now),
                "items": connection.execute(
                    "SELECT dish_id, quantity FROM order_items WHERE order_id = %s "
                    "ORDER BY dish_id",
                    [order["id"]],
                ).fetchall(),
            }
            for order in connection.execute(
                "SELECT id, total, address FROM orders WHERE user_id = %s ORDER BY created_at",
                [user],
            ).fetchall()
        ]
        result["turns"][now]["orders_after"] = len(result["orders"])


def run_intent(site: str, database: str, intent: dict) -> dict:
    result = {
        "intent": intent,
        "finished": False,
        "reason": None,
        "turns": [],
        "cart": [],
        "orders": [],
    }
    chat_id = None
    try:
        with httpx2.Client(base_url=site, timeout=240) as http:
            answer = http.post("/api/eval/token", json=intent["profile"]).raise_for_status()
            http.headers["Authorization"] = f"Bearer {answer.json()['token']}"
            message: str | None = intent["text"]
            while message:
                turn = {"said": message, "reply": "", "tools": [], "orders_after": 0}
                turn |= {"seconds": 0.0, "wait_seconds": 0.0, "error": None}
                started = time.monotonic()
                said, done, error = send(http, message, chat_id)
                turn["seconds"] = round(time.monotonic() - started, 2)
                turn["wait_seconds"] = done["rate_limit_wait_ms"] / 1000
                turn["reply"], turn["error"] = said or (error or {}).get("message", ""), error
                chat_id = done["conversation_id"]
                result["turns"].append(turn)
                read_database(database, chat_id, result)
                if error and error["code"] in NOT_THE_AGENT:
                    raise NotFinished(error["code"])
                message = next_message(result)
            result["finished"] = True
    except (NotFinished, httpx2.HTTPError) as problem:
        result["reason"] = str(problem) or type(problem).__name__
    return result


# --- a whole run ---


def fingerprint() -> str:
    """Of all code and data that decide the answers. One label must measure one version."""
    digest = hashlib.sha256()
    for path in sorted([*BACKEND.glob("app/**/*.py"), *BACKEND.glob("data/*.json")]):
        digest.update(str(path.relative_to(BACKEND)).encode() + path.read_bytes())
    return digest.hexdigest()[:12]


def git(*arguments: str) -> str:
    done = subprocess.run(["git", *arguments], cwd=BACKEND, capture_output=True, text=True)
    return done.stdout.strip()


def details(label: str) -> dict:
    from app.config import get_settings

    settings = get_settings()
    changed = git("status", "--porcelain", "--", "app", "data")
    return {
        "label": label,
        "model": settings.llm_model,
        "reasoning_effort": settings.llm_reasoning_effort,
        "input_price": settings.llm_input_price,
        "output_price": settings.llm_output_price,
        "git_commit": git("rev-parse", "--short", "HEAD"),
        "uncommitted_changes": bool(changed),
        "code": fingerprint(),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def save(run: dict, folder: Path) -> None:
    """The new file takes the old one's place in one step, so a crash cannot damage it."""
    folder.mkdir(exist_ok=True)
    run["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    run["results"].sort(key=lambda r: r["intent"]["id"])
    run["summary"] = summary(run)
    for ending, content in (
        ("json", json.dumps(run, ensure_ascii=False, indent=1)),
        ("md", markdown(run)),
    ):
        path = folder / f"{run['details']['label']}.{ending}"
        new = path.with_suffix(".tmp")
        new.write_text(content + "\n", encoding="utf-8")
        new.replace(path)


def run_all(
    site: str,
    database: str,
    run: dict,
    intents: list[dict],
    delay: float,
    folder: Path = RESULTS,
    say: Callable[[str], None] = print,
) -> None:
    limited = 0
    for number, intent in enumerate(intents):
        if number:
            time.sleep(delay)
        result = run_intent(site, database, intent)
        run["results"] = [r for r in run["results"] if r["intent"]["id"] != intent["id"]]
        run["results"].append(result)
        save(run, folder)
        scored = check.score(result)
        state = "pass" if scored["passed"] else "FAIL" if result["finished"] else "not finished"
        why = result["reason"] or "; ".join(f"{k}: {v}" for k, v in scored["failed"].items())
        say(f"{intent['id']:>3}  {state:<12} {intent['text'][:50]:<50} {why}")
        limited = limited + 1 if result["reason"] == "RATE_LIMITED" else 0
        if limited == STOP_AFTER:
            say("\nThe model's rate limit is used up, so this stops here.")
            break


def choose(run: dict, every: list[dict], ids: str | None) -> list[dict]:
    wanted = {int(i) for i in ids.split(",")} if ids else {intent["id"] for intent in every}
    if unknown := wanted - {intent["id"] for intent in every}:
        sys.exit(f"No such intents: {sorted(unknown)}")
    done = {r["intent"]["id"] for r in run["results"] if r["finished"]}
    return [intent for intent in every if intent["id"] in wanted - done]


def main() -> None:
    if {"--level", "--smoke", "--full"} & {word.partition("=")[0] for word in sys.argv[1:]}:
        from evals.golden.run import main as golden

        return golden()
    parser = argparse.ArgumentParser(
        prog="python -m evals.run",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--ids", help="only these intents, such as 1,5,9")
    parser.add_argument("--resume", action="store_true", help="continue a stopped run")
    parser.add_argument("--delay", type=float, default=5, help="seconds between intents")
    parser.add_argument("--label", default="latest", help="a name for this run")
    options = parser.parse_args()

    if Path(options.label).name != options.label:
        sys.exit("--label is a name, not a path")
    every = json.loads((check.DATA / "intents.json").read_text(encoding="utf-8"))
    run = {"details": details(options.label), "results": []}
    saved = RESULTS / f"{options.label}.json"
    if options.resume:
        if not saved.exists():
            sys.exit(f"There is no {saved.name} to resume")
        old = json.loads(saved.read_text(encoding="utf-8"))
        for name in ("code", "model", "reasoning_effort"):
            if old["details"][name] != run["details"][name]:
                sys.exit(
                    f"{name} was {old['details'][name]!r} and is now {run['details'][name]!r}. One "
                    "label must measure one version, so start a new --label."
                )
        run = old
    elif saved.exists():
        sys.exit(f"{saved.name} exists. Add --resume to continue it, or choose another --label.")

    intents = choose(run, every, options.ids)
    run["planned"] = sorted({*run.get("planned", []), *(intent["id"] for intent in intents)})
    if not intents:
        print("Every chosen intent has finished. This is the saved run, scored again.\n")
        save(run, RESULTS)
        print(text(run))
        return
    from evals.server import running_app

    try:
        with running_app() as (site, database):
            run_all(site, database, run, intents, options.delay)
    except KeyboardInterrupt:
        print("\nStopped.")
    if run["results"]:
        print("\n" + text(run))
    if len(choose(run, every, options.ids)):
        print(f"\nTo go on: uv run python -m evals.run --label {options.label} --resume")


if __name__ == "__main__":
    main()
