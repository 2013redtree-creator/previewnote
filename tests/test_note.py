from datetime import datetime

from previewnote import note
from tests.helpers import sample_data

WHEN = datetime(2026, 12, 6, 12, 0)


def rendered(names=None):
    return note.render(sample_data(), "x.data.json", names, WHEN)


def test_render_layout():
    t = rendered({"1:2": "John"})
    assert "\r\n" in t and "\n" not in t.replace("\r\n", "")
    assert "[#1 01:00:01:00 KO] 화자1" in t  # file TC 01:00:00:00 + 1.0 s
    assert "[#2 01:00:02:27] (말 없음 3.1초)" in t
    assert "[#5 00:00:02:00 KO] 화자1" in t  # 2.0 s at 29.97 rounds to frame 60
    assert "[#3 " in t and "EN] John" in t
    assert "발음: 헬로 에브리원 나이스 데이" in t
    assert "번역: 여러분 안녕하세요 좋은 날이에요" in t
    assert "파일1 화자2 = John" in t
    assert "[파일 2] A002.MP4" in t
    # Korean paragraphs get no pron/trans lines
    assert t.count("발음:") == 1 + sum(1 for u in note.USAGE if "발음:" in u)


def test_unchanged_note_keeps_everything():
    e = note.read(rendered(), sample_data())
    assert [b.pid for b in e.blocks] == [1, 2, 3, 4, 5]
    assert e.stats["removed"] == 0 and e.stats["new_text"] == 0
    assert all(not b.partial for b in e.blocks)
    assert e.blocks[2].pron.startswith("헬로") and e.blocks[2].trans.startswith("여러분")
    assert e.warnings == []


def test_delete_words_and_skip_lines():
    t = rendered().replace("안녕하세요 오늘은 날씨가 좋네요", "안녕하세요 좋네요")
    t = t.replace("그럼 시작하겠습니다 감사합니다", "// 그럼 시작하겠습니다 감사합니다")
    e = note.read(t, sample_data())
    b1 = e.blocks[0]
    assert [kw.index for kw in b1.words] == [0, 3] and b1.partial
    assert 4 not in [b.pid for b in e.blocks]
    assert e.stats["removed"] == 1


def test_delete_whole_paragraph_and_silence():
    lines = rendered().split("\r\n")
    out = [l for l in lines if not l.startswith("[#2 ") and "Hello everyone" not in l]
    e = note.read("\r\n".join(out), sample_data())
    assert [b.pid for b in e.blocks] == [1, 4, 5]  # #3 tag left but its text gone; #2 tag gone


def test_move_paragraph_reorders():
    t = rendered()
    lines = t.split("\r\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("[#5 "))
    para5 = lines[i:i + 2]
    del lines[i:i + 2]
    j = next(k for k, l in enumerate(lines) if l.startswith("[#1 "))
    lines[j:j] = para5
    e = note.read("\r\n".join(lines), sample_data())
    assert [b.pid for b in e.blocks] == [5, 1, 2, 3, 4]


def test_markers_heading_memo_check():
    t = rendered().replace("[#4 ", "## 2부 시작\r\n메모: 여기 BGM\r\n[#4 ")
    t = t.replace("그럼 시작하겠습니다", "그럼 [확인] 시작하겠습니다")
    t += "메모: 끝\r\n"
    e = note.read(t, sample_data())
    b4 = next(b for b in e.blocks if b.pid == 4)
    assert ("heading", "2부 시작") in b4.markers
    assert ("memo", "여기 BGM") in b4.markers
    assert ("check", "확인") in b4.markers
    assert len(b4.words) == 3
    assert e.end_markers == [("memo", "끝")]


def test_names_read_back():
    t = rendered().replace("파일1 화자1 =", "파일1 화자1 = 김철수")
    e = note.read(t, sample_data())
    assert e.names == {"1:1": "김철수"}


def test_new_text_is_reported_not_cut():
    t = rendered().replace("날씨가 좋네요", "날씨가 정말로 아주 좋네요")
    e = note.read(t, sample_data())
    assert e.stats["new_text"] == 1
    assert len(e.blocks[0].words) == 4
    assert any("새로 쓴 글" in w for w in e.warnings)


def test_unknown_and_duplicate_ids():
    t = rendered() + "[#99 00:00:00:00 KO] 화자1\r\n무엇\r\n[#1 x] 화자1\r\n안녕하세요\r\n"
    e = note.read(t, sample_data())
    assert [b.pid for b in e.blocks] == [1, 2, 3, 4, 5]
    assert any("#99" in w for w in e.warnings)
    assert any("두 번" in w for w in e.warnings)


def test_orphan_paragraph_rescued():
    lines = rendered().split("\r\n")
    lines = [l for l in lines if not l.startswith("[#4 ")]  # tag of #4 deleted, text stays
    e = note.read("\r\n".join(lines), sample_data())
    assert [b.pid for b in e.blocks] == [1, 2, 3, 4, 5]
    assert any("#4" in w for w in e.warnings)


def test_pron_trans_edits_kept():
    t = rendered().replace("번역: 여러분 안녕하세요 좋은 날이에요", "번역: 모두 안녕, 날씨 좋네")
    e = note.read(t, sample_data())
    assert e.blocks[2].trans == "모두 안녕, 날씨 좋네"


def test_decode_cp949_and_bom():
    s = "[#1 x] 화자1\r\n안녕하세요"
    assert note.decode(s.encode("cp949")) == s
    assert note.decode(("﻿" + s).encode("utf-8")) == s
    assert note.decode(s.encode("utf-8")) == s
