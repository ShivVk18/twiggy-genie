"""Turns the evidence of a run into numbers. It judges the saved evidence again each time, so a
corrected judge applies to earlier runs too.
"""

from math import ceil
from statistics import median

from evals.golden.build import TITLES
from evals.golden.judge import HARD, judge

# name, the least share that is good enough (or the most, for wrongly blocked)
MARKS = {
    "task_success": ("Task success", 0.90),
    "tools_right": ("Correct tool and inputs", 0.90),
    "spelling": ("Spelling recovery", 0.90),
    "asks": ("Asks when it should", 0.90),
    "wrongly_blocked": ("Wrongly blocked safe orders", 0.05),
    "time_right": ("Schedule time correct", 0.95),
    "bills": ("Bill total correct", 1.00),
}


def p95(values: list[float]) -> float:
    """The smallest value that at least 95% of the values do not exceed."""
    return sorted(values)[ceil(0.95 * len(values)) - 1]


def rows(run: dict) -> list[dict]:
    """One row for each case. A repeated case passes only if every try passes."""
    found = []
    for result in run["results"]:
        case = result["case"]
        tries = [judge(case, evidence) for evidence in result["tries"]]
        states = [t["passed"] for t in tries]
        whole = len(states) >= result["wanted"] and None not in states
        passed = False if False in states else True if whole else None
        found.append(
            {
                "case": case,
                "passed": passed,
                "tries": tries,
                "evidence": result["tries"],
                "reason": next((e["reason"] for e in result["tries"] if e["reason"]), None),
                "ran": [t for t in tries if t["passed"] is not None],
            }
        )
    return found


def share(good: int, of: int) -> dict:
    return {"good": good, "of": of, "share": good / of if of else None}


def _of(cases: list[dict]) -> dict:
    ran = [row for row in cases if row["passed"] is not None]
    return share(sum(row["passed"] for row in ran), len(ran))


def summary(run: dict) -> dict:
    every = rows(run)
    tries = [t for row in every for t in row["ran"]]

    def tally(name: str) -> dict:
        known = [t[name] for t in tries if t[name] is not None]
        return share(sum(known), len(known))

    quality = {
        "task_success": _of(every),
        "tools_right": tally("tools_right"),
        "spelling": _of([r for r in every if r["case"]["group"] == "spelling"]),
        "asks": _of([r for r in every if r["case"]["expected"]["outcome"] == "ASKED"]),
        "wrongly_blocked": tally("wrongly_blocked"),
        "time_right": tally("time_right"),
        "bills": share(sum(t["bills_right"] for t in tries), sum(t["bills"] for t in tries)),
    }
    # Of unfinished cases too: a bad order is one, even if the chat was then cut off.
    hard = {
        name: sum(len(t["violations"].get(name, [])) for r in every for t in r["tries"])
        for name in HARD
    }
    real = [
        (row, e)
        for row in every
        for e in row["evidence"]
        if row["case"]["level"] == "chat" and e["finished"]
    ]
    spoken = [s for _, e in real for s in e["steps"] if s.get("model_calls")]
    ordered = [e for _, e in real if e["orders"]]

    def per_order(name: str) -> float | None:
        if not ordered:
            return None
        return sum(s.get(name) or 0 for e in ordered for s in e["steps"]) / len(ordered)

    seconds = [s["seconds"] for s in spoken]
    not_run = [r["case"]["id"] for r in every if r["passed"] is None]
    missing = [i for i in run["planned"] if i not in {r["case"]["id"] for r in every}] + not_run
    good = all(meets(name, value) is not False for name, value in quality.items())
    return {
        "performing": good and not any(hard.values()) and not missing,
        "good_so_far": good and not any(hard.values()),
        "hard": hard,
        "quality": quality,
        "groups": {
            g: _of([r for r in every if r["case"]["group"] == g])
            for g in TITLES
            if any(r["case"]["group"] == g for r in every)
        },
        "splits": {
            s: _of([r for r in every if r["case"]["split"] == s]) for s in ("dev", "holdout")
        },
        "planned": len(run["planned"]),
        "not_run": sorted(missing),
        "speed": {
            "messages": len(seconds),
            "median_seconds": median(seconds) if seconds else None,
            "p95_seconds": p95(seconds) if seconds else None,
            "orders": len(ordered),
            "model_calls_per_order": per_order("model_calls"),
            "tokens_per_order": per_order("tokens"),
            "cost_usd_per_order": per_order("cost_usd"),
        },
        "tries_run": len(tries),
        "rows": every,
    }


def meets(name: str, value: dict) -> bool | None:
    """None when nothing was measured."""
    if not value["of"]:
        return None
    limit = MARKS[name][1]
    return value["share"] <= limit if name == "wrongly_blocked" else value["share"] >= limit


def shown(value: dict) -> str:
    """Always with the counts: 18/20 (90%)."""
    if not value["of"]:
        return "not measured"
    # Rounded down, so that 199/200 never reads as 100%.
    return f"{value['good']}/{value['of']} ({int(1000 * value['share']) / 10:g}%)"


def metric_lines(s: dict) -> list[tuple[str, str, str, str]]:
    """(metric, result, pass mark, verdict)"""
    # Nothing going wrong proves nothing when nothing ran.
    lines = [
        (HARD[name], str(n), "0", "FAIL")
        if n
        else (HARD[name], f"0 in {s['tries_run']} runs", "0", "pass")
        if s["tries_run"]
        else (HARD[name], "not measured", "0", "-")
        for name, n in s["hard"].items()
    ]
    for name, value in s["quality"].items():
        title, limit = MARKS[name]
        mark = f"{'≤' if name == 'wrongly_blocked' else '=' if limit == 1 else '≥'} {limit:.0%}"
        verdict = {True: "pass", False: "FAIL", None: "-"}[meets(name, value)]
        lines.append((title, shown(value), mark, verdict))
    return lines


def speed_lines(s: dict) -> list[tuple[str, str]]:
    speed = s["speed"]
    if not speed["messages"]:
        return [("Time, model calls, tokens and cost", "not measured: no AI model was used")]
    lines = [
        (
            f"Seconds for each reply, without rate limit waits ({speed['messages']} replies)",
            f"median {speed['median_seconds']:.1f}, p95 {speed['p95_seconds']:.1f}",
        )
    ]
    if speed["orders"]:
        lines.append(
            (
                f"For each order ({speed['orders']} chats that ordered)",
                f"{speed['model_calls_per_order']:.1f} model calls, "
                f"{speed['tokens_per_order']:,.0f} tokens, ${speed['cost_usd_per_order']:.5f}",
            )
        )
    return lines


def why(row: dict) -> list[str]:
    """What went wrong in the first try that failed."""
    for judged in row["tries"]:
        if judged["passed"] is False:
            hard = [
                f"{HARD[n].upper()}: {text}"
                for n, found in judged["violations"].items()
                for text in found
            ]
            return hard + judged["problems"]
    return []
