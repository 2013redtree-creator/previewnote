from previewnote import paragraphs
from previewnote.model import Word


def W(s, e, t):
    return Word(s, e, t)


def test_split_on_pause_speaker_language_and_silence():
    ws = [W(3.0, 3.4, " 안녕"), W(3.5, 3.9, " 하세요."), W(5.5, 5.9, " 다음"),
          W(6.0, 6.3, " Hi"), W(6.4, 6.8, " there")]
    langs = ["ko", "ko", "ko", "en", "en"]
    spk = ["1:1", "1:1", "1:1", "1:2", "1:2"]
    ps = paragraphs.build(ws, langs, spk, 0, 20.0, 10)
    kinds = [(p.id, p.silence, len(p.words)) for p in ps]
    assert kinds == [(10, True, 0), (11, False, 2), (12, False, 1), (13, False, 2), (14, True, 0)]
    assert ps[0].start == 0 and ps[0].end == 3.0
    assert ps[3].lang == "en" and ps[3].speaker == "1:2"
    assert ps[-1].end == 20.0


def test_long_paragraph_split_at_sentence_end():
    ws = []
    t = 0.0
    for i in range(80):
        ws.append(W(t, t + 0.4, f" w{i}" + ("." if i % 10 == 9 else "")))
        t += 0.5
    ps = paragraphs.build(ws, ["ko"] * 80, [None] * 80, 0, 40.0, 1)
    talk = [p for p in ps if not p.silence]
    assert len(talk) >= 2
    assert all(p.end - p.start <= 45 for p in talk)
    assert talk[0].words[-1].text.endswith(".")
