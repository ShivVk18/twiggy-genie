"""Diet and allergy rules. They hold for every caller: the API now, MCP and the AI agent later.

There is no way to switch them off: no flag, no admin mode, no "I accept the risk".
"""

import logging
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from app.models import Dish, User
from app.services.errors import AppError
from app.services.profile import ALLERGENS

logger = logging.getLogger(__name__)

VEG_TYPES = {"veg", "egg", "nonveg"}
VEG_TYPES_FOR_DIET = {"veg": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": VEG_TYPES}


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    code: str | None = None
    message: str | None = None


ALLOWED = Verdict(allowed=True)


def _blocked(code: str, message: str) -> Verdict:
    return Verdict(allowed=False, code=code, message=message)


def check_dish(user: User, dish: Dish) -> Verdict:
    """May this user eat this dish? Uses only its arguments. Anything unclear is refused."""
    if user.diet is None:
        return _blocked("PROFILE_INCOMPLETE", "Add your diet to your profile first")

    allergies = set(user.allergens)
    found = [allergen for allergen in ALLERGENS if allergen in allergies & set(dish.allergens)]
    if found:
        return _blocked(
            "ALLERGEN_BLOCKED", f"Contains {' and '.join(found)}, which is in your allergies"
        )
    if allergies and (allergies | set(dish.allergens)) - set(ALLERGENS):
        # A name we do not know could be another word for one of the user's allergies.
        return _blocked("ALLERGEN_BLOCKED", "Its allergens could not be checked against yours")

    if dish.veg_type not in VEG_TYPES:
        return _blocked("DIET_BLOCKED", "It is not known whether this dish is vegetarian")
    if user.diet == "jain":
        fits = dish.jain_friendly is True
    else:
        fits = dish.veg_type in VEG_TYPES_FOR_DIET.get(user.diet, set())
    if not fits:
        return _blocked("DIET_BLOCKED", f"Does not fit your {user.diet} diet")
    return ALLOWED


def require_allowed(user: User, dish: Dish, where: str) -> None:
    """Stop here when the dish is blocked."""
    verdict = check_dish(user, dish)
    if not verdict.allowed:
        log_blocks(user, where, [(dish, verdict)])
        raise AppError(verdict.code, f"{dish.name} ({dish.id}): {verdict.message}")


def require_without(user: User, dish: Dish, allergens: Collection[str], where: str) -> None:
    """Allergens to avoid just this once, on top of the profile. It can only refuse more."""
    found = [allergen for allergen in dish.allergens if allergen in allergens]
    if found:
        verdict = _blocked(
            "ALLERGEN_BLOCKED", f"Contains {' and '.join(found)}, which you asked to avoid"
        )
        log_blocks(user, where, [(dish, verdict)])
        raise AppError(verdict.code, f"{dish.name} ({dish.id}): {verdict.message}")


def log_blocks(user: User, where: str, blocks: Iterable[tuple[Dish, Verdict]]) -> None:
    """One line per request, with ids and codes only."""
    dishes = " ".join(f"{dish.id}:{verdict.code}" for dish, verdict in blocks)
    if dishes:
        logger.info("Blocked in %s: user=%s dishes=%s", where, user.id, dishes)
