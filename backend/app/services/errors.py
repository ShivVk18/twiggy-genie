"""Every business error, with the HTTP status the API gives it."""

STATUS = {
    "INVALID_QUANTITY": 422,
    "RESTAURANT_NOT_FOUND": 404,
    "DISH_NOT_FOUND": 404,
    "DISH_NOT_IN_CART": 404,
    "ORDER_NOT_FOUND": 404,
    "NO_ORDERS": 404,
    "CITY_MISSING": 409,
    "PROFILE_INCOMPLETE": 409,
    "DIET_BLOCKED": 409,
    "ALLERGEN_BLOCKED": 409,
    "RESTAURANT_CLOSED": 409,
    "DIFFERENT_RESTAURANT": 409,
    "OUT_OF_AREA": 409,
    "CART_EMPTY": 409,
    "INVALID_CONFIRMATION": 409,
    "CART_CHANGED": 409,
    "CANNOT_CANCEL": 409,
    "INVALID_MOVE": 409,
    "DISH_UNAVAILABLE": 409,
    "SCHEDULE_UNCLEAR": 422,
    "SCHEDULE_PAST": 409,
    "SCHEDULE_TOO_SOON": 409,
    "SCHEDULE_TOO_FAR": 409,
    "SCHEDULE_CLOSED": 409,
    "CANNOT_RESCHEDULE": 409,
}
# Only from /api/voice, so an assistant on /mcp never sees them.
VOICE_STATUS = {
    "NOTHING_HEARD": 422,
    "BAD_RECORDING": 422,
    "RECORDING_TOO_LARGE": 413,
    "VOICE_LIMIT": 429,
    "VOICE_BUSY": 429,
    "VOICE_UNAVAILABLE": 503,
}

# Only from /api/groups. There are no group tools on /mcp.
GROUP_STATUS = {
    "GROUP_NOT_FOUND": 404,
    "MEMBER_NOT_FOUND": 404,
    "LINK_NOT_VALID": 410,
    "HOST_ONLY": 403,
    "NOT_YOUR_ITEM": 403,
    "GROUP_EXISTS": 409,
    "GROUP_FULL": 409,
    "NAME_TAKEN": 409,
    "GROUP_LOCKED": 409,
    "GROUP_NOT_LOCKED": 409,
    "GROUP_CLOSED": 409,
    "GROUP_EMPTY": 409,
    "GROUP_ITEM_BLOCKED": 409,
}


class AppError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = (STATUS | VOICE_STATUS | GROUP_STATUS)[code]
