"""Voice in a real browser. The microphone, the providers and the AI model are fakes."""

import re

import pytest
from playwright.sync_api import expect

from app.voice.providers import ProviderBusy, ProviderFailed
from tests.test_browser import LAPTOP, PHONE, browser, open_site, order_count  # noqa: F401
from tests.test_chat import PLACE, add
from tests.voices import FakeEars, FakeVoice, use

# A microphone that gives a tone, silence or an error, and a list of what the browser's own voice
# was told to say. The recording and everything after it is real.
FAKES = """
window.sound = 'tone'; window.said = []; window.tracks = []
navigator.mediaDevices.getUserMedia = async () => {
  if (window.sound === 'denied') throw new DOMException('no', 'NotAllowedError')
  const context = new AudioContext(), out = context.createMediaStreamDestination()
  const tone = context.createOscillator(), volume = context.createGain()
  volume.gain.value = window.sound === 'tone' ? 0.3 : 0
  tone.connect(volume).connect(out); tone.start()
  window.tracks.push(...out.stream.getTracks())
  return out.stream
}
speechSynthesis.speak = (words) => { if (words.text) window.said.push(words.text) }
window.played = 0
const start = AudioBufferSourceNode.prototype.start
AudioBufferSourceNode.prototype.start = function () { window.played++; return start.call(this) }
"""


@pytest.fixture
def make(open_site):  # noqa: F811
    def ready(size=LAPTOP, script=FAKES):
        site = open_site(size)
        site.sent = []
        site.page.on(
            "request",
            lambda r: r.url.endswith("/api/chat") and site.sent.append(r.post_data_json),
        )
        site.page.add_init_script(script)
        site.start_as_guest()
        expect(site.page.get_by_label("Message to Genie")).to_be_visible()
        return site

    return ready


@pytest.fixture
def site(make):
    return make()


def talk(site, sound="tone"):
    site.page.evaluate(f"window.sound = '{sound}'")
    site.button("Speak to Genie").click()
    expect(site.page.get_by_text("Listening…")).to_be_visible()
    expect(site.page.locator("[data-genie=open]")).to_have_count(1)
    site.page.wait_for_timeout(600)
    site.button("Finish speaking").click()


def until(site, script, wanted):
    """wait_for_function needs eval, which our Content-Security-Policy forbids."""
    for _ in range(100):
        if site.page.evaluate(script) == wanted:
            return
        site.page.wait_for_timeout(50)
    assert site.page.evaluate(script) == wanted


def heard(site):
    return site.page.locator("[data-heard]")


@pytest.mark.parametrize("size", [PHONE, LAPTOP], ids=["phone", "laptop"])
def test_a_spoken_order_above_2000_needs_two_spoken_yes_answers(make, session, size):
    site = make(size)
    voice = FakeVoice()
    use([FakeEars("Six dosas.", "Yes.", "Haan, order kar do.")], voice)
    site.model(add(quantity=6), "That is ₹2,058. Shall I place it?")
    site.button("Speak to Genie").click()
    expect(site.page.get_by_text("Listening…")).to_be_visible()
    site.fits()
    site.shot("v1-listening")
    site.page.wait_for_timeout(600)  # long enough to have said something
    site.button("Finish speaking").click()
    expect(heard(site)).to_have_text("Six dosas.")
    assert site.sent == []  # two seconds to stop it
    site.fits()
    site.shot("v2-heard")
    expect(site.bill).to_contain_text("₹2,058")
    expect(site.page.locator("[data-genie=happy]")).to_have_count(1)
    site.ready()
    until(site, "window.played", 1)
    assert "2058 rupees" in voice.said[0]
    site.fits()
    site.shot("v3-bill")

    site.model(PLACE, "This is a large order. Are you sure?")
    talk(site)
    expect(site.page.locator("[data-bill=second]")).to_be_visible()
    site.ready()
    assert order_count(session) == 0
    until(site, "window.played", 2)
    assert "yes once more" in voice.said[1]

    site.model(PLACE, "It is on its way.")
    talk(site)
    expect(site.page.get_by_text("Order placed", exact=True)).to_be_visible()
    until(site, "window.played", 3)
    assert voice.said[2] == "Order placed." and order_count(session) == 1
    assert [body["confirm"] for body in site.sent] == [False] * 3
    until(site, "window.tracks.every((t) => t.readyState === 'ended')", True)


def test_a_misheard_yes_can_be_cancelled_or_edited(site, session):
    use([FakeEars("Yes.")], FakeVoice())
    site.say("dosa", add(), "₹343. Shall I place it?")
    site.ready()
    site.model(PLACE, "Done.")
    talk(site)
    expect(heard(site)).to_have_text("Yes.")
    site.button("Cancel").click()
    site.page.wait_for_timeout(2500)
    assert len(site.sent) == 1 and order_count(session) == 0

    talk(site)
    expect(heard(site)).to_have_text("Yes.")
    site.button("Edit").click()
    box = site.page.get_by_label("Message to Genie")
    expect(box).to_have_value("Yes.")
    expect(box).to_be_focused()
    site.page.wait_for_timeout(2500)
    assert len(site.sent) == 1 and order_count(session) == 0


def test_an_unclear_yes_orders_nothing(site, session):
    use([FakeEars("Yes, but which one?")], FakeVoice())
    site.say("dosa", add(), "₹343. Shall I place it?")
    site.ready()
    site.model(PLACE, "The dosa. Shall I place it?")
    talk(site)
    expect(site.replies.last).to_contain_text("The dosa.")
    assert order_count(session) == 0


def test_silence_is_not_sent_and_typing_still_works(site):
    ears = FakeEars("Thank you for watching!")
    use([ears], FakeVoice())
    talk(site, "silence")
    expect(site.page.get_by_role("alert")).to_contain_text("didn’t hear anything")
    assert ears.calls == 0
    site.say("hello", "Hi.")
    expect(site.replies.last).to_have_text("Hi.")
    expect(site.page.get_by_role("alert")).to_have_count(0)


def test_no_permission(site):
    use([FakeEars("hello")], FakeVoice())
    site.page.evaluate("window.sound = 'denied'")
    site.button("Speak to Genie").click()
    expect(site.page.get_by_role("alert")).to_contain_text("may not use your microphone")
    site.say("hello", "Hi.")
    expect(site.replies.last).to_have_text("Hi.")


def test_a_browser_that_cannot_record(make):
    site = make(script="delete window.MediaRecorder")
    site.button("Speak to Genie").click()
    expect(site.page.get_by_role("alert")).to_contain_text("cannot record")
    site.say("hello", "Hi.")
    expect(site.replies.last).to_have_text("Hi.")


def test_both_providers_at_their_limit(site):
    use([FakeEars(ProviderBusy()), FakeEars(ProviderBusy(), name="groq")], FakeVoice())
    talk(site)
    expect(site.page.get_by_role("alert")).to_contain_text("Voice is busy right now. Please type")
    site.say("hello", "Hi.")
    expect(site.replies.last).to_have_text("Hi.")


def test_cancel_while_listening(site):
    ears = FakeEars("hello")
    use([ears], FakeVoice())
    site.button("Speak to Genie").click()
    expect(site.page.get_by_text("Listening…")).to_be_visible()
    site.button("Cancel").click()
    expect(site.button("Speak to Genie")).to_be_enabled()
    assert ears.calls == 0
    until(site, "window.tracks.every((t) => t.readyState === 'ended')", True)


def test_the_browsers_voice_takes_over_when_sarvam_fails(site):
    use([FakeEars("How much?")], FakeVoice(ProviderFailed()))
    site.model("It is ₹249.")
    talk(site)
    until(site, "window.said.length", 1)
    assert site.page.evaluate("window.said") == ["It is 249 rupees."]
    assert site.page.evaluate("window.played") == 0


def test_quiet_until_the_user_speaks_and_when_muted(site):
    voice = FakeVoice()
    use([FakeEars("Hello.")], voice)
    site.say("hello", "First.")
    site.ready()
    expect(site.button("Mute Genie")).to_have_count(0)
    site.model("Second.")
    talk(site)
    until(site, "window.played", 1)
    site.button("Mute Genie").click()
    site.model("Third.")
    talk(site)
    expect(site.replies.last).to_have_text("Third.")
    site.ready()
    site.page.wait_for_timeout(500)
    assert voice.said == ["Second."]


def test_typing_or_the_microphone_stops_the_voice(site):
    use([FakeEars("Hello.")], FakeVoice(ProviderFailed()))
    site.page.evaluate(
        "window.stops = 0; const c = speechSynthesis.cancel.bind(speechSynthesis);"
        "speechSynthesis.cancel = () => { window.stops++; c() }"
    )
    site.model("Hi.")
    talk(site)
    speaking = site.page.locator("[data-genie=happy]")
    until(site, "window.said.length", 1)
    expect(speaking).to_have_count(1)
    before = site.page.evaluate("window.stops")
    site.page.get_by_label("Message to Genie").press_sequentially("a")
    assert site.page.evaluate("window.stops") > before
    before = site.page.evaluate("window.stops")
    site.button("Speak to Genie").click()
    expect(site.page.get_by_text(re.compile("Listening"))).to_be_visible()
    assert site.page.evaluate("window.stops") > before
