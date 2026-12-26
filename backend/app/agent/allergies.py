"""Allergies the user mentions in the chat, such as "no peanuts" or "allergic to soy".

Only words for our seven allergens count. What is found can only make the rules stricter, so an
unclear message is read as an allergy.
"""

import re

from app.services.profile import ALLERGEN_SPELLINGS, clean_allergens

_HINGLISH = {
    "mungfali": "peanut",
    "moongfali": "peanut",
    "moongphali": "peanut",
    "kaju": "tree_nut",
    "badam": "tree_nut",
    "doodh": "dairy",
    "anda": "egg",
}
_WORDS = {spelling.replace("_", " "): spelling for spelling in ALLERGEN_SPELLINGS} | _HINGLISH
# "No paneer" is usually about taste. Only "allergic to paneer" is about all dairy.
_FOODS = {"paneer", "cheese", "butter", "ghee", "curd"}


def _any_of(words: set[str]) -> str:
    # Longest first, so that "tree nuts" is not read as "nuts".
    choices = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
    return rf"\b(?:{choices})\b"


_ALLERGEN = _any_of(set(_WORDS))
_NAMED = _any_of(set(_WORDS) - _FOODS)
# Every repeat below has a limit. Without one, a long odd message could take minutes to check.
_AND = r" ?(?:, ?(?:and|or)\b|,|&|/|\band\b|\bor\b|\bnor\b|\baur\b|\bya\b) ?(?:no )?"


def _list(word: str) -> str:
    """One or more, and other single words between them: "no onions, garlic or peanuts"."""
    return rf"(?:(?:any|added) )?((?:\w{{1,20}}{_AND}){{0,3}}?{word}(?:{_AND}{word}){{0,10}})"


_NOT = r"(?:\bnot|\bno|n't|\bnever|\bwithout|\bno longer) (?:really |an? |any )?"
_DENIED = re.compile(
    # "not allergic to peanuts", "no allergy to soy", "no peanut allergy", "no problem with egg"
    rf"{_NOT}(?:have )?(?:an? |any )?"
    rf"(?:allerg\w+(?: (?:to|from) {_list(_ALLERGEN)})?|{_ALLERGEN} (?:allerg\w+|problem))"
)
_PATTERNS = [
    re.compile(pattern)
    for pattern in (
        rf"\b(?:allerg\w+|intoleran\w+) (?:to|from|of) {_list(_ALLERGEN)}",
        rf"\b(?:can't|cant|cannot|can not) (?:eat|have|take) {_list(_ALLERGEN)}",
        rf"({_ALLERGEN}(?:{_AND}{_ALLERGEN}){{0,10}}) (?:se )?(?:allerg|intoleran)",
        rf"\b(?:no|without|avoid|bina|skip) {_list(_NAMED)}",
        rf"({_NAMED}(?:{_AND}{_NAMED}){{0,10}}) (?:free|nahi|nahin|mat|ke bina)\b",
    )
]


def allergens_in(message: str) -> list[str]:
    text = " ".join(message.lower().replace("’", "'").replace("-", " ").split())
    text = _DENIED.sub(" . ", text)
    found = [
        _WORDS[word]
        for pattern in _PATTERNS
        for listed in pattern.findall(text)
        for word in re.findall(_ALLERGEN, listed)
    ]
    return clean_allergens(found)
