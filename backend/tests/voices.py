"""Fake speech providers and recordings, so that no test uses any credits."""

import io
import math
import wave
from array import array

from app.api import voice as voice_api
from app.main import app
from app.voice.recording import RATE

SILENCE = 0.0
SPEECH = 0.2


def wav(seconds=1.0, level=SPEECH, rate=RATE, channels=1) -> bytes:
    count = int(seconds * rate) * channels
    samples = array("h", (int(level * 32767 * math.sin(i / 10)) for i in range(count)))
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(samples.tobytes())
    return file.getvalue()


class FakeEars:
    """Hears what the test says it hears. An error is raised instead."""

    def __init__(self, *hears, name="sarvam"):
        self.name = name
        self.hears = list(hears)
        self.calls = 0

    def cost(self, seconds):
        return seconds

    def transcribe(self, recording):
        self.calls += 1
        heard = self.hears.pop(0) if len(self.hears) > 1 else self.hears[0]
        if isinstance(heard, Exception):
            raise heard
        return heard


class FakeVoice:
    name = "sarvam"
    key = "fake"

    def __init__(self, error=None):
        self.error = error
        self.said = []

    def cost(self, characters):
        return characters / 1000

    def speak(self, text, language):
        self.said.append(text)
        if self.error:
            raise self.error
        return wav(0.3)


def use(ears=None, voice=None):
    """Put the fakes in place of Sarvam and Groq."""
    if ears is not None:
        app.dependency_overrides[voice_api.get_transcribers] = lambda: ears
    app.dependency_overrides[voice_api.get_voice] = lambda: voice
