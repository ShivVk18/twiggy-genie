"""Checks a recording before it costs anything.

The browser records in its own format (webm, or mp4 on Safari) and turns it into plain WAV. So the
length is a fact that we count ourselves, and silence can be found here without an audio library.
"""

import io
import sys
import wave
from array import array

from app.services.errors import AppError

RATE = 16_000  # samples a second, 16 bits each, one channel
LONGEST_SECONDS = 30
MOST_BYTES = LONGEST_SECONDS * RATE * 2 + 1024  # and some room for the header

FRAME = RATE // 50  # 20 ms
LOUD = 0.01  # of the loudest possible. A quiet room is around 0.003, soft speech around 0.03
LOUD_FRAMES = 8  # 160 ms, which is shorter than any spoken word


def _has_sound(samples: array) -> bool:
    loud = 0
    for start in range(0, len(samples) - FRAME + 1, FRAME):
        frame = samples[start : start + FRAME : 2]  # every other sample is enough
        if sum(s * s for s in frame) / len(frame) > (LOUD * 32768) ** 2:
            loud += 1
            if loud == LOUD_FRAMES:
                return True
    return False


def read_recording(body: bytes) -> tuple[bytes, float]:
    """A clean WAV, and its length in seconds."""
    if len(body) > MOST_BYTES:
        raise AppError("RECORDING_TOO_LARGE", "That recording is too long. 30 seconds is the most")
    try:
        with wave.open(io.BytesIO(body)) as file:
            kind = (file.getnchannels(), file.getsampwidth(), file.getframerate())
            data = file.readframes(file.getnframes())
    except (wave.Error, EOFError, ValueError, RuntimeError):
        kind, data = None, b""
    if kind != (1, 2, RATE):
        raise AppError("BAD_RECORDING", "That recording could not be read. Please type instead")
    data = data[: len(data) // 2 * 2]
    samples = array("h", data)
    if sys.byteorder == "big":
        samples.byteswap()
    if not _has_sound(samples):
        raise nothing_heard()
    # Written again, so that only what was measured is sent on.
    clean = io.BytesIO()
    with wave.open(clean, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(data)
    return clean.getvalue(), len(samples) / RATE


def nothing_heard() -> AppError:
    return AppError("NOTHING_HEARD", "I didn't hear anything. Try again, or type instead")
