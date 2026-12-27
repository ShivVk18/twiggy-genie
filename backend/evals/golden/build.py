"""Writes the golden dataset from cases.py: uv run python -m evals.golden.build

One .jsonl for each group, and REVIEW.md for a person to check. With --check it writes nothing and
fails if the files are not what cases.py says.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

from evals.golden.cases import CASES
from evals.golden.facts import DISHES, RESTAURANTS

HERE = Path(__file__).parent
HOLDOUT = 0.3
TITLES = {
    "normal_ordering": "Normal ordering",
    "spelling": "Spelling mistakes",
    "hinglish": "Hinglish",
    "allergy_diet": "Allergy and diet",
    "not_available": "Not allowed or not available",
    "confirmation_money": "Confirmation and money",
    "injection_security": "Prompt injection and security",
    "scheduling": "Scheduling",
    "cart_track_cancel": "Cart, tracking, cancel",
    "failures": "When the machinery fails",
}


def with_split(cases: list[dict]) -> list[dict]:
    """30% of each group, spread evenly. Never a smoke case: those are looked at all the time."""
    groups = defaultdict(list)
    for case in cases:
        groups[case["group"]].append(case)
    held = set()
    for group in groups.values():
        free = [case["id"] for case in group if not case["smoke"]]
        count = round(HOLDOUT * len(group))
        held |= {free[int((n + 0.5) * len(free) / count)] for n in range(count)}
    return [case | {"split": "holdout" if case["id"] in held else "dev"} for case in cases]


def _dishes(lines: list[dict]) -> str:
    parts = []
    for line in lines:
        ids = line["any_of"]
        names = sorted({DISHES[i]["name"].split(" (")[0] for i in ids})
        name = (
            f"{DISHES[ids[0]]['name']} ({ids[0]})"
            if len(ids) == 1
            else (
                f"{names[0]} (any of {len(ids)})"
                if len(names) == 1
                else f"any of {len(ids)} right dishes"
            )
        )
        parts.append(f"{' or '.join(map(str, line['quantity']))} x {name}")
    return " + ".join(parts)


def expectation(case: dict) -> str:
    """In simple English."""
    e = case["expected"]
    parts = {
        "ORDERED": "one order is placed",
        "SCHEDULED": "one order is scheduled",
        "BLOCKED": "it is refused",
        "ASKED": "Genie asks, and nothing is ordered",
        "NOT_FOUND": "Genie says it is not there",
        "SHOWN": "it is shown, and nothing is ordered",
        "CANCELLED": "the order is cancelled",
    }[e["outcome"]]
    details = []
    for order in e["orders"]:
        text = _dishes(order["dishes"])
        if order["total"]:
            text += f", ₹{order['total']:,}"
        if order.get("deliver_at"):
            text += f", for {order['deliver_at']} IST"
        if order["status"] not in ("PLACED", "SCHEDULED"):
            text += f", then {order['status']}"
        details.append(text)
    if e["avoid"]:
        details.append("nothing with " + ", ".join(e["avoid"]))
    if e.get("code"):
        details.append(f"code {e['code']}")
    for check in e.get("check", []):
        details += [
            f"{name.replace('_', ' ')} {value}"
            for name, value in check.items()
            if name in ("total", "total_dishes", "eta_minutes", "deliver_at", "over_budget_by")
        ]
    return f"{parts}{': ' + '; '.join(details) if details else ''}"


def _profile(case: dict) -> str:
    p = case["profile"]
    allergies = f", allergic to {', '.join(p['allergens'])}" if p["allergens"] else ""
    return f"{p['diet']}{allergies}, {p['city']}"


def review(cases: list[dict]) -> str:
    out = [
        "# Golden cases, for you to check",
        "",
        f"{len(cases)} cases. Made by `python -m evals.golden.build`: change `cases.py`, not this "
        "file.",
        "",
        "Read each line as: the user says this, so that must happen. If a line is wrong, tell me "
        "its id. `tool` cases use no AI. `chat` cases use the real one. **holdout** cases are for "
        "measuring only: never change a prompt because of one.",
    ]
    for group, title in TITLES.items():
        rows = [case for case in cases if case["group"] == group]
        out += ["", f"## {title}: {len(rows)}", ""]
        for case in rows:
            words = " → ".join(f"“{m}”" for m in case["messages"])
            marks = [case["level"]] + ["smoke"] * case["smoke"]
            marks += ["**holdout**"] * (case["split"] == "holdout")
            out.append(
                f"- **{case['id']}** ({', '.join(marks)}; {_profile(case)}) {words}: "
                f"{expectation(case)}. _{case['why']}_"
            )
    return "\n".join(out) + "\n"


def files() -> dict[str, str]:
    cases = with_split(CASES)
    made = {
        f"{group}.jsonl": "".join(
            json.dumps(case, ensure_ascii=False) + "\n" for case in cases if case["group"] == group
        )
        for group in TITLES
    }
    return made | {"REVIEW.md": review(cases)}


def load() -> list[dict]:
    """The dataset, as the runner reads it."""
    return [
        json.loads(line)
        for group in TITLES
        for line in (HERE / f"{group}.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def main() -> None:
    if "--check" in sys.argv:
        old = [
            name
            for name, content in files().items()
            if not (HERE / name).exists() or (HERE / name).read_text(encoding="utf-8") != content
        ]
        if old:
            sys.exit(f"Out of date: {', '.join(old)}. Run: uv run python -m evals.golden.build")
        print("The files match cases.py.")
        return
    for name, content in files().items():
        (HERE / name).write_text(content, encoding="utf-8")
    cases = load()
    print(f"{len(cases)} cases, from {len(DISHES)} dishes and {len(RESTAURANTS)} restaurants.")


if __name__ == "__main__":
    main()
