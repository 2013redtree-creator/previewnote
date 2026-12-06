import numpy as np
import pytest

from previewnote import ranges, transcribe


def test_parse_timecode_and_elapsed_and_merge():
    got = ranges.parse("01:00:10:00 - 01:00:20:00\n0:15 ~ 0:30\n\n// 메모\n100-110", 30.0, 108000, 3600)
    assert got == [(10.0, 30.0), (100.0, 110.0)]
    assert ranges.parse("", 30, 0, 10) == []
    assert ranges.parse("0:05 - 9:00", 30, 0, 60) == [(5.0, 60.0)]  # clamped to the file


@pytest.mark.parametrize("bad", ["10", "20 - 10", "가 - 나", "00:59:00:00 - 01:00:05:00", "70 - 80"])
def test_parse_errors_are_korean(bad):
    with pytest.raises(ranges.RangeError):
        ranges.parse(bad, 30.0, 108000, 60)


def test_index_of_and_label():
    rs = [(10.0, 20.0), (30.0, 40.0)]
    assert [ranges.index_of(rs, t) for t in (15, 25, 35)] == [0, -1, 1]
    assert ranges.index_of([], 99) == 0
    assert ranges.label([(1.0, 2.0)], 30.0, 108000, False) == "01:00:01:00 ~ 01:00:02:00"


def test_keep_only_silences_the_rest():
    a = np.ones(16000 * 10, dtype=np.float32)
    out = transcribe.keep_only(a, [[1.0, 2.0], [5.0, 6.0]])
    assert out[: 16000].sum() == 0 and out[16000:32000].sum() == 16000
    assert out.sum() == 32000
    assert transcribe.keep_only(a, []) is a
