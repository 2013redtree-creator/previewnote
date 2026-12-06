from previewnote.model import Word
from previewnote.speakers import assign


def test_assign_overlap_nearest_and_renumber():
    ws = [Word(0.0, 0.5, "a"), Word(1.0, 1.5, "b"), Word(3.0, 3.2, "c"), Word(9.0, 9.2, "d")]
    segs = [(0.0, 0.6, 7), (0.9, 2.0, 3), (3.5, 4.0, 7)]
    assert assign(ws, segs) == [1, 2, 1, None]
