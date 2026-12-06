"""Words of one file -> note paragraphs (and silence paragraphs)."""
from __future__ import annotations

from .model import Paragraph, Word

PAUSE_SPLIT = 1.0     # a pause this long starts a new paragraph
MAX_PARA = 30.0       # paragraphs are split at a sentence end after this many seconds
HARD_MAX = 45.0       # ... and at any word after this many
SILENCE_MIN = 2.0     # gaps this long become "(말 없음 N초)" paragraphs
_SENTENCE_END = tuple(".?!。？！…")


def _ends_sentence(w: Word) -> bool:
    return w.text.strip().endswith(_SENTENCE_END)


def build(words: list[Word], langs: list[str], speakers: list[str | None], file_index: int,
          duration: float, first_id: int, start: float = 0.0) -> list[Paragraph]:
    """Paragraphs in time order for the span `start`..`duration` s of the file; ids count up
    from `first_id`."""
    out: list[Paragraph] = []
    next_id = first_id

    def silence(a: float, b: float) -> None:
        nonlocal next_id
        if b - a >= SILENCE_MIN - 1e-9:
            out.append(Paragraph(next_id, file_index, round(a, 3), round(b, 3), None, None,
                                 silence=True))
            next_id += 1

    cur: list[int] = []

    def flush() -> None:
        nonlocal next_id, cur
        if not cur:
            return
        ws = [words[i] for i in cur]
        out.append(Paragraph(next_id, file_index, ws[0].start, max(w.end for w in ws),
                             speakers[cur[0]], langs[cur[0]], ws))
        next_id += 1
        cur = []

    last_end = start
    for i, w in enumerate(words):
        if cur:
            first, prev = words[cur[0]], words[cur[-1]]
            length = w.end - first.start
            split = (w.start - prev.end >= PAUSE_SPLIT
                     or speakers[i] != speakers[cur[-1]]
                     or langs[i] != langs[cur[-1]]
                     or (length > MAX_PARA and _ends_sentence(prev))
                     or length > HARD_MAX)
            if split:
                flush()
        if not cur:
            silence(last_end, w.start)
        cur.append(i)
        last_end = max(last_end, w.end)
    flush()
    silence(last_end, duration)
    return out
