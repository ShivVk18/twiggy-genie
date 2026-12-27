"""Shows what voice used today, and what it cost: uv run python -m scripts.voice_usage"""

from sqlmodel import Session

from app.config import get_settings
from app.db import engine
from app.voice import usage

NAMES = {"stt": "Speech to text", "tts": "Text to speech"}


def report(session: Session) -> str:
    settings = get_settings()
    rows = usage.today(session)
    used = {"stt": 0.0, "tts": 0}
    lines = [f"Voice on {usage.day_start():%d %B %Y} (India time)", ""]
    lines.append(f"{'':16}{'provider':10}{'done':>6}{'failed':>8}{'amount':>18}{'cost':>10}")
    for kind, provider, done, failed, amount, rupees in rows:
        used[kind] += amount if kind == "stt" else done
        size = f"{amount / 60:.1f} minutes" if kind == "stt" else f"{amount:.0f} characters"
        cost = f"₹{rupees:.2f}"
        lines.append(f"{NAMES[kind]:16}{provider:10}{done:>6}{failed:>8}{size:>18}{cost:>10}")
    if not rows:
        lines.append("Nothing yet.")
    lines += [
        "",
        f"Total cost: ₹{sum(row[-1] for row in rows):.2f} (an estimate, without tax)",
        f"Minutes heard: {used['stt'] / 60:.1f} of {settings.voice_stt_minutes_per_day:g}",
        f"Replies spoken: {used['tts']} of {settings.voice_tts_replies_per_day}",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    with Session(engine) as session:
        print(report(session))
