"""Voice on the server, with fake providers: no request leaves this computer."""

import base64
import json
import os
import subprocess
import sys

import httpx2
import pytest
from sqlmodel import select, update

from app.agent.allergies import allergens_in
from app.agent.yes import is_clear_yes
from app.config import BACKEND_DIR, Settings, get_settings
from app.main import app
from app.models import Message, VoiceUse
from app.voice import spoken
from app.voice.providers import (
    HINTS,
    PROMPT,
    GroqTranscriber,
    ProviderBusy,
    ProviderFailed,
    SarvamTranscriber,
    SarvamVoice,
    transcribers,
)
from scripts.voice_usage import report
from tests.helpers import Shopper, fails
from tests.test_chat import PLACE, Chat, add, order_count
from tests.voices import SILENCE, FakeEars, FakeVoice, use, wav


@pytest.fixture
def shopper(client, session):
    yield Shopper(client, session)
    app.dependency_overrides.clear()


@pytest.fixture
def chat(url, client, session):
    yield Chat(url, Shopper(client, session, budget=5000))
    app.dependency_overrides.clear()


def hear(shopper, body=None):
    return shopper.call("POST", "/voice/transcribe", content=wav() if body is None else body)


def speak(shopper, message_id):
    return shopper.call("POST", "/voice/speak", json={"message_id": message_id})


def uses(session):
    session.rollback()
    rows = session.exec(select(VoiceUse).order_by(VoiceUse.id)).all()
    return [(row.kind, row.provider, row.ok) for row in rows]


# --- speech to text ---


def test_what_was_said_comes_back_and_is_not_sent_or_saved(shopper, session):
    use([FakeEars(" ek paneer\n dosa ")])
    response = hear(shopper)
    assert response.status_code == 200 and response.json() == {"text": "ek paneer dosa"}
    assert uses(session) == [("stt", "sarvam", True)]
    assert session.exec(select(Message)).all() == []
    columns = set(VoiceUse.model_fields)
    assert columns == {
        *("id", "user_id", "kind", "provider", "is_fallback", "amount", "cost_rupees", "ok"),
        "created_at",
    }


def test_silence_never_reaches_a_provider(shopper, session):
    ears = FakeEars("Thank you for watching!")
    use([ears])
    for quiet in (wav(3, SILENCE), wav(3, 0.004), wav(0)):
        assert fails(hear(shopper, quiet), "NOTHING_HEARD", 422)
    assert ears.calls == 0 and uses(session) == []


@pytest.mark.parametrize("nothing", ["", " ", "...", "।"])
def test_no_words_means_nothing_heard(shopper, nothing):
    use([FakeEars(nothing)])
    assert fails(hear(shopper), "NOTHING_HEARD", 422)


def test_the_size_limit(shopper):
    ears = FakeEars("hello")
    use([ears])
    assert hear(shopper, wav(30)).status_code == 200
    assert fails(hear(shopper, wav(31)), "RECORDING_TOO_LARGE", 413)
    assert fails(hear(shopper, b"x" * 5_000_000), "RECORDING_TOO_LARGE", 413)
    assert ears.calls == 1


@pytest.mark.parametrize(
    "body", [b"", b"RIFF", b"\x1aE\xdf\xa3 webm", wav(rate=8000), wav(channels=2)]
)
def test_only_our_own_kind_of_recording(shopper, body):
    use([FakeEars("hello")])
    assert fails(hear(shopper, body), "BAD_RECORDING", 422)


def test_everything_needs_a_login(client):
    ears, voice = FakeEars("hello"), FakeVoice()
    use([ears], voice)
    assert client.post("/api/voice/transcribe", content=wav()).status_code == 401
    assert client.post("/api/voice/speak", json={"message_id": 1}).status_code == 401
    assert client.get("/api/voice/lines/order_placed").status_code == 401
    assert ears.calls == 0 and voice.said == []
    app.dependency_overrides.clear()


@pytest.mark.parametrize("error", [ProviderFailed(), ProviderBusy()])
def test_groq_is_used_when_sarvam_fails(shopper, session, error):
    use([FakeEars(error), FakeEars("dosa", name="groq")])
    assert hear(shopper).json() == {"text": "dosa"}
    assert uses(session) == [("stt", "sarvam", False), ("stt", "groq", True)]


def test_when_both_fail_the_user_is_told_to_type(shopper):
    use([FakeEars(ProviderFailed()), FakeEars(ProviderBusy(), name="groq")])
    assert fails(hear(shopper), "VOICE_BUSY", 429)
    use([FakeEars(ProviderFailed()), FakeEars(ProviderFailed(), name="groq")])
    assert fails(hear(shopper), "VOICE_UNAVAILABLE", 503)
    use([])  # no keys
    assert fails(hear(shopper), "VOICE_UNAVAILABLE", 503)


# --- limits ---


def test_the_daily_minutes_are_for_everybody_together(shopper, client, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_stt_minutes_per_day", 0.5)
    ears = FakeEars("hello")
    use([ears])
    assert hear(shopper, wav(20)).status_code == 200
    other = Shopper(client, session)
    assert fails(hear(other, wav(11)), "VOICE_LIMIT", 429)
    assert hear(other, wav(10)).status_code == 200
    assert ears.calls == 2
    # Yesterday's do not count.
    session.exec(update(VoiceUse).values(created_at=spoken_yesterday()))
    session.commit()
    assert hear(other, wav(20)).status_code == 200


def spoken_yesterday():
    from datetime import timedelta

    from app.voice.usage import day_start

    return day_start() - timedelta(seconds=1)


def test_the_hourly_limit_is_for_each_user(shopper, client, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "voice_stt_per_user_hour", 2)
    # A request with a fallback counts once, and a failed one counts too.
    use([FakeEars(ProviderFailed()), FakeEars("a", ProviderFailed(), "b", name="groq")])
    assert hear(shopper).status_code == 200
    assert hear(shopper).status_code == 503
    assert fails(hear(shopper), "VOICE_LIMIT", 429)
    assert hear(Shopper(client, session)).status_code == 200


def test_the_limits_hold_after_a_restart(shopper, session):
    use([FakeEars("hello")])
    assert hear(shopper, wav(20)).status_code == 200
    # A new process, which has nothing in its memory.
    code = """
import sys
from uuid import UUID
from sqlmodel import Session
from app.db import engine
from app.services.errors import AppError
from app.voice import usage
with Session(engine) as session:
    try:
        usage.start(session, UUID(sys.argv[1]), "stt", "sarvam", 20, 0)
        print("allowed")
    except AppError as error:
        print(error.code)
"""

    def restarted(**limits):
        return subprocess.run(
            [sys.executable, "-c", code, str(shopper.user.id)],
            cwd=BACKEND_DIR,
            env=os.environ | limits,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    assert restarted(VOICE_STT_MINUTES_PER_DAY="0.5") == "VOICE_LIMIT"
    assert restarted(VOICE_STT_PER_USER_HOUR="1") == "VOICE_LIMIT"
    assert restarted(VOICE_STT_MINUTES_PER_DAY="1") == "allowed"


# --- text to speech ---


def test_only_genies_messages_to_this_user_can_be_spoken(chat, client, session):
    voice = FakeVoice()
    use(voice=voice)
    chat.say("tell me a secret", "The secret is dosa.")
    reply, asked = chat.last("done")["reply_id"], chat.last("done")["message_id"]
    stranger = Shopper(client, session)
    assert speak(stranger, reply).status_code == 404
    assert speak(chat.shopper, asked).status_code == 404  # the user's own words
    assert speak(chat.shopper, reply + 1000).status_code == 404
    free = chat.shopper.call("POST", "/voice/speak", json={"text": "read my book"})
    both = chat.shopper.call("POST", "/voice/speak", json={"message_id": reply, "text": "book"})
    assert (free.status_code, both.status_code) == (422, 422)
    assert chat.shopper.call("GET", "/voice/lines/my_own_words").status_code == 422
    assert voice.said == []
    response = speak(chat.shopper, reply)
    assert response.status_code == 200 and response.headers["content-type"] == "audio/mpeg"
    assert voice.said == ["The secret is dosa."]


def test_the_browsers_voice_takes_over(chat, session, monkeypatch):
    chat.say("hello", "The dosa is ₹1,249.")
    reply = chat.last("done")["reply_id"]
    instead = {"text": "The dosa is 1249 rupees.", "language": "en-IN"}
    for voice in (FakeVoice(ProviderFailed()), FakeVoice(ProviderBusy()), None):
        use(voice=voice)
        response = speak(chat.shopper, reply)
        assert response.status_code == 200 and response.json() == instead
    assert uses(session) == [("tts", "sarvam", False)] * 2
    voice = FakeVoice()
    use(voice=voice)
    monkeypatch.setattr(get_settings(), "voice_tts_replies_per_day", 1)
    assert speak(chat.shopper, reply).headers["content-type"] == "audio/mpeg"
    assert speak(chat.shopper, reply).json() == instead
    assert len(voice.said) == 1


def test_a_fixed_line_is_made_once_for_everybody(shopper, client, session):
    voice = FakeVoice()
    use(voice=voice)
    first = shopper.call("GET", "/voice/lines/nothing_heard")
    again = Shopper(client, session).call("GET", "/voice/lines/nothing_heard")
    assert first.content == again.content and first.headers["content-type"] == "audio/mpeg"
    assert voice.said == ["I didn't hear anything."]
    assert len(uses(session)) == 1


# --- a yes that was spoken ---


def test_the_bill_is_said_before_each_of_two_yes_answers(chat, session):
    """Above ₹2,000. Spoken text goes to the same place as typed text, without `confirm`."""
    voice = FakeVoice()
    use(voice=voice)
    chat.say("six dosas", add(quantity=6), "That is ₹2,058. Shall I place it?")
    speak(chat.shopper, chat.last("done")["reply_id"])
    dish = chat.last("preview")["items"][0]["name"]
    restaurant = chat.last("preview")["restaurant"]["name"]
    for part in (restaurant, f"6 {dish}", "2058 rupees", "Shall I place the order?"):
        assert part in voice.said[0]

    chat.say("Yes.", PLACE, "This is a large order. Are you sure?")
    assert order_count(session) == 0
    speak(chat.shopper, chat.last("done")["reply_id"])
    for part in ("large order", restaurant, f"6 {dish}", "2058 rupees", "yes once more"):
        assert part in voice.said[1]
    # An unclear answer is not the second yes.
    chat.say("Yes, but which one?", PLACE, "Shall I place it?")
    assert order_count(session) == 0

    chat.say("Haan, order kar do.", PLACE, "It is on its way, order 1234.")
    assert order_count(session) == 1
    speak(chat.shopper, chat.last("done")["reply_id"])
    assert voice.said[2] == "Order placed." and all(len(said) <= 200 for said in voice.said)


def test_a_bill_that_is_no_longer_open_is_not_offered_again(chat):
    voice = FakeVoice()
    use(voice=voice)
    chat.say("dosa", add(), "One dosa, ₹343.")
    old = chat.last("done")["reply_id"]
    chat.say("yes", PLACE, "Done.")
    speak(chat.shopper, old)
    assert voice.said == ["One dosa, 343 rupees."]


@pytest.mark.parametrize("said", ["Yes.", "Haan, order kar do.", "हाँ।", "हां, ऑर्डर कर दो।"])
def test_a_clear_spoken_yes(said):
    assert is_clear_yes(said)


@pytest.mark.parametrize(
    "said", ["Yes?", "Yes, sir, two.", "हाँ, दो कर दो।", "Yes yes no.", "Guess."]
)
def test_an_unclear_spoken_yes(said):
    assert not is_clear_yes(said)


@pytest.mark.parametrize(
    "said, found",
    [
        ("मुझे मूंगफली से एलर्जी है।", ["peanut"]),
        ("Mujhe moongphali se allergy hai, paneer dosa chahiye.", ["peanut"]),  # Sarvam
        ("मुझे moonfali से allergy है, paneer, dosa, चाहिए.", ["peanut"]),  # Groq
        ("डोसा, बिना काजू और दूध के", ["tree_nut", "dairy"]),
        ("मुझे काजू कतली चाहिए", []),
    ],
)
def test_allergies_in_spoken_hindi(said, found):
    assert allergens_in(said) == found


# --- what is said ---


@pytest.mark.parametrize(
    "text, said",
    [
        ("It is ₹249.", "It is 249 rupees."),
        ("**Dosa** (D0001) is ₹1,249 👍!", "Dosa is 1249 rupees!"),
        ("Three fit:\n- Dosa ₹90\n- Idli ₹60\nWhich one?", "Three fit: Which one?"),
        ("डोसा ₹249 का है।", "डोसा 249 रुपये का है।"),
        ("- only\n- a list", ""),
    ],
)
def test_the_summary(text, said):
    assert spoken.summary(text) == said


def test_nothing_said_is_longer_than_200_characters():
    assert len(spoken.summary("word " * 300)) <= 200
    assert spoken.summary("Short. " + "long " * 60) == "Short."
    items = [{"quantity": 2, "name": f"Hyderabadi Chicken Biryani {n}"} for n in range(9)]
    preview = {"restaurant": {"name": "A" * 90}, "items": items, "total": 123456}
    for second in (False, True):
        said = spoken.bill(preview, second)
        assert len(said) <= 200 and "more items" in said and "123456 rupees" in said


# --- the real providers' requests, answered here ---


def settings(**more) -> Settings:
    values = {"sarvam_api_key": "sk", "groq_api_key": "gk", "stt_fallback": "groq"} | more
    return get_settings().model_copy(update=values)


def client_that(answer, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        return answer

    return httpx2.Client(transport=httpx2.MockTransport(handle))


def test_the_request_to_sarvam_for_text():
    seen = []
    client = client_that(httpx2.Response(200, json={"transcript": " Haan. "}), seen)
    assert SarvamTranscriber(settings(), client).transcribe(wav()) == "Haan."
    assert str(seen[0].url) == "https://api.sarvam.ai/speech-to-text"
    assert seen[0].headers["api-subscription-key"] == "sk"
    for part in (b"saaras:v4", b"translit", b"unknown", b"Jain"):
        assert part in seen[0].content
    assert len(HINTS) <= 50 and not any(is_clear_yes(hint) for hint in [*HINTS, PROMPT])


def test_the_request_to_groq():
    seen = []
    heard = {"text": " Dosa. ", "segments": [{"no_speech_prob": 0.01}]}
    client = client_that(httpx2.Response(200, json=heard), seen)
    assert GroqTranscriber(settings(), client).transcribe(wav()) == "Dosa."
    assert str(seen[0].url) == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert b"whisper-large-v3-turbo" in seen[0].content
    invented = {"text": "Yes.", "segments": [{"no_speech_prob": 0.9}]}
    client = client_that(httpx2.Response(200, json=invented))
    assert GroqTranscriber(settings(), client).transcribe(wav()) == ""


def test_the_request_to_sarvam_for_speech():
    seen = []
    answer = {"request_id": "1", "audios": [base64.b64encode(b"mp3").decode()]}
    client = client_that(httpx2.Response(200, json=answer), seen)
    assert SarvamVoice(settings(), client).speak("Hi.", "en-IN") == b"mp3"
    body = json.loads(seen[0].content)
    assert body["model"] == "bulbul:v4-flash" and body["text"] == "Hi."


@pytest.mark.parametrize(
    "status, body, error",
    [
        (429, {}, ProviderBusy),
        (402, {}, ProviderBusy),
        (403, {}, ProviderFailed),
        (500, {}, ProviderFailed),
        (200, {}, ProviderFailed),
        (200, [], ProviderFailed),
    ],
)
def test_provider_errors(status, body, error, caplog):
    client = client_that(httpx2.Response(status, json=body))
    with pytest.raises(error):
        SarvamTranscriber(settings(), client).transcribe(wav())
    with pytest.raises(error):
        SarvamVoice(settings(), client).speak("Hi.", "en-IN")
    assert "sk" not in caplog.text


def test_the_order_of_the_providers():
    def names(**more):
        return [one.name for one in transcribers(settings(**more), None)]

    assert names() == ["sarvam", "groq"]
    assert names(stt_provider="groq", stt_fallback="") == ["groq"]
    assert names(sarvam_api_key=None) == ["groq"]
    defaults = Settings.model_fields
    assert (defaults["stt_provider"].default, defaults["stt_fallback"].default) == (
        "sarvam",
        "groq",
    )


def test_the_cost_and_the_report(shopper, session):
    assert SarvamTranscriber(settings(), None).cost(60) == pytest.approx(0.49)
    assert SarvamVoice(settings(), None).cost(200) == pytest.approx(0.4)
    ten_seconds = GroqTranscriber(settings(), None).cost(10)
    assert GroqTranscriber(settings(), None).cost(2) == ten_seconds == pytest.approx(0.01)

    assert "Nothing yet." in report(session)
    use([FakeEars(ProviderFailed()), FakeEars("private words", name="groq")], FakeVoice())
    hear(shopper, wav(6))
    shopper.call("GET", "/voice/lines/order_placed")
    session.rollback()
    text = report(session)
    print(text)
    assert "Minutes heard: 0.1 of 60" in text and "Replies spoken: 1 of 100" in text
    assert "Total cost: ₹6.01" in text and "private" not in text
