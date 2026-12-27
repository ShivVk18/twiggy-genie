"""Business errors as an AI should read them: the code, what happened, and what to do next."""

from mcp.server.mcpserver.exceptions import ToolError

from app.services.errors import AppError

# One for every code in app/services/errors.py. A test checks that none is missing.
NEXT_STEP = {
    "INVALID_QUANTITY": "Ask the user for a quantity in that range.",
    "RESTAURANT_NOT_FOUND": "Use a restaurant id from search_restaurants.",
    "DISH_NOT_FOUND": "Use a dish id from search_restaurants or get_menu.",
    "DISH_NOT_IN_CART": "Call view_cart to see what is in it, or add_to_cart to add the dish.",
    "ORDER_NOT_FOUND": "Check the id, or call track_order without one for the latest order.",
    "NO_ORDERS": "Tell the user. Use search_restaurants if they want to order.",
    "CITY_MISSING": "Ask the user to add it to their Twiggy Genie profile. No tool can do that.",
    "PROFILE_INCOMPLETE": "Ask the user to complete their Twiggy Genie profile. "
    "No tool can do that.",
    "DIET_BLOCKED": "This cannot be overridden. Offer the user a different dish.",
    "ALLERGEN_BLOCKED": "This cannot be overridden. Offer the user a different dish.",
    "RESTAURANT_CLOSED": "Offer the user another restaurant from search_restaurants.",
    "DIFFERENT_RESTAURANT": "Ask the user before calling clear_cart.",
    "OUT_OF_AREA": "Use search_restaurants, which returns only restaurants in the user's city.",
    "CART_EMPTY": "Add a dish with add_to_cart first.",
    "INVALID_CONFIRMATION": "Call preview_order, show the user the new bill and ask again. If you "
    "already called place_order, call track_order first: the order may exist.",
    "CART_CHANGED": "Call preview_order, show the user the new bill and ask again.",
    "CANNOT_CANCEL": "Tell the user it is too late to cancel.",
    "INVALID_MOVE": "Call track_order to see the order's status.",
    "DISH_UNAVAILABLE": "Offer the user a different dish.",
    "SCHEDULE_UNCLEAR": "Ask the user exactly this, and do not choose for them.",
    "SCHEDULE_PAST": "Tell the user, and ask for another time.",
    "SCHEDULE_TOO_SOON": "Tell the user. Offer a later time, or the order right away.",
    "SCHEDULE_TOO_FAR": "Tell the user, and ask for an earlier time.",
    "SCHEDULE_CLOSED": "Tell the user the opening hours, and ask for another time.",
    "CANNOT_RESCHEDULE": "Tell the user. If it can still be cancelled, offer that. Only after they "
    "agree, call cancel_order, add the dishes again and call preview_order with the new time.",
}


def tool_error(error: AppError) -> ToolError:
    return ToolError(f"{error.code}: {error.message.rstrip('.')}. {NEXT_STEP[error.code]}")
