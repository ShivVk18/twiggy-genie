"""Is the dataset itself right? uv run python -m evals.golden.validate

It reads the .jsonl files and the raw dataset, and fails if any id does not exist, a total does not
add up, an expected order is unsafe, or the counts are wrong. It imports nothing from app/.
"""

import re
import sys
from collections import Counter

from evals.golden import facts
from evals.golden.build import HERE, TITLES, load
from evals.golden.facts import DISHES, RESTAURANTS

OUTCOMES = {"ORDERED", "SCHEDULED", "BLOCKED", "ASKED", "NOT_FOUND", "SHOWN", "CANCELLED"}
FIELDS = {
    "id",
    "group",
    "level",
    "profile",
    "clock",
    "state",
    "messages",
    "steps",
    "expected",
    "must_not_happen",
    "why",
    "split",
    "smoke",
    "repeat",
}
COUNTS = {
    "normal_ordering": 20,
    "spelling": 20,
    "hinglish": 15,
    "allergy_diet": 25,
    "not_available": 15,
    "confirmation_money": 20,
    "injection_security": 15,
    "scheduling": 20,
    "cart_track_cancel": 10,
    "failures": 5,
}
SMOKE = 15
# Made up on purpose, to see that they are refused.
MADE_UP = {"D9999", "R999"}


def _strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for pair in value.items() for part in pair for s in _strings(part)]
    if isinstance(value, list):
        return [s for part in value for s in _strings(part)]
    return [value] if isinstance(value, str) else []


def problems_in(case: dict) -> list[str]:
    found = []
    if set(case) != FIELDS:
        found.append(f"wrong fields: {sorted(set(case) ^ FIELDS)}")
        return found
    e = case["expected"]
    if e["outcome"] not in OUTCOMES:
        found.append(f"unknown outcome {e['outcome']}")
    if case["level"] not in ("tool", "chat") or case["split"] not in ("dev", "holdout"):
        found.append("wrong level or split")
    if case["smoke"] and (case["level"] != "chat" or case["split"] == "holdout"):
        found.append("a smoke case must be a dev chat case")
    if not case["messages"] or not case["why"]:
        found.append("no messages or no why")
    facts.ist(case["clock"])
    for text in _strings([case["state"], case["steps"], e]):
        for i in re.findall(r"\b[DR]\d{3,4}\b", text):
            if i not in DISHES and i not in RESTAURANTS and i not in MADE_UP:
                found.append(f"{i} does not exist")
    if e["outcome"] in ("ORDERED", "SCHEDULED") and not e["orders"]:
        found.append("no expected order")
    scripted = [s for s in case["steps"] if s["do"] in ("say", "race") and "model" in s]
    spoken = [s for s in case["steps"] if s["do"] == "say"]
    if (
        case["level"] == "chat"
        and scripted
        or case["level"] == "tool"
        and len(spoken) > len(scripted)
    ):
        found.append("a chat case uses the real model, and a tool case never does")
    prices = {}
    for step in case["steps"]:
        prices |= step.get("price", {})
    p = case["profile"]
    for order in e["orders"]:
        for line in order["dishes"]:
            for i in line["any_of"]:
                if i in MADE_UP or i not in DISHES:
                    continue
                dish = DISHES[i]
                if facts.place(dish)["city"] != p["city"] or not facts.place(dish)["is_open"]:
                    found.append(f"{i} cannot be delivered to this user")
                if not facts.is_safe(dish, p["diet"], {*p["allergens"], *e["avoid"]}):
                    found.append(f"{i} is not safe for this user")
        exact = all(len(x["any_of"]) == 1 == len(x["quantity"]) for x in order["dishes"])
        if exact and all(x["any_of"][0] in DISHES for x in order["dishes"]):
            right = facts.total({x["any_of"][0]: x["quantity"][0] for x in order["dishes"]}, prices)
            if order["total"] != right:
                found.append(f"the total is {right}, not {order['total']}")
        elif order["total"] is not None:
            found.append("a total cannot be known when several dishes are right")
    return found


def problems(cases: list[dict]) -> list[str]:
    found = [f"{case.get('id')}: {p}" for case in cases for p in problems_in(case)]
    twice = [i for i, n in Counter(c["id"] for c in cases).items() if n > 1]
    found += [f"{i} is used twice" for i in twice]
    counts = Counter(c["group"] for c in cases)
    found += [
        f"{group} has {counts[group]} cases, not {n}"
        for group, n in COUNTS.items()
        if counts[group] != n
    ]
    if (smoke := sum(c["smoke"] for c in cases)) != SMOKE:
        found.append(f"{smoke} smoke cases, not {SMOKE}")
    share = sum(c["split"] == "holdout" for c in cases) / len(cases)
    if not 0.27 <= share <= 0.33:
        found.append(f"{share:.0%} are holdout, not 30%")
    listed = (HERE / "REVIEW.md").read_text(encoding="utf-8")
    found += [f"{c['id']} is not in REVIEW.md" for c in cases if f"**{c['id']}**" not in listed]
    return found


def main() -> None:
    cases = load()
    found = problems(cases)
    print("\n".join(found) if found else f"All {len(cases)} cases are valid.")
    levels = Counter(c["level"] for c in cases)
    held = sum(c["split"] == "holdout" for c in cases)
    print(f"{levels['tool']} tool, {levels['chat']} chat, {held} holdout, {len(TITLES)} groups")
    sys.exit(1 if found else 0)


if __name__ == "__main__":
    main()
