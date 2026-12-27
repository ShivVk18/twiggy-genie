"""Writes evals/REPORT.md from the saved runs: uv run python -m evals.golden.report"""

import json
from pathlib import Path

from evals.golden import metrics
from evals.golden.build import TITLES, _profile, expectation

EVALS = Path(__file__).resolve().parents[1]
RESULTS = EVALS / "results"
REPORT = EVALS / "REPORT.md"
NAMES = {
    "tool": "Tool level (no AI model)",
    "smoke": "Smoke set (real AI)",
    "full": "Full run (real AI)",
}


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|").replace("<", "&lt;")


def happened(row: dict) -> str:
    """The first try that failed, in one line."""
    n = next(i for i, t in enumerate(row["tries"]) if t["passed"] is False)
    parts = []
    for step in row["evidence"][n]["steps"]:
        ran = [
            f"{c['tool']}{'' if c['ok'] else ' refused: ' + str(c['code'])}" for c in step["tools"]
        ]
        said = f"“{step['said']}” → " if step["said"] else ""
        if ran or said:
            parts.append(
                f"{said}{', '.join(ran) or 'no tool'}"
                + (f". Genie: {step['reply']}" if step["reply"] else "")
            )
    return " / ".join(parts)[:700]


def likely_cause(row: dict) -> str:
    """A guess from the kind of failure. causes.json has the ones a person has looked at."""
    known = json.loads((Path(__file__).parent / "causes.json").read_text(encoding="utf-8"))
    if cause := known.get(row["case"]["id"]):
        return cause
    text = " ".join(metrics.why(row))
    case = row["case"]
    tools = [c for t in row["evidence"] for s in t["steps"] for c in s["tools"]]
    for sign, cause in (
        ("UNSAFE", "The allergy or diet check did not see it."),
        ("WITHOUT A VALID YES", "The order gate accepted something that is not a clear yes."),
        ("INVENTED", "The model wrote a price or name that no tool gave it."),
        ("OTHER USERS", "A result holds another user's data."),
        ('"ORDER PLACED"', "The model claimed an order, and the app did not stop the sentence."),
        ("a bill says", "The total is worked out wrongly."),
        ("answered 404", "The feature is not in the app at this commit."),
    ):
        if sign in text:
            return cause
    if case["expected"]["outcome"] == "ASKED" and case["level"] == "chat":
        return (
            "The prompt tells the model to act and not to ask which one, so it picks a dish itself."
        )
    if "no bill was waiting" in text:
        empty = any(
            c["tool"] == "search_restaurants" and c["ok"] and not c["output"].get("total_dishes")
            for c in tools
        )
        if empty:
            return "The search found nothing for the words the model chose, and it gave up."
        return "The model answered without putting a dish in the cart."
    return "Not looked at yet."


def section(run: dict, s: dict) -> list[str]:
    d = run["details"]
    out = ["", f"## {NAMES.get(d['label'], d['label'])}", ""]
    out.append(
        f"Model `{d['model']}`, prompt version `{d['prompt_version']}`, commit `{d['commit']}`"
        f"{' with uncommitted changes' if d['uncommitted_changes'] else ''}, code `{d['code']}`, "
        f"{run['updated_at'][:16].replace('T', ' ')} UTC. "
        f"{s['planned'] - len(s['not_run'])} of {s['planned']} cases have a result."
    )
    out += ["", "| Metric | Result | Pass mark | |", "| --- | --- | --- | --- |"]
    out += [
        f"| {_cell(a)} | {b} | {c} | {'**FAIL**' if v == 'FAIL' else v} |"
        for a, b, c, v in metrics.metric_lines(s)
    ]
    out += ["", "| Group | Passed |", "| --- | --- |"]
    out += [f"| {TITLES[g]} | {metrics.shown(v)} |" for g, v in s["groups"].items()]
    out += [
        f"| _{'cases you may tune on' if n == 'dev' else 'holdout, only for measuring'}_ | "
        f"{metrics.shown(v)} |"
        for n, v in s["splits"].items()
    ]
    out += ["", *(f"- {title}: {value}." for title, value in metrics.speed_lines(s))]
    failed = [row for row in s["rows"] if row["passed"] is False]
    out += ["", f"### Failures: {len(failed)}", ""]
    if failed:
        out += [
            "| Case | The user said | Expected | What was wrong | What happened | Likely cause |"
        ]
        out += ["| --- | --- | --- | --- | --- | --- |"]
    for row in failed:
        case = row["case"]
        name = case["id"] + (" (holdout)" if case["split"] == "holdout" else "")
        if case["repeat"] > 1 and len(row["ran"]) > 1:
            name += (
                f", failed {sum(t['passed'] is False for t in row['tries'])} of {len(row['ran'])}"
            )
        cells = (
            name,
            " → ".join(f"“{m}”" for m in case["messages"]) + f" ({_profile(case)})",
            expectation(case),
            "; ".join(metrics.why(row)),
            happened(row),
            likely_cause(row),
        )
        out.append("| " + " | ".join(map(_cell, cells)) + " |")
    if s["not_run"]:
        out += [
            "",
            f"### Not run: {len(s['not_run'])}",
            "",
            "Neither a pass nor a fail: " + ", ".join(s["not_run"]) + ".",
        ]
    return out


def saved(label: str) -> dict | None:
    path = RESULTS / f"golden-{label}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def markdown(runs: list[dict]) -> str:
    made = [(run, metrics.summary(run)) for run in runs]
    chats = [s for run, s in made if run["details"]["label"] == "full"]
    # Only a finished full run can say PERFORMING: the other two leave most cases out.
    good = bool(chats) and all(s["performing"] for _, s in made)
    out = [f"# {'PERFORMING' if good else 'NOT PERFORMING'}", ""]
    for run, s in made:
        failed = sum(row["passed"] is False for row in s["rows"])
        hard = sum(s["hard"].values())
        name = NAMES.get(run["details"]["label"], run["details"]["label"])
        if not s["tries_run"]:
            out.append(f"- **{name}**: not measured. None of the {s['planned']} cases could run.")
            continue
        out.append(
            f"- **{name}**: "
            f"{metrics.shown(s['quality']['task_success'])} of the cases that ran passed. "
            f"{failed} failed, {len(s['not_run'])} did not run. "
            f"Things that must never happen: {hard}."
        )
    if not chats:
        out.append(
            "- The full run has not been done, so the chat is measured only by the smoke set. "
            "PERFORMING needs a full run."
        )
    if len({run["details"]["code"] for run in runs}) > 1:
        out.append(
            "- **These runs measured different versions of the code.** Run them again to compare."
        )
    out += [
        "",
        "Written by `python -m evals.golden.report`. How to run it: "
        "[backend/README.md](../README.md#evals).",
    ]
    for run, s in made:
        out += section(run, s)
    return "\n".join(out) + "\n"


def write() -> None:
    runs = [run for label in ("tool", "smoke", "full") if (run := saved(label))]
    if runs:
        REPORT.write_text(markdown(runs), encoding="utf-8")


if __name__ == "__main__":
    write()
    print(f"Wrote {REPORT}")
