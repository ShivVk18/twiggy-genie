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
}


class AppError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = STATUS[code]
