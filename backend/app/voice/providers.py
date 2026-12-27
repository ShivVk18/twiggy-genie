"""The speech providers: Sarvam and Groq. Tests put fakes in their place.

Sarvam: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe
        https://docs.sarvam.ai/api-reference/text-to-speech/convert
Groq:   https://console.groq.com/docs/speech-to-text
"""

import base64
import json
import logging
from typing import Protocol

import httpx2

from app.config import Settings

logger = logging.getLogger(__name__)

SARVAM = "https://api.sarvam.ai"
GROQ = "https://api.groq.com/openai/v1"
TIMEOUT = 15  # seconds

# Words that a speech model would otherwise guess wrong. No "yes" here: a hint makes a word more
# likely to be heard, and a yes must never be made up. At most 50, which is Sarvam's limit.
HINTS = [
    *("Genie", "Jain", "paneer", "biryani", "dosa", "idli sambar", "vada pav"),
    *("pani puri", "bhel puri", "dabeli", "pav bhaji", "chole bhature", "dal makhani"),
    *("kadai paneer", "chilli paneer", "paneer tikka", "gulab jamun", "rasmalai"),
    *("jeera rice", "lemon rice", "rava upma", "khichdi", "kathi roll", "hakka noodles"),
    *("veg manchurian", "Schezwan fried rice", "Mysore masala dosa", "Chettinad chicken"),
    *("Hyderabadi chicken biryani", "mutton biryani", "prawn curry", "crab masala"),
    *("fish fry", "veg thali", "peanut chikki", "mungfali", "kaju", "allergy", "teekha"),
]
# Whisper copies the style of its hint, so this one is in Latin letters.
PROMPT = f"Hinglish food order, jaise teekha paneer dosa chahiye. Menu: {', '.join(HINTS)}."
# Whisper's own guess that nobody spoke.
NO_SPEECH = 0.6


class ProviderFailed(Exception):
    """No answer that we can use. The provider's own text is never repeated: it may hold a key."""


class ProviderBusy(ProviderFailed):
    """Its rate limit is reached, or its credits are used up."""


class Transcriber(Protocol):
    name: str

    def cost(self, seconds: float) -> float: ...

    def transcribe(self, wav: bytes) -> str: ...


class Voice(Protocol):
    name: str
    key: str  # changes when the same words would sound different

    def cost(self, characters: int) -> float: ...

    def speak(self, text: str, language: str) -> bytes: ...


def _post(client: httpx2.Client, url: str, **request) -> dict:
    try:
        response = client.post(url, timeout=TIMEOUT, **request)
    except httpx2.HTTPError as error:
        logger.warning("Speech provider: %s", type(error).__name__)
        raise ProviderFailed from None
    if response.status_code in {402, 429}:
        logger.warning("Speech provider: %s", response.status_code)
        raise ProviderBusy
    if response.status_code != 200:
        logger.warning("Speech provider: %s", response.status_code)
        raise ProviderFailed
    try:
        answer = response.json()
    except ValueError:
        raise ProviderFailed from None
    if not isinstance(answer, dict):
        raise ProviderFailed
    return answer


class SarvamTranscriber:
    name = "sarvam"

    def __init__(self, settings: Settings, client: httpx2.Client) -> None:
        self._settings, self._client = settings, client

    def cost(self, seconds: float) -> float:
        return seconds / 60 * self._settings.sarvam_stt_rupees_per_minute

    def transcribe(self, wav: bytes) -> str:
        answer = _post(
            self._client,
            f"{SARVAM}/speech-to-text",
            headers={"api-subscription-key": self._settings.sarvam_api_key},
            files={"file": ("speech.wav", wav, "audio/wav")},
            data={
                "model": self._settings.sarvam_stt_model,
                # Hindi in Latin letters, as people type it. The checks for a yes and for
                # allergies know those words best.
                "mode": "translit",
                "language_code": "unknown",  # any language
                "keyterms": json.dumps(HINTS),
            },
        )
        text = answer.get("transcript")
        if not isinstance(text, str):
            raise ProviderFailed
        return text.strip()


class GroqTranscriber:
    name = "groq"

    def __init__(self, settings: Settings, client: httpx2.Client) -> None:
        self._settings, self._client = settings, client

    def cost(self, seconds: float) -> float:
        dollars = max(seconds, 10) / 3600 * self._settings.groq_stt_usd_per_hour  # 10 s minimum
        return dollars * self._settings.usd_in_rupees

    def transcribe(self, wav: bytes) -> str:
        answer = _post(
            self._client,
            f"{GROQ}/audio/transcriptions",
            headers={"Authorization": f"Bearer {self._settings.groq_api_key}"},
            files={"file": ("speech.wav", wav, "audio/wav")},
            data={
                "model": self._settings.groq_stt_model,
                "prompt": PROMPT,
                "response_format": "verbose_json",
                "temperature": "0",
            },
        )
        text, segments = answer.get("text"), answer.get("segments") or []
        if not isinstance(text, str):
            raise ProviderFailed
        if segments and all(part.get("no_speech_prob", 0) > NO_SPEECH for part in segments):
            return ""  # words that Whisper invented
        return text.strip()


class SarvamVoice:
    name = "sarvam"

    def __init__(self, settings: Settings, client: httpx2.Client) -> None:
        self._settings, self._client = settings, client
        self.key = f"{settings.sarvam_tts_model}/{settings.sarvam_tts_speaker}"

    def cost(self, characters: int) -> float:
        return characters / 1000 * self._settings.sarvam_tts_rupees_per_1000

    def speak(self, text: str, language: str) -> bytes:
        answer = _post(
            self._client,
            f"{SARVAM}/text-to-speech",
            headers={"api-subscription-key": self._settings.sarvam_api_key},
            json={
                "text": text,
                "language_code": language,
                "model": self._settings.sarvam_tts_model,
                "speaker": self._settings.sarvam_tts_speaker,
                "speech_sample_rate": 24000,
                "output_audio_codec": "mp3",
            },
        )
        try:
            audio = base64.b64decode(answer["audios"][0], validate=True)
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderFailed from None
        if not audio:
            raise ProviderFailed
        return audio


def transcribers(settings: Settings, client: httpx2.Client) -> list[Transcriber]:
    """In the order to try them. One without a key is left out."""
    ready = {}
    if settings.sarvam_api_key:
        ready["sarvam"] = SarvamTranscriber(settings, client)
    if settings.groq_api_key:
        ready["groq"] = GroqTranscriber(settings, client)
    order = dict.fromkeys((settings.stt_provider, settings.stt_fallback))
    return [ready[name] for name in order if name in ready]
