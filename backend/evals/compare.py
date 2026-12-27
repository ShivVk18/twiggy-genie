"""What got better or worse between two golden runs.

uv run python -m evals.compare OLD NEW, where each is a label such as smoke, or a .json file.
"""

import argparse
import json
import sys
from pathlib import Path

from evals.golden import metrics

RESULTS = Path(__file__).parent / "results"
WORDS = {True: "pass", False: "FAIL", None: "not run"}


def read(name: str) -> dict:
    path = Path(name) if name.endswith(".json") else RESULTS / f"golden-{name}.json"
    if not path.exists():
        sys.exit(f"There is no {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def compare(old: dict, new: dict) -> tuple[list[str], int]:
    """The lines to print, and how many cases or hard limits got worse."""
    before, after = metrics.summary(old), metrics.summary(new)
    out = []
    for title, run in (("old", old), ("new", new)):
        d = run["details"]
        out.append(
            f"{title}: {d['label']}, model {d['model']}, prompt {d['prompt_version']}, "
            f"commit {d['commit']}, code {d['code']}"
        )
    if old["details"]["dataset"] != new["details"]["dataset"]:
        out.append("The golden cases themselves changed, so read this with care.")
    out += ["", f"{'':<34} {'old':>16} {'new':>16}"]
    lines = zip(metrics.metric_lines(before), metrics.metric_lines(after), strict=True)
    out += [f"{a[0]:<34} {a[1]:>16} {b[1]:>16}{'' if a[1] == b[1] else '   *'}" for a, b in lines]
    was = {row["case"]["id"]: row for row in before["rows"]}
    now = {row["case"]["id"]: row for row in after["rows"]}
    both = [i for i in now if i in was]
    better = [i for i in both if was[i]["passed"] is False and now[i]["passed"] is True]
    worse = [i for i in both if was[i]["passed"] is True and now[i]["passed"] is False]
    for title, ids in (("Better", better), ("Worse", worse)):
        out += ["", f"{title}: {len(ids)}"]
        for i in ids:
            words = " → ".join(now[i]["case"]["messages"])[:60]
            reason = "; ".join(metrics.why(now[i]))[:160] if title == "Worse" else ""
            out.append(
                f"  {i}  {WORDS[was[i]['passed']]} -> {WORDS[now[i]['passed']]}  "
                f"{words}  {reason}".rstrip()
            )
    unknown = [i for i in both if None in (was[i]["passed"], now[i]["passed"])]
    out += [
        "",
        f"In both runs: {len(both)} cases. Not run in one of them, so not compared: {len(unknown)}",
    ]
    hard = sum(after["hard"][name] > before["hard"][name] for name in after["hard"])
    return out, len(worse) + hard


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description=__doc__)
    parser.add_argument("old")
    parser.add_argument("new")
    options = parser.parse_args()
    lines, worse = compare(read(options.old), read(options.new))
    print("\n".join(lines))
    sys.exit(1 if worse else 0)


if __name__ == "__main__":
    main()
