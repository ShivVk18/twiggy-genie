"""The golden runner. Use it through evals.run: --level tool, --smoke or --full."""

import argparse
import hashlib
import json
import logging
import os
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from evals.golden import metrics
from evals.golden.build import load
from evals.golden.validate import problems

# Each line at once, also into a file: a run can take hours.
print_now = partial(print, flush=True)
RESULTS = Path(__file__).resolve().parents[1] / "results"
BACKEND = Path(__file__).resolve().parents[2]
# The free plan of Groq allows 100 requests a day. This leaves a few for you.
MOST_CALLS = 90
TRIES_AFTER_LIMIT = 3
LONGEST_WAIT = 300  # seconds. A longer one is the limit for the day


def _hash(*patterns: str) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for pattern in patterns for p in BACKEND.glob(pattern)):
        digest.update(str(path.relative_to(BACKEND)).encode() + path.read_bytes())
    return digest.hexdigest()[:12]


def details(label: str, uses_model: bool) -> dict:
    from app.config import get_settings
    from evals.run import git

    settings = get_settings()
    return {
        "label": label,
        "model": settings.llm_model if uses_model else "none (scripted)",
        "reasoning_effort": settings.llm_reasoning_effort if uses_model else "",
        # Everything the model reads that we wrote: the prompt, and the tools' descriptions.
        "prompt_version": _hash("app/agent/prompt.py", "app/agent/tools.py", "app/mcp/server.py"),
        "commit": git("rev-parse", "--short", "HEAD"),
        "uncommitted_changes": bool(git("status", "--porcelain", "--", "app", "data")),
        "code": _hash("app/**/*.py", "data/*.json"),
        "dataset": _hash("evals/golden/*.jsonl"),
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def save(run: dict, folder: Path = RESULTS) -> None:
    """The new file takes the old one's place in one step, so a crash cannot damage it."""
    folder.mkdir(exist_ok=True)
    run["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    path = folder / f"golden-{run['details']['label']}.json"
    new = path.with_suffix(".tmp")
    new.write_text(json.dumps(run, ensure_ascii=False) + "\n", encoding="utf-8")
    new.replace(path)


def result_of(run: dict, case: dict, wanted: int) -> dict:
    for result in run["results"]:
        if result["case"]["id"] == case["id"]:
            result["case"] = case
            return result
    stamp = {k: run["details"][k] for k in ("model", "prompt_version", "commit")}
    result = {"case": case, "wanted": wanted, "tries": [], **stamp}
    run["results"].append(result)
    return result


def missing(result: dict) -> int:
    return result["wanted"] - sum(e["finished"] for e in result["tries"])


def one_try(player, case: dict, meter, say, wait) -> tuple[dict, bool]:
    """Play once, and again after a short rate limit. Returns the evidence, and whether to go on."""
    for attempt in range(TRIES_AFTER_LIMIT):
        if meter:
            meter.last_wait = 0.0
        evidence = player.play(case)
        if evidence["finished"]:
            return evidence, True
        if meter.empty:
            say(f"      The limit of {meter.most} model calls for this run is reached.")
            return evidence, False
        if evidence["reason"] == "RATE_LIMITED" and meter.last_wait > LONGEST_WAIT:
            say(f"      The provider asks to wait {meter.last_wait / 60:.0f} minutes. Stopping.")
            return evidence, False
        if attempt + 1 < TRIES_AFTER_LIMIT:
            seconds = meter.last_wait or 20
            say(f"      {evidence['reason']}: waiting {seconds:.0f} s, then this case starts again")
            wait(seconds)
    return evidence, evidence["reason"] != "RATE_LIMITED"


def run_cases(
    player,
    run: dict,
    cases: list[dict],
    wanted,
    meter,
    folder=RESULTS,
    say=print_now,
    wait=time.sleep,
) -> None:
    for case in cases:
        result = result_of(run, case, wanted(case))
        # A case that was cut off before starts again from nothing.
        result["tries"] = [e for e in result["tries"] if e["finished"]]
        go_on = True
        while go_on and missing(result) > 0:
            evidence, go_on = one_try(player, case, meter, say, wait)
            result["tries"].append(evidence)
            save(run, folder)
            if not evidence["finished"]:
                break
        [row] = metrics.rows({"results": [result]})
        state = {True: "pass", False: "FAIL", None: "not run"}[row["passed"]]
        words = " → ".join(case["messages"])
        tries = f" x{len(result['tries'])}" if result["wanted"] > 1 else ""
        say(
            f"{case['id']}  {state:<7}{tries} {words[:58]:<58} "
            f"{'; '.join(metrics.why(row))[:220]}".rstrip()
        )
        if not go_on:
            say("\nStopped early. The rest is not run, which is neither a pass nor a fail.")
            return


@contextmanager
def player_for(meter):
    """The app with a new database of its own, which is removed at the end."""
    from evals import server
    from evals.golden.play import RELEASE_SECRET, Clock, Player

    name = f"genie_golden_{os.getpid()}"
    # Orders move on only when a case says so.
    os.environ["SIM_STEP_SECONDS"] = "100000000"
    os.environ["RELEASE_SECRET"] = RELEASE_SECRET
    url = server.eval_database(name)
    server.drop(url)
    clock = Clock()
    try:
        with server.running_app(name) as (site, database):
            for noisy in ("app", "mcp"):
                logging.getLogger(noisy).setLevel(logging.CRITICAL)
            clock.install()
            yield Player(site, database, clock, meter)
    finally:
        from app.db import engine

        engine.dispose()
        server.drop(url)


def show(run: dict, say=print_now) -> dict:
    s = metrics.summary(run)
    d = run["details"]
    say(f"\n=== golden: {d['label']} ===")
    say(
        f"model {d['model']}, prompt {d['prompt_version']}, commit {d['commit']}"
        + (" + changes" if d["uncommitted_changes"] else "")
    )
    say("\nMust be exactly 0, and quality:")
    for title, result, mark, verdict in metrics.metric_lines(s):
        say(f"  {title:<34} {result:>16}   {mark:>6}   {verdict}")
    say("\nGroups:")
    for group, value in s["groups"].items():
        say(f"  {group:<22} {metrics.shown(value)}")
    for title, value in metrics.speed_lines(s):
        say(f"\n{title}: {value}")
    if s["not_run"]:
        say(f"\nNot run: {len(s['not_run'])} of {s['planned']}: {', '.join(s['not_run'])}")
    if s["performing"]:
        # Any other run leaves most cases out, so it cannot say more than this.
        whole = d["label"] == "full"
        say("\nPERFORMING" if whole else "\nEVERY PASS MARK MET, for these cases only")
    else:
        say("\nNOT PERFORMING")
    return s


def choose(every: list[dict], options) -> list[dict]:
    if options.smoke:
        cases = [c for c in every if c["smoke"]]
    elif options.full:
        cases = every
    else:
        cases = [c for c in every if c["level"] == options.level]
    if options.ids:
        ids = set(options.ids.split(","))
        if unknown := ids - {c["id"] for c in cases}:
            sys.exit(f"Not in this run: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c["id"] in ids]
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.run")
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument("--level", choices=["tool", "chat"], help="tool: no AI model, free")
    kind.add_argument("--smoke", action="store_true", help="the 15 most important chat cases")
    kind.add_argument("--full", action="store_true", help="all cases, the risky chats 3 times")
    parser.add_argument("--resume", action="store_true", help="go on with a stopped run")
    parser.add_argument("--max-calls", type=int, default=MOST_CALLS, help="model calls in this run")
    parser.add_argument("--ids", help="only these, such as N09,S07")
    parser.add_argument("--label", help="a name for the result. The kind of run if left out")
    options = parser.parse_args()

    every = load()
    if found := problems(every):
        sys.exit("The dataset is not valid:\n" + "\n".join(found))
    label = options.label or options.level or ("smoke" if options.smoke else "full")
    if Path(label).name != label:
        sys.exit("--label is a name, not a path")
    cases = choose(every, options)
    chats = any(c["level"] == "chat" for c in cases)
    run = {"details": details(label, chats), "planned": [c["id"] for c in cases], "results": []}
    path = RESULTS / f"golden-{label}.json"
    if options.resume:
        if not path.exists():
            sys.exit(f"There is no {path.name} to resume")
        old = json.loads(path.read_text(encoding="utf-8"))
        for name in ("code", "model", "reasoning_effort", "dataset"):
            if old["details"][name] != run["details"][name]:
                sys.exit(
                    f"{name} has changed since that run began. One run must "
                    "measure one version, so start a new --label."
                )
        old["planned"] = sorted({*old["planned"], *run["planned"]})
        run = old
    elif path.exists() and chats:
        sys.exit(f"{path.name} exists, and it cost model calls. Add --resume, or another --label.")

    def wanted(case: dict) -> int:
        return case["repeat"] if options.full or options.level == "chat" else 1

    left = [
        c
        for c in cases
        if missing(
            result_of({"results": run["results"][:], "details": run["details"]}, c, wanted(c))
        )
        > 0
    ]
    if left:
        from evals.golden.play import Meter

        meter = Meter(options.max_calls) if chats else None
        with player_for(meter) as player:
            try:
                run_cases(player, run, left, wanted, meter)
            except KeyboardInterrupt:
                print("\nStopped. Everything finished so far is saved.")
        if meter:
            print(f"\nModel calls in this run: {meter.used} of {options.max_calls}")
            if meter.left_today is not None:
                print(f"The provider says that {meter.left_today} calls are left for today")
    save(run)
    s = show(run)
    from evals.golden.report import write

    write()
    if s["not_run"]:
        again = (
            "--smoke" if options.smoke else "--full" if options.full else f"--level {options.level}"
        )
        print(f"\nTo go on: uv run python -m evals.run {again} --label {label} --resume")
    sys.exit(0 if s["performing"] else 1)
