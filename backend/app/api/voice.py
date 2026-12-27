"""Voice is only another way to write and to read messages. It cannot order anything.

/transcribe gives text back to the browser, which shows it and then sends it to /api/chat like any
typed message. Recordings are never saved.
"""

import hashlib
import logging
from collections.abc import Iterator
from typing import Annotated, Literal

import httpx2
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session

from app.api.deps import CurrentUser, SessionDep
from app.api.errors import Refused
from app.config import get_settings
from app.db import transaction
from app.models import VoiceLine
from app.schemas import SpeakIn, TranscriptOut
from app.services.errors import AppError
from app.voice import spoken, usage
from app.voice.providers import (
    ProviderBusy,
    ProviderFailed,
    SarvamVoice,
    Transcriber,
    Voice,
    transcribers,
)
from app.voice.recording import MOST_BYTES, nothing_heard, read_recording

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/voice")

MOST_TEXT = 1000  # the same as a typed message


def get_transcribers() -> Iterator[list[Transcriber]]:
    with httpx2.Client() as client:
        yield transcribers(get_settings(), client)


def get_voice() -> Iterator[Voice | None]:
    settings = get_settings()
    with httpx2.Client() as client:
        yield SarvamVoice(settings, client) if settings.sarvam_api_key else None


Transcribers = Annotated[list[Transcriber], Depends(get_transcribers)]
VoiceDep = Annotated[Voice | None, Depends(get_voice)]


async def get_body(request: Request, user: CurrentUser) -> bytes:
    """Only for someone who is logged in, and never more than the limit, whatever is sent."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MOST_BYTES:
            break  # one byte too many is enough for read_recording to refuse it
    return bytes(body)


@router.post("/transcribe")
def transcribe(
    user: CurrentUser,
    body: Annotated[bytes, Depends(get_body)],
    session: SessionDep,
    providers: Transcribers,
) -> TranscriptOut:
    """The words in a WAV recording: 16 kHz, one channel, 16 bits, 30 seconds at most."""
    user_id = user.id
    wav, seconds = read_recording(body)
    busy = False
    for number, provider in enumerate(providers):
        cost = provider.cost(seconds)
        use = usage.start(session, user_id, "stt", provider.name, seconds, cost, number > 0)
        session.close()  # do not keep a database connection while waiting
        try:
            text = provider.transcribe(wav)
        except ProviderFailed as error:
            usage.finish(session, use, ok=False)
            busy = isinstance(error, ProviderBusy)
            continue
        usage.finish(session, use, ok=True)
        text = " ".join(text.replace("\x00", "").split())[:MOST_TEXT]
        if not any(letter.isalnum() for letter in text):
            raise nothing_heard()
        return TranscriptOut(text=text)
    if busy:
        raise AppError("VOICE_BUSY", "Voice is busy right now. Please type, or try again later")
    raise AppError("VOICE_UNAVAILABLE", "Voice is not available right now. Please type instead")


def _audio(audio: bytes) -> Response:
    # Private: a reply can say what someone ordered.
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, no-store"})


def _browser(text: str) -> Response:
    """The browser says it with its own voice, which is free."""
    return JSONResponse({"text": text, "language": spoken.language_of(text)})


def _make(session: Session, user_id, voice: Voice | None, text: str) -> bytes | None:
    """The audio, or None when there is a limit or a failure."""
    if voice is None:
        return None
    try:
        use = usage.start(session, user_id, "tts", voice.name, len(text), voice.cost(len(text)))
    except AppError:
        return None
    session.close()
    try:
        audio = voice.speak(text, spoken.language_of(text))
    except ProviderFailed:
        usage.finish(session, use, ok=False)
        return None
    usage.finish(session, use, ok=True)
    return audio


def _line(session: Session, user_id, voice: Voice | None, text: str) -> bytes | None:
    """As _make, but it is made only once."""
    if voice is None:
        return None
    key = hashlib.sha256(f"{voice.key}/{text}".encode()).hexdigest()
    if saved := session.get(VoiceLine, key):
        return saved.audio
    audio = _make(session, user_id, voice, text)
    if audio:
        with transaction(session):
            line = insert(VoiceLine).values(key=key, audio=audio).on_conflict_do_nothing()
            session.execute(line)
    return audio


@router.post("/speak", response_class=Response)
def speak(body: SpeakIn, user: CurrentUser, session: SessionDep, voice: VoiceDep) -> Response:
    """Audio of a short summary of one of Genie's messages to this user.

    JSON with `text` and `language` instead means: say this with the browser's own voice.
    """
    text = spoken.say_for(session, user, body.message_id)
    if text is None:
        raise Refused(404, "MESSAGE_NOT_FOUND", "This message does not exist")
    if not text:
        return Response(status_code=204)
    make = _line if text in spoken.LINES.values() else _make
    audio = make(session, user.id, voice, text)
    return _audio(audio) if audio else _browser(text)


@router.get("/lines/{name}", response_class=Response)
def line(
    name: Literal["order_placed", "nothing_heard"],
    user: CurrentUser,
    session: SessionDep,
    voice: VoiceDep,
) -> Response:
    """Audio of a fixed line. No other words can be asked for."""
    text = spoken.LINES[name]
    audio = _line(session, user.id, voice, text)
    return _audio(audio) if audio else _browser(text)
