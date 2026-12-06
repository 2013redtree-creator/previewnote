import xml.etree.ElementTree as ET

from previewnote import cuts, note, srt_out, xml_out
from tests.helpers import sample_data


def plan_of(change=None):
    data = sample_data()
    t = note.render(data, "x.data.json")
    if change:
        t = change(t)
    return data, cuts.plan(data, note.read(t, data))


def test_xml_structure(tmp_path):
    data, p = plan_of(lambda t: t.replace("안녕하세요 오늘은 날씨가 좋네요", "안녕하세요 좋네요"))
    out = tmp_path / "cut.xml"
    xml_out.write(str(out), "노트가편집_테스트", data, p)
    root = ET.parse(out).getroot()
    seq = root.find("sequence")
    assert seq.findtext("name") == "노트가편집_테스트"
    assert int(seq.findtext("duration")) == p.length_f
    assert seq.find("rate/ntsc").text == "TRUE" and seq.find("rate/timebase").text == "30"
    vclips = seq.findall("media/video/track/clipitem")
    assert len(vclips) == len(p.pieces) == 3
    atracks = seq.findall("media/audio/track")
    assert len(atracks) == 2
    for tr in atracks:
        assert len(tr.findall("clipitem")) == 3
    # each source file element is written once, later references are empty
    full = [f for f in seq.iter("file") if f.find("pathurl") is not None]
    assert len(full) == 2
    assert full[0].findtext("pathurl").startswith("file://")
    c0 = vclips[0]
    assert int(c0.findtext("in")) == p.pieces[0].in_f
    assert int(c0.findtext("end")) - int(c0.findtext("start")) == p.pieces[0].length
    assert len(c0.findall("link")) == 3  # video + 2 audio
    marks = seq.findall("marker")
    assert len(marks) == len(p.markers)
    assert any(m.findtext("name") == "#3 화자2" and m.findtext("comment").startswith("여러분") for m in marks)


def test_pathurl_windows_and_korean():
    u = xml_out.pathurl(r"D:\촬영 원본\A001.MP4")
    assert u.startswith("file://localhost/D:/") and " " not in u and "A001.MP4" in u


def test_original_cues_split_by_paragraph_and_language():
    _, p = plan_of()
    cues = srt_out.original_cues(p)
    texts = [c.text for c in cues]
    assert "안녕하세요 오늘은 날씨가 좋네요" in texts
    assert "Hello everyone nice day" in texts
    for a, b in zip(cues, cues[1:]):
        assert a.end <= b.start + 1e-9
    assert all(c.end - c.start >= 0.04 for c in cues)


def test_korean_cue_length_limit():
    from previewnote.cuts import TimedWord
    ws = [TimedWord(" 가나다라마바", i * 0.3, i * 0.3 + 0.25, True, 1) for i in range(8)]
    p = cuts.Plan([cuts.Piece(0, 0, 100, 0)], ws, [], [cuts.BlockSpan(1, 0, 2.4, "ko", "", "", False)],
                  30.0, False, 1920, 1080)
    for c in srt_out.original_cues(p):
        assert len(c.text) <= srt_out.MAX_CHARS["ko"]


def test_spread_cues_and_srt_text(tmp_path):
    _, p = plan_of()
    cues = srt_out.spread_cues(p.spans, "trans", 20)
    assert [c.text for c in cues] == ["여러분 안녕하세요 좋은 날이에요"]
    span3 = next(s for s in p.spans if s.pid == 3)
    assert cues[0].start == span3.start
    long = srt_out._pieces("这是一个非常长的中文句子没有空格但是需要分成几行字幕才可以", 16)
    assert all(len(x) <= 24 for x in long) and "".join(long).startswith("这是")
    out = tmp_path / "a.srt"
    srt_out.write(str(out), cues)
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf1\r\n")
    assert srt_out.stamp(3723.4567) == "01:02:03,457"
