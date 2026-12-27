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
    # As speech models have written it.
    "mungphali": "peanut",
    "moonfali": "peanut",
    "munfali": "peanut",
    "moomfali": "peanut",
    "mumfali": "peanut",
    "kaju": "tree_nut",
    "kajoo": "tree_nut",
    "kaaju": "tree_nut",
    "badam": "tree_nut",
    "doodh": "dairy",
    "anda": "egg",
    "ande": "egg",
}
# Written as two words, or too short for _correct below.
_MISSPELLED = {
    "pea nut": "peanut",
    "pea nuts": "peanut",
    "pinut": "peanut",
    "pinuts": "peanut",
    "peenutts": "peanut",
    "egs": "egg",
}
# Speech arrives in Hindi letters too. These words become the ones above before anything is checked.
_HINDI = {
    "मूंगफली": "mungfali",
    "मूँगफली": "mungfali",
    "मुंगफली": "mungfali",
    "पीनट": "peanut",
    "काजू": "kaju",
    "बादाम": "badam",
    "नट्स": "nuts",
    "दूध": "doodh",
    "डेयरी": "dairy",
    "पनीर": "paneer",
    "अंडा": "anda",
    "अंडे": "anda",
    "अण्डा": "anda",
    "अण्डे": "anda",
    "सोया": "soy",
    "ग्लूटेन": "gluten",
    "एलर्जी": "allergy",
    "एलर्जिक": "allergic",
    "अलर्जी": "allergy",
    "से": "se",
    "और": "aur",
    "या": "ya",
    "बिना": "bina",
    "के": "ke",
    "नहीं": "nahi",
    "नही": "nahi",
    "मत": "mat",
    "नो": "no",
}
_WORDS = {spelling.replace("_", " "): spelling for spelling in ALLERGEN_SPELLINGS}
_WORDS |= _HINGLISH | _MISSPELLED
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


# What a misspelled word may have been meant to be. Short words are left out: too much is near them.
_ALLERGY = ("allergic", "allergy", "allergies", "intolerant", "intolerance")
_CORRECT = (*_ALLERGY, *(w for w in _WORDS if len(w) >= 5 and w.isalpha() and w not in _MISSPELLED))
# Real words that are a letter or two away from those: "no carbs" is not "no crabs".
_REAL = set(
    "batter better bitter butler cutter gutter mutter nutter putter utter "
    "cabs carbs crags craps cribs grabs scrabs airy daily daisy fairy hairy "
    "brawn drawn pawn pawns cheat heat what whet selfish tolerant tolerance losers alley "
    # Hindi: big, body, change, bottle gourd, work, side
    "bada badan badal kadam adam doodhi kaaj kaaja baaju".split()
)


def _distance(a: str, b: str) -> int:
    """How many letters to add, drop, change or swap with the next one."""
    before, row = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y)))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[j] = min(row[j], older[j - 2] + 1)
    return row[-1]


def _correct(word: str) -> str:
    """The known word this was meant to be, or the word itself."""
    if len(word) < 4 or word in _WORDS or word in _REAL or word.startswith(("allerg", "intoleran")):
        return word
    best, correct = 3, word
    for known in _CORRECT:
        # Two wrong letters only in a long food, or "plants" would be "peanuts".
        two = known in _ALLERGY or (len(known) >= 8 and known[0] == word[0])
        most = 2 if two else 1
        if abs(len(known) - len(word)) <= most:
            distance = _distance(word, known)
            if distance <= most and distance < best:
                best, correct = distance, known
    return correct


def allergens_in(message: str) -> list[str]:
    text = " ".join(message.lower().replace("’", "'").replace("-", " ").split())
    text = re.sub(r"[\u0900-\u0963]+", lambda word: _HINDI.get(word[0], word[0]), text)
    text = re.sub(r"\b[a-z]+\b", lambda word: _correct(word[0]), text)
    text = _DENIED.sub(" . ", text)
    found = [
        _WORDS[word]
        for pattern in _PATTERNS
        for listed in pattern.findall(text)
        for word in re.findall(_ALLERGEN, listed)
    ]
    return clean_allergens(found)
