import numpy as np

from previewnote import transcribe
from previewnote.model import Word


def test_make_chunks_merges_and_splits():
    regions = [(0, 5), (5.5, 10), (20, 25), (25.2, 60)]
    chunks = transcribe.make_chunks(regions, max_len=28)
    assert chunks[0] == (0, 10)          # merged, short gap
    assert chunks[1][0] == 20            # long gap starts a new chunk
    assert all(e - s <= 28 + 1e-9 for s, e in chunks)
    assert abs(chunks[-1][1] - 60) < 1e-9


def test_pick_language_restricted_and_sticky():
    probs = [("nn", 0.9), ("en", 0.06), ("ko", 0.04)]
    assert transcribe.pick_language(probs, ("ko", "en"), None, 10) == "en"
    unsure = [("ja", 0.5), ("ko", 0.45)]
    assert transcribe.pick_language(unsure, ("ko", "ja"), "ko", 1.0) == "ko"
    assert transcribe.pick_language(unsure, ("ko", "ja"), "ko", 10.0) == "ja"
    assert transcribe.pick_language([("fr", 1.0)], ("ko",), None, 5) == "ko"


class FakeRec:
    def speech_regions(self, audio):
        return [(1.0, 4.0), (10.0, 12.0)]

    def detect(self, audio):
        return [("en", 0.9)] if len(audio) < 3 * 16000 else [("ko", 0.9)]

    def transcribe(self, audio, lang):
        return [Word(0.1, 0.5, " a"), Word(0.6, 1.0, " b")]


def test_recognize_offsets_and_languages():
    audio = np.zeros(16000 * 15, dtype=np.float32)
    seen = []
    out = transcribe.recognize(audio, FakeRec(), progress=seen.append)
    assert [lw.lang for lw in out] == ["ko", "ko", "en", "en"]
    assert out[0].word.start == 1.1 and out[2].word.start == 10.1
    assert seen[-1] > 0.7


def test_language_change_ends_a_chunk():
    regions = [(0, 3), (3.5, 6), (6.5, 9)]
    assert transcribe.make_chunks(regions, 28, ["ko", "ko", "en"]) == [(0, 6), (6.5, 9)]


class TwoLangRec(FakeRec):
    def speech_regions(self, audio):
        return [(0.0, 3.0), (3.5, 6.5)]  # close together, different languages

    def detect(self, audio):
        return [("zh", 0.9)] if abs(audio[0] - 0.5) < 1e-6 else [("ko", 0.9)]

    def transcribe(self, audio, lang):
        self.calls = getattr(self, "calls", []) + [(len(audio) / 16000, lang)]
        return [Word(0.1, 0.5, " x")]


def test_recognize_detects_language_per_region():
    audio = np.zeros(16000 * 8, dtype=np.float32)
    audio[int(3.5 * 16000):] = 0.5
    rec = TwoLangRec()
    out = transcribe.recognize(audio, rec)
    assert [lw.lang for lw in out] == ["ko", "zh"]
    assert rec.calls == [(3.0, "ko"), (3.0, "zh")]
