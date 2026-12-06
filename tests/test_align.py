from previewnote.align import align
from tests.helpers import words


def test_untouched():
    ws = words("안녕하세요 오늘은 날씨가 좋네요")
    r = align(ws, "안녕하세요 오늘은 날씨가 좋네요")
    assert all(r.kept) and r.inserted == [] and r.corrected == 0


def test_delete_words():
    ws = words("안녕하세요 오늘은 날씨가 좋네요")
    r = align(ws, "안녕하세요 좋네요")
    assert r.kept == [True, False, False, True]


def test_typo_fix_keeps_word_and_shows_new_text():
    ws = words("오늘은 날씨까 좋네요")
    r = align(ws, "오늘은 날씨가 좋네요.")
    assert all(r.kept)
    assert r.corrected == 1
    assert r.display[1] == "날씨가"
    assert r.display[2] == "좋네요."


def test_inserted_text_is_reported_not_cut():
    ws = words("안녕하세요 반갑습니다")
    r = align(ws, "안녕하세요 (여기 자막 추가) 반갑습니다")
    assert all(r.kept)
    assert any("자막" in t for t in r.inserted)


def test_chinese_characters():
    from previewnote.model import Word
    ws = [Word(0, 0.3, "你"), Word(0.3, 0.6, "好"), Word(0.6, 0.9, "我们"), Word(0.9, 1.2, "开始")]
    r = align(ws, "你好，开始")
    assert r.kept == [True, True, False, True]
    assert r.space_before == [False, False, False, False]


def test_everything_deleted():
    ws = words("하나 둘 셋")
    r = align(ws, "")
    assert not any(r.kept)
