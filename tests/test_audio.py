"""Generated input only. These tests do not open the system microphone or play sound."""

from types import SimpleNamespace

import numpy as np
import pytest
import soxr

from kite_live import audio, language


def test_custom_words_are_bounded_and_scoped():
    terms = audio.terms("codex", "Kite,Codex,codecs,Monica,https://example.test/,Ann,Ann," + "x" * 80)
    assert "message box" in terms and "Monica" in terms
    assert terms.count("Codex") == 1 and terms.count("Ann") == 1 and "http" not in terms
    assert len(terms) <= 190
    assert "current tab" in audio.terms("chrome", "")


class TestGate:
    def setup_method(self):
        self.seg = audio.VoiceTurns(16000, 670)
        self.seg.vad = SimpleNamespace(
            process_samples=lambda x: 0.97 if np.max(x) > 0.03 else 0.0, reset=lambda: None
        )

    def add(self, n, signal=False, held=False):
        samples = np.full(512 * n, 0.13 if signal else 0.0, dtype="float32")
        return self.seg.push(samples, held)

    def test_never_stops_after_one_phrase(self):
        self.add(5)
        for i in (1, 2, 3):
            start = self.add(12, True)
            assert start[0][:2] == ("speech", i)
            assert not self.add(10)
            assert not any(t == "final" for t, _, _ in self.add(17, True))
            events = self.add(25)
            assert [ev[:2] for ev in events] == [("final", i)]
            assert len(events[0][2]) >= 512 * (12 + 17 + 10 + 7)

    def test_hold_mode_waits_for_release_even_across_a_pause(self):
        self.seg.manual_only = True
        assert not self.add(25, True)
        assert self.add(15, True, True)[0][0] == "speech"
        assert not self.add(100, False, True)
        assert not any(t == "final" for t, _, _ in self.add(10, True, True))
        assert self.add(6)[0][0] == "final"

    def test_input_gap_discards_unfinished_request(self):
        self.add(9, True)
        self.seg.drop()
        assert not self.add(36)
        self.add(15, True)
        assert self.add(24)[0][0] == "final"

    def test_accidental_tap_does_not_decode(self):
        self.add(2, held=True)
        assert self.add(8)[0][0] == "quiet"

    def test_single_noise_frame_has_no_command(self):
        self.add(8)
        assert not self.add(1, True)
        assert not self.add(48)

    def test_four_channel_source(self):
        samples = np.zeros((960, 4), dtype="float32")
        samples[:, 3] = 0.13
        assert np.allclose(self.seg.mono(samples), 0.13)

    def test_timeout_never_runs_a_fragment(self):
        assert "too_long" in {k for k, _, _ in self.add(895, True, True)}
        assert not self.add(10)


def test_ambiguous_decode_is_an_offer_not_an_action():
    items = iter(["Base it full screen from YouTube.", "Exit full screen from YouTube."])

    def transcribe(*args, **kwargs):
        return [SimpleNamespace(text=next(items), no_speech_prob=0.1, avg_logprob=-0.15)], None

    d = audio.Decoder()
    d.model = SimpleNamespace(transcribe=transcribe)
    text, ok, alt = d.decode(np.linspace(0, 0.1, 20000), False, "youtube", "")
    assert not ok and language.direct(text).verb == "unknown"
    assert language.direct(alt).verb == "leave_full"


@pytest.fixture(scope="module")
def decoder():
    d = audio.Decoder()
    d.load()
    return d


@pytest.fixture(scope="module", params=["Windows", "Kite"])
def speaker(request):
    p = audio.Playback(lambda *_: None, request.param)
    yield p
    p.output.put(None)
    p.thread.join(timeout=1.5)


@pytest.mark.models
@pytest.mark.parametrize(
    ("line", "app", "kind"),
    [
        ("Now is it, type, type it on the Codex text box.", "codex", "dictate"),
        ("Click the Codex text box.", "codex", "focus"),
        ("Type hello from Kite in the Codex text box.", "codex", "type"),
        ("Close this current tab on Google Chrome.", "chrome", "close_tab"),
        ("Close this current bar.", "chrome", "uncertain"),
        ("Come on, open Google Chrome.", "chrome", "open"),
        ("Minimize Codex.", "codex", "minimize"),
        ("Exit full screen from YouTube.", "youtube", "leave_full"),
        ("Open calculator.", "calculator", "open"),
        ("What is on my screen?", "chrome", "question"),
        ("Do not close the current tab.", "chrome", "unknown"),
        ("Cancel.", "chrome", "cancel"),
        ("Stop.", "chrome", "stop"),
        ("Pencil.", "chrome", "unknown"),
        ("No.", "chrome", "cancel"),
        ("Yes.", "chrome", "yes"),
    ],
)
def test_speech_to_intent(decoder, speaker, line, app, kind):
    waveform = np.concatenate([soxr.resample(s, sr, 48000) for s, sr in speaker.render(line)])
    waveform = np.pad(waveform, (25000, 51000))
    if speaker.voice == "Kite":
        waveform = waveform * 0.12 + np.random.default_rng(1095).normal(
            0, 0.00045, len(waveform)
        ).astype("float32")
    seg = audio.VoiceTurns(48000, 670)
    out = []
    for i in range(0, len(waveform), 960):
        buf = waveform[i : i + 960]
        ch = np.zeros((len(buf), 4), dtype="float32")
        ch[:, 3] = buf
        for stage, _, clip in seg.push(seg.mono(ch), False):
            if stage == "final":
                out.append(decoder.decode(clip, False, app, ""))
    assert len(out) == 1
    transcript, confidence, alt = out[0]
    intent = language.parse(transcript)[0]
    if kind == "uncertain":
        assert intent.verb == "close_tab" and intent.uncertain
    else:
        assert confidence and intent.verb == kind, (transcript, alt)
    if kind == "type":
        assert intent.app == "codex" and language.norm(intent.value) == "hello from kite"
