import pytest

from previewnote import timecode


def test_ndf_roundtrip():
    n, drop = timecode.parse("01:00:00:00", 25)
    assert (n, drop) == (90000, False)
    assert timecode.format(n, 25) == "01:00:00:00"


@pytest.mark.parametrize("tc", ["00:01:00;02", "00:10:00;00", "01:23:45;12", "00:00:59;29"])
def test_drop_frame_roundtrip(tc):
    n, drop = timecode.parse(tc, 30)
    assert drop
    assert timecode.format(n, 30, True) == tc


def test_drop_frame_skips_labels():
    n, _ = timecode.parse("00:00:59;29", 30)
    assert timecode.format(n + 1, 30, True) == "00:01:00;02"


def test_at_rounds_to_nearest_real_frame():
    assert timecode.at(1.0, 29.97, 108000) == "01:00:01:00"
    assert timecode.at(60.0, 29.97) == "00:00:59:28"  # 1798.2 real frames
    assert timecode.at(0.0, 0.0) == "00:00:00:00"


def test_bad_timecode():
    with pytest.raises(ValueError):
        timecode.parse("abc", 30)
