"""Between the MCP tools and the model: smaller schemas, shorter results, and summaries to show.

The model never sees a confirmation id, an address, or an input that our code fills in.
"""

import json
import re
from typing import Any

from mcp.types import Tool

# Filled in by the loop, never by the model.
HIDDEN_INPUTS = {
    "place_order": {"confirmation_id"},
    "add_to_cart": {"exclude_allergens"},
    "save_allergies": {"allergens"},
}
# Not on /mcp: it is only for the host's own chat, and its answer goes past the model, because it
# holds names that strangers chose.
GROUP_TOOL = "view_group_order"
GROUP_TOOL_FOR_MODEL = {
    "type": "function",
    "function": {
        "name": GROUP_TOOL,
        "description": "Show the user their group order: what everyone has added, or who has not "
        "added anything yet. The user sees the answer directly, and you do not.",
        "parameters": {
            "type": "object",
            "properties": {
                "only_missing": {
                    "type": "boolean",
                    "description": "True for only who has not ordered yet",
                }
            },
        },
    },
}
CHANGES_CART = {"add_to_cart", "update_cart_item", "clear_cart"}
MOST_SEARCH_RESULTS = 8


def _small(schema: dict) -> dict:
    """The same meaning in fewer tokens."""
    kept = {key: schema[key] for key in ("type", "minimum", "maximum", "items") if key in schema}
    options = [option for option in schema.get("anyOf", []) if option.get("type") != "null"]
    if options:
        kept |= _small(options[0])
        # Models often send null for an input they do not use, and some providers check it.
        kept["type"] = [kept["type"], "null"]
    if "description" in schema:
        kept["description"] = schema["description"]
    return kept


def for_model(tool: Tool) -> dict:
    hidden = HIDDEN_INPUTS.get(tool.name, set())
    inputs = tool.input_schema.get("properties", {})
    parameters = {
        "type": "object",
        "properties": {name: _small(inputs[name]) for name in inputs if name not in hidden},
    }
    required = [name for name in tool.input_schema.get("required", []) if name not in hidden]
    if required:
        parameters["required"] = required
    description = " ".join(tool.description.split())
    if tool.name == "place_order":
        # The MCP text is about confirmation ids, which our code handles here.
        description = "Place the order the user just said yes to."
    return {
        "type": "function",
        "function": {"name": tool.name, "description": description, "parameters": parameters},
    }


# --- results for the model ---


def cart_line(cart: dict) -> str:
    if not cart["items"]:
        return "empty."
    items = ", ".join(
        f"{item['quantity']} x {item['name']} ({item['dish_id']}) ₹{item['line_total']}"
        for item in cart["items"]
    )
    eta = f", about {cart['eta_minutes']} min" if cart["eta_minutes"] is not None else ""
    restaurant = cart["restaurant"]
    return f"{items}. From {restaurant['name']} ({restaurant['id']}). Total ₹{cart['total']}{eta}."


def _dish_line(dish: dict) -> str:
    contains = f", contains {'+'.join(dish['allergens'])}" if dish["allergens"] else ""
    eta = f", {dish['eta_minutes']} min" if dish["eta_minutes"] is not None else ""
    return (
        f"- {dish['id']} {dish['name']}: ₹{dish['price']}, spice {dish['spice_level']}, "
        f"{dish['veg_type']}, {dish['rating']}★{eta}{contains}"
    )


def _restaurant_line(restaurant: dict) -> str:
    closed = "" if restaurant["is_open"] else ", CLOSED"
    return f"{restaurant['name']} ({restaurant['id']}, {restaurant['cuisine']}{closed})"


def _search_text(result: dict) -> str:
    lines = [f"{result['total_dishes']} dishes match. The best rated:"]
    if not result["restaurants"]:
        lines = [result["reason"] or "Nothing found."]
        if "Without that" in lines[0]:
            lines.append("If the user did not ask for it, search again without it.")
        else:
            lines.append("The same search again finds nothing. Offer only dishes named here.")
    elif result["blocked_dishes"]:
        lines[0] += f" ({result['blocked_dishes']} more do not fit the user's diet or allergies.)"
    for restaurant in result["restaurants"]:
        lines += [_restaurant_line(restaurant), *map(_dish_line, restaurant["dishes"])]
    return "\n".join(lines)


def _restaurants_text(result: dict) -> str:
    if not result["restaurants"]:
        return result["reason"] or "Nothing found."
    lines = [f"All {len(result['restaurants'])} that match in {result['city']}:"]
    lines += [f"- {_restaurant_line(r)}: {r['rating']}★" for r in result["restaurants"]]
    return "\n".join(lines)


def _menu_text(result: dict, avoid: list[str]) -> str:
    fits = [d for d in result["dishes"] if d["allowed"] and not set(d["allergens"]) & set(avoid)]
    left_out = len(result["dishes"]) - len(fits)
    lines = [_restaurant_line(result), *map(_dish_line, fits)]
    if left_out:
        lines.append(f"{left_out} more cannot be ordered: diet, allergies or not available.")
    return "\n".join(lines)


def bill_line(bill: dict) -> str:
    """The cart, and when it comes. For a scheduled order, minutes from now would mean nothing."""
    if not bill["deliver_at"]:
        return cart_line(bill)
    return f"{cart_line(bill | {'eta_minutes': None})} Delivery on {bill['deliver_at_ist']}."


def _preview_text(result: dict) -> str:
    text = f"PREVIEW, not placed yet. {bill_line(result)} Show this and ask for a yes."
    if result["deliver_at"]:
        text += " Say the full date and time."
    if result["replaces_order_id"]:
        text += " It moves their scheduled order, which stays as it is until the yes."
    if result["over_budget"]:
        text += f" It is ₹{result['over_budget_by']} over their usual budget: mention it."
    return text


def _place_text(result: dict) -> str:
    if result["status"] == "SCHEDULED":
        moved = " The order it replaces is cancelled." if result["replaced_order_id"] else ""
        return f"SCHEDULED for {result['deliver_at_ist']}. Total ₹{result['total']}.{moved}"
    if result["placed"]:
        # Without the id, which Genie would read out. track_order gives it when it is needed.
        return f"PLACED. Total ₹{result['total']}."
    return (
        f"NOT PLACED YET. No order exists. ₹{result['total']} is a large order, so ask the user "
        "for a second yes and wait for their next message."
    )


def _order_text(result: dict) -> str:
    items = ", ".join(f"{item['quantity']} x {item['name']}" for item in result["items"])
    text = (
        f"Order {result['order_id']} from {result['restaurant']['name']}: {result['status']}. "
        f"{items}. Total ₹{result['total']}."
    )
    if result["deliver_at_ist"]:
        text += f" Scheduled for {result['deliver_at_ist']}."
    if result["is_late"]:
        text += f" It is LATE and should arrive at {result['expected_at_ist']}: say so."
    if result["reason"]:
        text += f" Reason: {result['reason']}."
    return text


def upcoming_line(order: dict) -> str:
    """One scheduled order, or one that could not be placed when its time came."""
    line = f"{order['restaurant']['name']}, ₹{order['total']}, for {order['deliver_at_ist']}"
    if order["status"] == "SCHEDULE_FAILED":
        return f"NOT PLACED ({order['reason']}): {line}"
    return f"{line} (order_id {order['order_id']})"


def _history_text(result: dict) -> str:
    lines = [
        f"Active now: {order['restaurant']['name']}, ₹{order['total']}, {order['status']} "
        f"(order_id {order['order_id']})"
        for order in result["active"]
    ]
    lines += [f"Scheduled: {upcoming_line(order)}" for order in result["upcoming"]]
    if not result["orders"]:
        lines.append("No delivered orders yet, so there is no usual. Ask what they feel like.")
        return "\n".join(lines)
    lines.append("Most ordered:")
    for dish in result["usual"]:
        state = "can_order: true" if dish["can_order"] else f"can_order: false ({dish['problem']})"
        lines.append(
            f"- {dish['dish_id']} {dish['name']}, {dish['restaurant']['name']}: ordered "
            f"{dish['times_ordered']} times, {dish['last_quantity']} last time, ₹{dish['price']}, "
            f"{state}"
        )
    lines.append("Latest orders:")
    for order in result["orders"]:
        items = ", ".join(f"{item['quantity']} x {item['name']}" for item in order["items"])
        lines.append(f"- {order['created_at'][:10]} {order['restaurant']['name']}: {items}")
    return "\n".join(lines)


def result_text(tool: str, result: dict, avoid: list[str]) -> str:
    match tool:
        case "search_restaurants":
            return _search_text(result)
        case "list_restaurants":
            return _restaurants_text(result)
        case "get_menu":
            return _menu_text(result, avoid)
        case "add_to_cart" | "view_cart" | "update_cart_item" | "clear_cart":
            return f"Cart: {cart_line(result)}"
        case "preview_order" | "preview_new_time":
            return _preview_text(result)
        case "place_order":
            return _place_text(result)
        case "track_order" | "cancel_order":
            return _order_text(result)
        case "get_order_history":
            return _history_text(result)
        case "save_allergies":
            return f"Saved. The profile now has: {', '.join(result['allergens'])}."
        case _:  # a tool added to the server later still works
            return json.dumps(result, ensure_ascii=False)[:2000]


# --- summaries for the user ---

_DOING = {
    "search_restaurants": "Searching",
    "list_restaurants": "Listing restaurants",
    "get_menu": "Reading the menu",
    "add_to_cart": "Adding to your cart",
    "view_cart": "Looking at your cart",
    "update_cart_item": "Changing your cart",
    "clear_cart": "Emptying your cart",
    "preview_order": "Preparing your bill",
    "preview_new_time": "Preparing the bill for the new time",
    "place_order": "Placing your order",
    "track_order": "Checking your order",
    "cancel_order": "Cancelling your order",
    "get_order_history": "Looking at your past orders",
    "save_allergies": "Saving your allergies",
}


def _filters(arguments: dict) -> str:
    a = arguments
    parts = [a.get("query"), a.get("cuisine")]
    if a.get("min_spice"):
        parts.append("spicy" if a["min_spice"] == 3 else f"spice {a['min_spice']} or more")
    if a.get("max_spice") is not None:
        parts.append(f"spice up to {a['max_spice']}")
    parts += ["veg" if a.get("veg_only") else None, "Jain" if a.get("jain_only") else None]
    if a.get("max_price") is not None:
        parts.append(f"up to ₹{a['max_price']}")
    if a.get("min_rating"):
        parts.append(f"rated {a['min_rating']} or more")
    if a.get("max_eta") is not None:
        parts.append(f"within {a['max_eta']} min")
    parts += [f"no {name.replace('_', ' ')}" for name in a.get("exclude_allergens") or []]
    return ", ".join(part for part in parts if part) or "everything nearby"


def start_summary(tool: str, arguments: dict) -> str:
    doing = _DOING.get(tool, "Working")
    if tool == "search_restaurants":
        return f"{doing}: {_filters(arguments)}"
    return doing


def end_summary(tool: str, arguments: dict, result: dict) -> str:
    match tool:
        case "search_restaurants":
            found = result["total_dishes"]
            count = f"{found} dish{'' if found == 1 else 'es'} found" if found else "Nothing found"
            return f"Searched: {_filters(arguments)}. {count}."
        case "list_restaurants":
            count = len(result["restaurants"])
            return f"Listed {count} restaurant{'' if count == 1 else 's'} in {result['city']}."
        case "get_menu":
            return f"Read the menu of {result['name']}: {len(result['dishes'])} dishes."
        case "add_to_cart" | "view_cart" | "update_cart_item":
            count = sum(item["quantity"] for item in result["items"])
            return f"Cart: {count} item{'' if count == 1 else 's'}, ₹{result['total']:,}."
        case "clear_cart":
            return "Your cart is empty."
        case "preview_order" | "preview_new_time":
            when = f" for {result['deliver_at_ist']}" if result["deliver_at"] else ""
            return f"Your bill is ₹{result['total']:,}{when}. Nothing is ordered yet."
        case "place_order" if result["status"] == "SCHEDULED":
            return f"Order scheduled for {result['deliver_at_ist']}: ₹{result['total']:,}."
        case "place_order" if result["placed"]:
            return f"Order placed: ₹{result['total']:,}."
        case "place_order":
            return f"Not placed yet: ₹{result['total']:,} needs a second yes."
        case "track_order" | "cancel_order":
            return f"Order status: {result['status']}."
        case "get_order_history":
            return f"Past orders read: {len(result['orders'])}."
        case "save_allergies":
            return f"Saved to your profile: {', '.join(result['allergens'])}."
        case _:
            return "Done."


_BLOCKED = re.compile(r"(?P<dish>.+) \(\w+\): (?P<why>.+?)(?:, which .+)?")


def failed_summary(tool: str, code: str, sentence: str) -> str:
    """One of our own errors. Its first sentence is fit to show."""
    blocked = _BLOCKED.fullmatch(sentence) if code in {"ALLERGEN_BLOCKED", "DIET_BLOCKED"} else None
    if blocked is None:
        return f"{sentence}."
    why = blocked["why"][0].lower() + blocked["why"][1:]
    done = "added" if tool == "add_to_cart" else "ordered"
    return f"Skipped: {why}. {blocked['dish']} was not {done}."


# --- the trace for the user ---


def without_secrets(value: Any) -> Any:
    """An input or result, fit to show: no confirmation ids and no tokens, wherever they are."""
    if isinstance(value, dict):
        return {k: without_secrets(v) for k, v in value.items() if "confirmation_id" not in k}
    if isinstance(value, list):
        return [without_secrets(item) for item in value]
    if isinstance(value, str) and re.search(r"\b(?:cnf|twg)_", value):
        return "(hidden)"
    return value
