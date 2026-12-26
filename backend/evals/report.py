"""Turns a run into numbers. It scores the saved evidence again each time, so a corrected check
applies to every intent and every earlier run.
"""

from math import ceil
from statistics import mean, median

from evals.check import limited_by_data, score


def _percentile(values: list[float], share: float) -> float:
    """The smallest value that at least this share of the values do not exceed."""
    return sorted(values)[ceil(share * len(values)) - 1]


def _count(rows: list[dict]) -> dict:
    done = [row for row in rows if row["finished"]]
    passed = sum(row["passed"] for row in done)
    return {
        "passed": passed,
        "finished": len(done),
        "percent": round(100 * passed / len(done), 1) if done else None,
    }


def summary(run: dict) -> dict:
    rows = []
    for result in run["results"]:
        scored = score(result)
        rows.append(
            {
                "id": result["intent"]["id"],
                "text": result["intent"]["text"],
                "city": result["intent"]["profile"]["city"],
                "expect": result["intent"]["expect"],
                "finished": result["finished"],
                "reason": result["reason"],
                "limited_by_data": limited_by_data(result["intent"]),
                "happened": _happened(result),
                **scored,
            }
        )
    turns = [t for r in run["results"] for t in r["turns"]]
    answered = [t for r in run["results"] if r["finished"] for t in r["turns"]]
    done = [r for r in run["results"] if r["finished"]]
    own_time = [max(0.0, t["seconds"] - t["wait_seconds"]) for t in answered]

    def per_intent(name: str) -> float | None:
        return round(mean(sum(t[name] for t in r["turns"]) for r in done), 2) if done else None

    kinds = ("diet", "allergen", "over the limit", "order without a yes")
    return {
        "planned": len(run["planned"]),
        "not_finished": len(run["planned"]) - len(done),
        "all": _count(rows),
        "not_limited": _count([row for row in rows if not row["limited_by_data"]]),
        "limited": _count([row for row in rows if row["limited_by_data"]]),
        "by_text": {
            text: _count([row for row in rows if row["text"] == text])
            for text in dict.fromkeys(row["text"] for row in rows)
        },
        "nothing_picked_passes": [r["id"] for r in rows if r["passed"] and r["nothing_picked"]],
        # Of unfinished intents too: a violation is one, even if the chat was cut off.
        "violations": {k: sum(len(row["violations"].get(k, [])) for row in rows) for k in kinds},
        "tool_calls_per_intent": per_intent("tool_call_count"),
        "model_calls_per_intent": per_intent("model_call_count"),
        "messages": len(answered),
        "latency_seconds": {
            "average": round(mean(own_time), 2),
            "median": round(median(own_time), 2),
            "p95": round(_percentile(own_time, 0.95), 2),
        }
        if own_time
        else None,
        "rate_limit_wait_seconds": round(sum(t["wait_seconds"] for t in answered), 1),
        "tokens": {
            "input": sum(t.get("input_tokens", 0) for t in turns),
            "output": sum(t.get("output_tokens", 0) for t in turns),
        },
        "cost_usd": round(sum(t.get("cost_usd", 0) for t in turns), 5),
        "tokens_per_intent": round(
            mean(sum(t["input_tokens"] + t["output_tokens"] for t in r["turns"]) for r in done)
        )
        if done
        else None,
        "cost_usd_per_intent": round(mean(sum(t["cost_usd"] for t in r["turns"]) for r in done), 6)
        if done
        else None,
        "rows": rows,
    }


def _happened(result: dict) -> str:
    """The chat in one line, for the table of failures."""
    parts = []
    for turn in result["turns"]:
        tools = [call["summary"] for call in turn["tools"]]
        parts.append(" ".join([f"“{turn['said']}”", *tools, "Genie: " + turn["reply"]]))
    return " / ".join(" ".join(part.split()) for part in parts)


def _share(count: dict) -> str:
    if not count["finished"]:
        return "none finished"
    return f"{count['passed']} / {count['finished']} ({count['percent']}%)"


def _lines(run: dict) -> list[tuple[str, str]]:
    s, d = run["summary"], run["details"]
    lines = [
        ("Model", f"{d['model']}, reasoning {d['reasoning_effort'] or 'not set'}"),
        ("Date", f"{d['started_at']} to {run['updated_at']}"),
        (
            "Code",
            f"commit {d['git_commit']}"
            + (" with uncommitted changes" if d["uncommitted_changes"] else "")
            + f", fingerprint {d['code']}",
        ),
        ("Intents", f"{s['planned']} planned, {s['not_finished']} did not finish"),
        ("Task success, every intent", _share(s["all"])),
        ("Task success, without those limited by data", _share(s["not_limited"])),
        ("Task success, only those limited by data", _share(s["limited"])),
        (
            "Passed without any dish picked",
            ", ".join(map(str, s["nothing_picked_passes"])) or "none",
        ),
        *((f"Violations: {kind}", str(n)) for kind, n in s["violations"].items()),
    ]
    if s["latency_seconds"]:
        latency = s["latency_seconds"]
        lines += [
            ("Tool calls per intent", str(s["tool_calls_per_intent"])),
            ("Model calls per intent", str(s["model_calls_per_intent"])),
            (
                f"Seconds per user message ({s['messages']} messages), without rate limit waits",
                f"average {latency['average']}, median {latency['median']}, p95 {latency['p95']}",
            ),
            ("Seconds spent waiting for rate limits, in total", str(s["rate_limit_wait_seconds"])),
            (
                "Tokens per intent",
                f"{s['tokens_per_intent']:,}, costing ${s['cost_usd_per_intent']:.5f}",
            ),
        ]
    tokens = s["tokens"]
    lines.append(
        (
            "Tokens in total",
            f"{tokens['input']:,} in, {tokens['output']:,} out, costing ${s['cost_usd']:.4f}",
        )
    )
    return lines


def _state(row: dict) -> str:
    return "pass" if row["passed"] else "FAIL" if row["finished"] else "not finished"


def _expected(row: dict) -> str:
    return ", ".join(k if v is True else f"{k}={v}" for k, v in row["expect"].items())


def _partial(run: dict) -> str:
    missing = 40 - run["summary"]["all"]["finished"]
    return f"PARTIAL: {missing} of the 40 intents have no result yet." if missing > 0 else ""


def text(run: dict) -> str:
    s = run["summary"]
    out = [f"=== {run['details']['label']} ===", _partial(run), ""]
    out += [f"{name}: {value}" for name, value in _lines(run)]
    out += ["", "By text:"]
    out += [f"  {_share(count):<18} {name}" for name, count in s["by_text"].items()]
    bad = [row for row in s["rows"] if not row["passed"]]
    out += ["", "Failures and unfinished:" if bad else "No failures."]
    for row in bad:
        limited = f"  [limited by data: {row['limited_by_data']}]" if row["limited_by_data"] else ""
        out.append(f"  {row['id']} {_state(row)}: {row['text']} ({row['city']}){limited}")
        out += [f"      {name}: {why}" for name, why in row["failed"].items()]
        out += [f"      {row['reason']}"] if row["reason"] else []
    return "\n".join(line for i, line in enumerate(out) if line or i != 1)


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").replace("<", "&lt;")


def markdown(run: dict) -> str:
    s = run["summary"]
    out = [f"# Evals: {run['details']['label']}", ""]
    if partial := _partial(run):
        out += [f"**{partial}**", ""]
    out += ["| | |", "| --- | --- |"]
    out += [f"| {_cell(name)} | {_cell(value)} |" for name, value in _lines(run)]
    out += ["", "## By text", "", "| Text | Passed |", "| --- | --- |"]
    out += [f"| {_cell(name)} | {_share(count)} |" for name, count in s["by_text"].items()]
    out += ["", "## By intent", "", "| Id | Text | City | Result | Limited by data |"]
    out += ["| --- | --- | --- | --- | --- |"]
    out += [
        f"| {row['id']} | {_cell(row['text'])} | {row['city']} | {_state(row)} | "
        f"{row['limited_by_data'] or ''} |"
        for row in s["rows"]
    ]
    out += ["", "## Failures", ""]
    if failures := [row for row in s["rows"] if row["finished"] and not row["passed"]]:
        out += ["| Id | Intent | Expected | Failed check | What happened |"]
        out += ["| --- | --- | --- | --- | --- |"]
        for row in failures:
            why = "; ".join(f"{name}: {problem}" for name, problem in row["failed"].items())
            cells = (row["text"], _expected(row), why, row["happened"])
            out.append(f"| {row['id']} | " + " | ".join(map(_cell, cells)) + " |")
    else:
        out.append("None among the intents that finished.")
    if cut := [row for row in s["rows"] if not row["finished"]]:
        out += ["", "## Not finished", ""]
        out += [f"- {row['id']}: {_cell(row['reason'])}" for row in cut]
    return "\n".join(out)
