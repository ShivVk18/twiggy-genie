"""When a scheduled order is delivered: reading the time, and the rules about it.

The time comes as people say it: "kal raat 8 baje", "Sunday 1 pm", "28 Dec 20:30". This code works
out the date, from the time in India now, and never the AI model. Anything with two meanings is
refused with a question, because a guess would bring the food at the wrong hour. Everything is
stored in UTC and shown in India's time.
"""

import re
from datetime import date, datetime, time, timedelta

from app.config import get_settings
from app.models import Restaurant
from app.services.errors import AppError
from app.services.geo import INDIA, in_open_hours

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = (
    *("January", "February", "March", "April", "May", "June", "July", "August", "September"),
    *("October", "November", "December"),
)


# --- showing a time ---


def _clock(hour: int, minute: int = 0) -> str:
    return f"{hour % 12 or 12}:{minute:02} {'am' if hour < 12 else 'pm'}"


def _day(day: date) -> str:
    return f"{DAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]} {day.year}"


def in_words(moment: datetime) -> str:
    """Monday, 28 December 2026, 8:00 pm IST"""
    local = moment.astimezone(INDIA)
    return f"{_day(local.date())}, {_clock(local.hour, local.minute)} IST"


# --- the rules ---


def earliest(now: datetime) -> datetime:
    return now + timedelta(minutes=get_settings().schedule_min_minutes)


def latest(now: datetime) -> datetime:
    return now + timedelta(days=get_settings().schedule_max_days)


def check_time(deliver_at: datetime, now: datetime) -> None:
    if deliver_at <= now:
        raise AppError(
            "SCHEDULE_PAST", f"{in_words(deliver_at)} has already passed. It is {in_words(now)} now"
        )
    if deliver_at < earliest(now):
        raise AppError(
            "SCHEDULE_TOO_SOON",
            f"{in_words(deliver_at)} is too soon to schedule. The earliest is "
            f"{get_settings().schedule_min_minutes} minutes from now, {in_words(earliest(now))}",
        )
    if deliver_at > latest(now):
        raise AppError(
            "SCHEDULE_TOO_FAR",
            f"{in_words(deliver_at)} is too far ahead. The latest is "
            f"{get_settings().schedule_max_days} days from now, {in_words(latest(now))}",
        )


def release_time(deliver_at: datetime, eta_minutes: int, now: datetime) -> datetime:
    """When the kitchen has to be told. It must still be ahead."""
    release_at = deliver_at - timedelta(minutes=eta_minutes)
    if release_at <= now:
        raise AppError(
            "SCHEDULE_TOO_SOON",
            f"{in_words(deliver_at)} is too soon. This order needs about {eta_minutes} minutes",
        )
    return release_at


def check_open_at(restaurant: Restaurant, moment: datetime) -> None:
    """Always checked for a scheduled order, also while ENFORCE_OPEN_HOURS is off."""
    if not restaurant.is_open:
        raise AppError("RESTAURANT_CLOSED", f"{restaurant.name} is closed")
    if not in_open_hours(restaurant, moment):
        opens, closes = restaurant.opens_at, restaurant.closes_at
        raise AppError(
            "SCHEDULE_CLOSED",
            f"{restaurant.name} is closed at {in_words(moment)}. It is open from "
            f"{_clock(opens.hour, opens.minute)} to {_clock(closes.hour, closes.minute)}",
        )


# --- reading a time ---

NO_SUCH_DATE = "That date does not exist. Please say the day and the time again"

_NUMBERS = {
    **dict(one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10),
    **dict(eleven=11, twelve=12, ek=1, do=2, teen=3, char=4, chaar=4, paanch=5, panch=5, chhe=6),
    **dict(che=6, chhah=6, saat=7, aath=8, ath=8, nau=9, das=10, dus=10, gyarah=11),
    **dict(gyara=11, barah=12, bara=12),
}
# Speech arrives in Hindi letters too. These words become the ones below before anything is read.
_HINDI = {
    **{"कल": "kal", "आज": "aaj", "परसों": "parso", "परसो": "parso", "अभी": "abhi", "बजे": "baje"},
    **{"सुबह": "subah", "सवेरे": "subah", "दोपहर": "dopahar", "शाम": "shaam", "रात": "raat"},
    **{"एक": "ek", "दो": "do", "तीन": "teen", "चार": "char", "पांच": "paanch", "पाँच": "paanch"},
    **{"छह": "chhe", "छः": "chhe", "छे": "chhe", "सात": "saat", "आठ": "aath", "नौ": "nau"},
    **{"दस": "das", "ग्यारह": "gyarah", "बारह": "barah", "साढ़े": "sadhe", "साढे": "sadhe"},
    **{"सवा": "sava", "पौने": "paune", "डेढ़": "dedh", "ढाई": "dhai", "घंटे": "ghante"},
    **{"घंटा": "ghanta", "मिनट": "minute", "बाद": "baad", "में": "mein", "को": "ko"},
    **{"सोमवार": "somvar", "मंगलवार": "mangalvar", "बुधवार": "budhvar", "गुरुवार": "guruvar"},
    **{"शुक्रवार": "shukravar", "शनिवार": "shanivar", "रविवार": "ravivar", "या": "ya", "से": "se"},
}
_WEEKDAYS = {
    word: number
    for number, words in enumerate(
        (
            "monday mon somvar somwar",
            "tuesday tue tues mangalvar mangalwar",
            "wednesday wed budhvar budhwar",
            "thursday thu thur thurs guruvar guruwar veervar",
            "friday fri shukravar shukrawar shukrvar",
            "saturday sat shanivar shaniwar",
            "sunday sun ravivar raviwar itvar itwar",
        )
    )
    for word in words.split()
}
_MONTH_NUMBERS = {
    form: number
    for number, name in enumerate(MONTHS, 1)
    for form in {name.lower(), name.lower()[:3]}
} | {"sept": 9}
_PARTS = {
    "morning": r"morning|subah|savere|breakfast",
    "afternoon": r"afternoon|dopahar|dopaher|dopehar|lunch",
    "evening": r"evening|shaam|sham",
    "night": r"night|tonight|raat|rat|dinner",
}
_NOW = re.compile(
    r"(?:deliver (?:it )?)?(?:right )?(?:now|abhi|immediately|asap|as soon as possible|jaldi)"
)


def _any(words) -> str:
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


_N = rf"(?:\d{{1,2}}|{_any(_NUMBERS)})"
_AMPM = r"(?:am|pm)"
_RELATIVE = re.compile(
    rf"\b(?:in|after) (\d{{1,4}}|{_any(_NUMBERS)}|an?|half an) (minute|hour)s?\b"
    rf"|\b(\d{{1,4}}|{_any(_NUMBERS)}) (minute|min|hour|ghanta|ghante)s? "
    r"(?:baad|mein|me|later|from now)\b"
)
# Two times, and only one can be meant: "7 to 8 pm", "8 ya 9 baje", "7-8 pm".
_RANGE = re.compile(
    rf"\b{_N}(?::\d\d)? ?(?:{_AMPM}|baje)? ?(?:-|to|till|until|se|ya|or|and|aur) ?"
    rf"{_N}(?::\d\d)? ?(?:{_AMPM}|baje|o'?clock)(?!\w)"
)
_HALVES = {"sadhe": 30, "saadhe": 30, "sava": 15, "sawa": 15, "paune": -15}
_MARKED = [
    re.compile(pattern)
    for pattern in (
        rf"\b(?P<add>{_any(_HALVES)}) (?P<h>{_N})(?: ?(?P<ap>{_AMPM})\b| ?baje)?",
        r"\b(?P<fixed>dedh|dhai) baje",
        rf"\b(?P<rel>half past|quarter past|quarter to) (?P<h>{_N})(?: ?(?P<ap>{_AMPM})\b| ?baje)?",
        rf"\b(?P<h>\d{{1,2}}):(?P<m>\d\d)(?: ?(?P<ap>{_AMPM})\b)?",
        rf"\b(?P<h>\d{{1,2}})\.(?P<m>\d\d) ?(?:(?P<ap>{_AMPM})\b|baje)",
        rf"\b(?P<h>{_N}) ?(?:(?P<ap>{_AMPM})\b|baje|o'?clock)",
    )
]
_LOOSE = re.compile(rf"\bat (?P<h>{_N})\b|(?<![\d/])\b(?P<h2>\d{{1,2}})\b(?![\d/])")
_ISO = re.compile(r"\d{4}-\d\d-\d\d[t ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:z|[+-]\d\d:?\d\d)?")
_MONTH = _any(_MONTH_NUMBERS)
_DATES = [
    re.compile(pattern)
    for pattern in (
        r"\b(?P<y>\d{4})-(?P<mo>\d\d)-(?P<d>\d\d)\b",
        r"\b(?P<d>\d{1,2})/(?P<mo>\d{1,2})(?:/(?P<y>\d{4}))?\b",
        rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)? (?:of )?(?P<mo>{_MONTH})\b(?: (?P<y>\d{{4}})\b)?",
        rf"\b(?P<mo>{_MONTH}) (?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?!:)(?: (?P<y>\d{{4}})\b)?",
    )
]


def _unclear(message: str) -> AppError:
    return AppError("SCHEDULE_UNCLEAR", message)


def _plain(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"[\u0900-\u0963]+", lambda word: _HINDI.get(word[0], word[0]), text)
    text = re.sub(r"(?<![a-z])([ap])\.? ?m\b\.?", r"\1m", text)
    text = re.sub(r"\bgood (?:morning|afternoon|evening|night)\b", " ", text)
    text = re.sub(r"₹ ?[\d,.]+", " ", text)  # money is not a time
    text = re.sub(r"[,;!?()]|\.(?!\d)", " ", text)
    return " ".join(text.split())


def _number(word: str) -> int:
    return int(word) if word.isdecimal() else _NUMBERS[word]


def _take(patterns: list[re.Pattern], text: str) -> tuple[list[re.Match], str]:
    """Every match, and the text without them, so that a part is never read twice."""
    found = []
    for pattern in patterns:
        found += pattern.finditer(text)
        text = pattern.sub(" | ", text)
    return found, text


def _dates(text: str, today: date) -> tuple[set[date], str]:
    """Every day that is named. "kal" can be yesterday or tomorrow: for an order it is tomorrow."""
    found: set[date] = set()
    matches, text = _take(_DATES, text)
    for match in matches:
        month = match["mo"]
        month = int(month) if month.isdecimal() else _MONTH_NUMBERS[month]
        try:
            day = date(int(match["y"] or today.year), month, int(match["d"]))
            # In December, "2 January" is next year. A day that has just passed stays in the past.
            if not match["y"] and (today - day).days > 180:
                day = day.replace(year=today.year + 1)
        except ValueError:
            raise _unclear(
                "That date does not exist. Please say the day and the time again"
            ) from None
        found.add(day)

    words = (
        (r"\bday after tomorrow\b|\bparson?\b", 2),
        (r"\btomorrow\b|\btmrw\b|\bkal\b", 1),
        (r"\btoday\b|\btonight\b|\baaj\b|\bthis (?=morning|afternoon|evening|night)", 0),
        (r"\byesterday\b", -1),
    )
    for pattern, days in words:
        text, count = re.subn(
            pattern, " night | " if days == 0 and "tonight" in text else " | ", text
        )
        if count:
            found.add(today + timedelta(days=days))
    for match in re.finditer(rf"\b(?:(last|next) )?({_any(_WEEKDAYS)})\b", text):
        ahead = (_WEEKDAYS[match[2]] - today.weekday()) % 7
        if match[1] == "last":
            ahead = ahead - 7
        elif match[1] == "next" and ahead == 0:
            ahead = 7
        found.add(today + timedelta(days=ahead))
    return found, text


def _hour(match: re.Match) -> tuple[int, int, str | None]:
    """The hour and minute as they were said, and am or pm if that was said too."""
    named = match.groupdict()
    if fixed := named.get("fixed"):
        return (1 if fixed == "dedh" else 2), 30, None
    hour, minute = _number(named["h"]), int(named.get("m") or 0)
    shift = _HALVES.get(named.get("add") or "", 0)
    shift += {"half past": 30, "quarter past": 15, "quarter to": -15}.get(named.get("rel") or "", 0)
    if shift < 0:
        hour, minute = (hour - 1 or 12), 60 + shift
    else:
        minute += shift
    return hour, minute, named.get("ap")


def _which_half(hour: int, minute: int, ampm: str | None, part: str | None) -> int | None:
    """The hour from 0 to 23. None when it could be either half of the day."""
    if minute > 59 or hour > 23 or (ampm and hour == 0):
        raise _unclear("That is not a time on the clock. Please say the day and the time again")
    if hour > 12 or hour == 0:
        if ampm == "am":
            raise _unclear("That is not a time on the clock. Please say the day and the time again")
        return hour
    fits = {
        "morning": {h: h for h in range(3, 12)},
        "afternoon": {11: 11, 12: 12} | {h: h + 12 for h in range(1, 6)},
        "evening": {h: h + 12 for h in range(4, 12)},
        "night": {h: h + 12 for h in range(6, 12)} | {12: 0} | {h: h for h in range(1, 5)},
    }
    by_part = fits[part].get(hour) if part else None
    if ampm is None:
        return by_part
    by_ampm = hour % 12 + (12 if ampm == "pm" else 0)
    if by_part not in {None, by_ampm}:  # "8 am at night"
        raise _unclear("Please say the day and the time again. Its two parts do not fit together")
    return by_ampm


def read_time(said: str | None, now: datetime) -> datetime | None:
    """The moment that was said, in UTC. None means right away. Whether it is allowed is not
    decided here: that is check_time.
    """
    if said is None:
        return None
    text = _plain(said)
    if _NOW.fullmatch(text):
        return None
    try:
        return _read(text, now.astimezone(INDIA)).astimezone(now.tzinfo)
    except OverflowError:
        raise _unclear(NO_SUCH_DATE) from None


def _read(text: str, now: datetime) -> datetime:
    today = now.date()
    if _ISO.fullmatch(text):
        try:
            moment = datetime.fromisoformat(text.upper())
        except ValueError:
            raise _unclear(
                "That date does not exist. Please say the day and the time again"
            ) from None
        return moment if moment.tzinfo else moment.replace(tzinfo=INDIA)
    if re.search(r"\b(?:every|daily|roz|har)\b", text):
        raise _unclear("Only one order at a time can be scheduled, not a repeating one")
    if relative := _RELATIVE.findall(text):
        if len(relative) > 1:
            raise _unclear("Please say one day and one exact time. There is more than one in that")
        amount, unit = relative[0][:2] if relative[0][0] else relative[0][2:]
        if amount == "half an":
            minutes = 30
        else:
            minutes = 1 if amount in {"a", "an"} else _number(amount)
            minutes *= 1 if unit.startswith("min") else 60
        # Seconds would only look odd on the bill. Rounded up, so it is never sooner than asked.
        return (now + timedelta(minutes=minutes, seconds=59)).replace(second=0, microsecond=0)

    today_said = re.search(r"\b(?:today|aaj)\b", text)
    tonight = bool(re.search(r"\btonight\b|\b(?:aaj|this) (?:ki )?(?:raat|rat|night)\b", text))
    days, text = _dates(text, today)
    if len(days) > 1:
        raise _unclear("Please say one day and one exact time. There is more than one in that")
    day = next(iter(days), None)
    on = f" on {_day(day)}" if day else ""
    if _RANGE.search(text):
        raise _unclear("Please say one day and one exact time. There is more than one in that")

    midnight = bool(re.search(r"\bmidnight\b", text))
    text = re.sub(r"\b(?:12 )?midnight\b", " 12 am ", text)
    text = re.sub(r"\b(?:12 )?noon\b", " 12 pm ", text)
    named = [part for part, words in _PARTS.items() if re.search(rf"\b(?:{words})\b", text)]
    clocks, rest = _take(_MARKED, text)
    if not clocks:
        clocks = list(_LOOSE.finditer(rest))
    times = {
        _hour(c) if "h2" not in c.groupdict() else (_number(c["h"] or c["h2"]), 0, None)
        for c in clocks
    }
    if not times:
        raise _unclear(f"Please say the exact time for the delivery{on}")
    if len(times) > 1 or len(named) > 1:
        raise _unclear("Please say one day and one exact time. There is more than one in that")

    said_hour, minute, ampm = times.pop()
    part = named[0] if named else None
    hour = _which_half(said_hour, minute, ampm, part)
    if hour is None:
        clock = f"{said_hour}:{minute:02}"
        halves = "at midnight or at noon" if said_hour == 12 else "in the morning or in the evening"
        raise _unclear(f"Please say whether you mean {clock} {halves}{on}")

    # The hours after midnight belong to the night before, in the way people speak.
    small_hours = hour < 5 and (part == "night" or midnight)
    if small_hours and day is not None and not (day == today and (tonight or midnight)):
        after = day + timedelta(days=1)
        raise _unclear(
            f"Please say whether you mean {_clock(hour, minute)} on {_day(day)} or on {_day(after)}"
        )
    moment = datetime.combine(day or today, time(hour, minute), INDIA)
    if moment <= now and hour < 5 and (day is None or small_hours):
        moment += timedelta(days=1)  # "1 am", said in the evening, is the one that comes next
    if (
        moment <= now
        and day == today
        and not today_said
        and re.search(rf"\b(?:{_any(_WEEKDAYS)})\b", text)
    ):
        moment += timedelta(days=7)  # "Sunday 1 pm", said on a Sunday at 5 pm
    return moment


# --- what the chat needs to know ---

_SAYS_HALF = re.compile(
    rf"\d ?{_AMPM}\b|\b(?:{_any(_NUMBERS)}) {_AMPM}\b|\b(?:midnight|noon)\b"
    rf"|\b(?:1[3-9]|2[0-3]|00):\d\d\b|\b(?:1[3-9]|2[0-3]) baje\b"
    rf"|\b(?:{'|'.join(_PARTS.values())})\b"
)
_LATER = re.compile(
    rf"\b{_N}(?:[:.]\d\d)? ?(?:{_AMPM}|baje|o'?clock)\b"
    r"|\btomorrow\b|\bschedule\b|\b\d{1,2}:\d\d\b"
)


def says_which_half(text: str) -> bool:
    """Does it say morning or evening in any way? If the user did not, nobody may add it."""
    return _SAYS_HALF.search(_plain(text)) is not None or _ISO.fullmatch(_plain(text)) is not None


def asks_for_later(message: str) -> bool:
    """Does this chat message name a time for the delivery?"""
    return _LATER.search(_plain(message)) is not None
