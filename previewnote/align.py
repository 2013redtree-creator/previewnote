"""Match an edited paragraph text back to its recognised words (character-level diff).

Only letters and digits take part in the match, so spacing and punctuation edits are free.
A word is kept when at least half of its characters survive (equal or corrected in place).
Characters typed where nothing was before never create a cut; they ride along as display
text of the word before them.
"""
from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass, field

from .model import Word

KEEP_RATIO = 0.5


def norm_chars(text: str) -> list[tuple[str, int]]:
    """(normalised char, index in `text`) for every letter/digit of `text`."""
    out = []
    for i, ch in enumerate(unicodedata.normalize("NFC", text)):
        cat = unicodedata.category(ch)
        if cat[0] in "LN":
            out.append((ch.casefold(), i))
    return out


def norm(text: str) -> str:
    return "".join(c for c, _ in norm_chars(text))


@dataclass
class Aligned:
    kept: list[bool]                  # per word
    display: list[str]                # per word: edited text shown for it ("" if dropped)
    space_before: list[bool]          # per word: whitespace precedes it in the edited text
    inserted: list[str] = field(default_factory=list)  # runs of new text (raw), >= 1 char
    corrected: int = 0                # words kept whose text was changed


def align(words: list[Word], edited: str) -> Aligned:
    edited = unicodedata.normalize("NFC", edited)
    n = len(words)
    orig: list[str] = []
    owner: list[int] = []
    for i, w in enumerate(words):
        for c, _ in norm_chars(w.text):
            orig.append(c)
            owner.append(i)
    ed = norm_chars(edited)
    ed_chars = [c for c, _ in ed]
    total = [0] * n
    for o in owner:
        total[o] += 1
    same = [0] * n
    repl = [0] * n
    assigned: list[list[int]] = [[] for _ in range(n)]  # edit char positions per word
    inserted: list[str] = []

    sm = difflib.SequenceMatcher(None, orig, ed_chars, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                same[owner[i1 + k]] += 1
                assigned[owner[i1 + k]].append(j1 + k)
        elif tag == "replace":
            for i in range(i1, i2):
                repl[owner[i]] += 1
            span = i2 - i1
            for k in range(j2 - j1):
                o = owner[i1 + min(span - 1, k * span // max(j2 - j1, 1))]
                assigned[o].append(j1 + k)
        elif tag == "insert":
            target = owner[i1 - 1] if i1 > 0 else (owner[i1] if i1 < len(owner) else None)
            raw = edited[ed[j1][1]:ed[j2 - 1][1] + 1]
            inserted.append(raw)
            if target is not None:
                assigned[target].extend(range(j1, j2))

    kept = []
    for i in range(n):
        if total[i] == 0:  # punctuation-only word: follows the word before it
            kept.append(bool(kept and kept[-1]))
        else:
            kept.append((same[i] + repl[i]) / total[i] >= KEEP_RATIO and (same[i] + repl[i]) > 0)
    corrected = sum(1 for i in range(n) if kept[i] and total[i] and repl[i] > 0)

    display = [""] * n
    space_before = [False] * n
    for i in range(n):
        if not kept[i]:
            continue
        pos = sorted(assigned[i])
        if not pos:
            display[i] = words[i].text.strip()
            space_before[i] = words[i].text.startswith(" ")
            continue
        a, b = ed[pos[0]][1], ed[pos[-1]][1] + 1
        while b < len(edited) and not edited[b].isspace() and unicodedata.category(edited[b])[0] not in "LN":
            b += 1  # trailing punctuation typed right after the word
        display[i] = edited[a:b]
        space_before[i] = a > 0 and edited[a - 1].isspace()
    return Aligned(kept, display, space_before, inserted, corrected)
