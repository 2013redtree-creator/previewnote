import pytest

from previewnote import cuts, note
from tests.helpers import sample_data

FPS = 30000 / 1001


def edit_of(text_change=None, data=None):
    data = data or sample_data()
    t = note.render(data, "x.data.json")
    if text_change:
        t = text_change(t)
    return data, note.read(t, data)


def test_untouched_note_is_one_piece_per_file():
    data, e = edit_of()
    p = cuts.plan(data, e)
    assert p.ntsc and p.fps == pytest.approx(FPS)
    assert [pc.file for pc in p.pieces] == [0, 1]
    first = p.pieces[0]
    assert first.in_f == round((1.0 - cuts.PAD_IN) * FPS)
    assert first.out_f == round((10.4 + cuts.PAD_OUT) * FPS)  # pauses and silence kept
    assert p.pieces[1].start_f == first.length
    assert not any(m.name == "[순서 변경]" for m in p.markers)
    names = [m.name for m in p.markers]
    assert "#1 화자1" in names and "#2 (말 없음)" in names


def test_removed_words_split_with_clamped_pads():
    data, e = edit_of(lambda t: t.replace("안녕하세요 오늘은 날씨가 좋네요", "안녕하세요 좋네요"))
    p = cuts.plan(data, e)
    a, b = p.pieces[0], p.pieces[1]
    assert a.in_f == round(0.85 * FPS)
    assert a.out_f == round(1.45 * FPS)     # midpoint to removed "오늘은" (1.5)
    assert b.in_f == round(2.45 * FPS)      # midpoint after removed "날씨가" (ends 2.4)
    assert b.start_f == a.length
    assert p.joints == [a.length / FPS, pytest.approx((a.length + b.length) / FPS)]


def test_reorder_marks_and_word_times():
    def move(t):
        lines = t.split("\r\n")
        i = next(k for k, l in enumerate(lines) if l.startswith("[#1 "))
        blk = lines[i:i + 2]
        del lines[i:i + 2]
        lines += blk
        return "\r\n".join(lines)
    data, e = edit_of(move)
    p = cuts.plan(data, e)
    assert [s.pid for s in p.spans] == [2, 3, 4, 5, 1]
    assert any(m.name == "[순서 변경]" for m in p.markers)
    # words are on the output timeline and increasing
    starts = [w.start for w in p.words]
    assert starts == sorted(starts)
    assert p.words[-1].end <= p.length_f / p.fps + 1e-6


def test_marker_kinds_and_trans_comment():
    data, e = edit_of(lambda t: t.replace("[#3 ", "## 인터뷰\r\n[#3 ") + "메모: 끝\r\n")
    p = cuts.plan(data, e)
    m3 = next(m for m in p.markers if m.name.startswith("#3 "))
    assert m3.comment.startswith("여러분")
    head = next(m for m in p.markers if m.name == "## 인터뷰")
    assert head.color == "green" and head.time == m3.time
    end = next(m for m in p.markers if m.name.startswith("메모: 끝"))
    assert end.time == pytest.approx(p.length_f / p.fps)


def test_speaker_names_in_markers():
    data, e = edit_of(lambda t: t.replace("파일1 화자1 =", "파일1 화자1 = 김철수"))
    p = cuts.plan(data, e)
    assert any(m.name == "#1 김철수" for m in p.markers)
