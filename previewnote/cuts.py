"""Edited note -> rough-cut plan: source pieces in note order, markers and word times on the
output timeline.

Material that stays continuous in the note (nothing removed between two kept words of the
same file, in their original order) stays one piece, pauses included. Elsewhere a piece starts
PAD_IN before its first word and ends PAD_OUT after its last, but never past the midpoint to a
removed neighbour word.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import ranges as ranges_mod
from .media import is_ntsc
from .model import NoteData, speaker_label
from .note import Edit

PAD_IN = 0.15
PAD_OUT = 0.25
DEFAULT_FPS = 29.97

Atom = tuple[int, int]  # (paragraph id, word index); -1 = a silence paragraph


@dataclass
class Piece:
    file: int
    in_f: int        # source frames (sequence rate) from the file's first frame
    out_f: int
    start_f: int     # where it starts on the output timeline

    @property
    def length(self) -> int:
        return self.out_f - self.in_f


@dataclass
class TimedWord:
    text: str
    start: float      # output seconds
    end: float
    space_before: bool
    pid: int


@dataclass
class OutMarker:
    time: float
    name: str
    color: str
    comment: str = ""


@dataclass
class BlockSpan:
    pid: int
    start: float
    end: float
    lang: str | None
    pron: str
    trans: str
    partial: bool


@dataclass
class Plan:
    pieces: list[Piece]
    words: list[TimedWord]
    markers: list[OutMarker]
    spans: list[BlockSpan]
    fps: float
    ntsc: bool
    width: int
    height: int
    joints: list[float] = field(default_factory=list)  # output seconds where pieces meet

    @property
    def length_f(self) -> int:
        return self.pieces[-1].start_f + self.pieces[-1].length if self.pieces else 0


def sequence_format(data: NoteData) -> tuple[float, bool, int, int]:
    """fps, ntsc, width, height of the first video file (else 29.97 1920x1080)."""
    for f in data.files:
        if f.fps > 0 and f.width:
            base = round(f.fps)
            ntsc = is_ntsc(f.fps)
            return (base * 1000 / 1001 if ntsc else float(base)), ntsc, f.width, f.height
    return DEFAULT_FPS, True, 1920, 1080


def _atoms(data: NoteData) -> tuple[dict[Atom, tuple[float, float]], dict[Atom, Atom],
                                     dict[Atom, Atom], dict[Atom, int]]:
    """Span of every atom, its successor and predecessor within its file, and its file."""
    span: dict[Atom, tuple[float, float]] = {}
    nxt: dict[Atom, Atom] = {}
    prv: dict[Atom, Atom] = {}
    fil: dict[Atom, int] = {}
    for fi in range(len(data.files)):
        order: list[Atom] = []
        for p in sorted((p for p in data.paragraphs if p.file == fi), key=lambda p: p.start):
            if p.silence:
                order.append((p.id, -1))
                span[(p.id, -1)] = (p.start, p.end)
            else:
                for i, w in enumerate(p.words):
                    order.append((p.id, i))
                    span[(p.id, i)] = (w.start, w.end)
        rng = data.files[fi].ranges

        def part(at: Atom) -> int:
            return ranges_mod.index_of(rng, sum(span[at]) / 2)
        for a, b in zip(order, order[1:]):
            if part(a) != part(b):
                continue  # the material between two chosen parts was never in the note
            nxt[a], prv[b] = b, a
        for a in order:
            fil[a] = fi
    return span, nxt, prv, fil


def _word_neighbour(a: Atom, link: dict[Atom, Atom]) -> Atom | None:
    """Nearest word atom (not silence) following `link` from `a`."""
    b = link.get(a)
    if b is None or b[1] == -1:
        return None  # file edge, or a silence lies between: it gives room, no clamp needed
    return b


def plan(data: NoteData, edit: Edit, names: dict[str, str] | None = None) -> Plan:
    fps, ntsc, width, height = sequence_format(data)
    names = names if names is not None else edit.names
    span, nxt, prv, fil = _atoms(data)
    by_id = {p.id: p for p in data.paragraphs}

    seq: list[tuple[Atom, int]] = []  # (atom, block index)
    for bi, b in enumerate(edit.blocks):
        if b.silence:
            seq.append(((b.pid, -1), bi))
        else:
            seq += [((b.pid, kw.index), bi) for kw in b.words]

    runs: list[list[Atom]] = []
    for atom, _bi in seq:
        if runs and nxt.get(runs[-1][-1]) == atom:
            runs[-1].append(atom)
        else:
            runs.append([atom])

    pieces: list[Piece] = []
    pos = 0
    run_of: dict[Atom, int] = {}
    for ri, run in enumerate(runs):
        first, last = run[0], run[-1]
        f = data.files[fil[first]]
        a, b = span[first][0], span[last][1]
        if first[1] != -1:
            a -= PAD_IN
            pw = _word_neighbour(first, prv)
            if pw is not None:
                a = max(a, (span[pw][1] + span[first][0]) / 2)
        if last[1] != -1:
            b += PAD_OUT
            nw = _word_neighbour(last, nxt)
            if nw is not None:
                b = min(b, (span[last][1] + span[nw][0]) / 2)
        a, b = max(a, 0.0), min(b, f.duration) if f.duration > 0 else b
        in_f, out_f = round(a * fps), round(b * fps)
        if out_f <= in_f:
            out_f = in_f + 1
        pieces.append(Piece(fil[first], in_f, out_f, pos))
        pos += out_f - in_f
        for at in run:
            run_of[at] = ri

    def out_time(at: Atom, t: float) -> float:
        pc = pieces[run_of[at]]
        return pc.start_f / fps + min(max(t - pc.in_f / fps, 0.0), pc.length / fps)

    words: list[TimedWord] = []
    spans: list[BlockSpan] = []
    markers: list[OutMarker] = []
    for b in edit.blocks:
        p = by_id[b.pid]
        if b.silence:
            at = (b.pid, -1)
            s, e = out_time(at, p.start), out_time(at, p.end)
        else:
            for kw in b.words:
                at = (b.pid, kw.index)
                words.append(TimedWord(kw.display, out_time(at, kw.word.start),
                                       out_time(at, kw.word.end), kw.space_before, b.pid))
            s = out_time((b.pid, b.words[0].index), b.words[0].word.start)
            e = out_time((b.pid, b.words[-1].index), b.words[-1].word.end)
        spans.append(BlockSpan(b.pid, s, e, p.lang, b.pron, b.trans, b.partial))
        who = "(말 없음)" if p.silence else (names.get(p.speaker or "") or speaker_label(p.speaker))
        comment = b.trans[:200] if b.trans else ""
        markers.append(OutMarker(s, f"#{b.pid} {who}", "blue", comment))
        for kind, text in b.markers:
            markers.append(_marker(kind, text, s))
    end = pos / fps
    for kind, text in edit.end_markers:
        markers.append(_marker(kind, text, end))

    joints: list[float] = []
    for i in range(1, len(pieces)):
        prev, cur = pieces[i - 1], pieces[i]
        t = cur.start_f / fps
        joints.append(t)
        if cur.file < prev.file or (cur.file == prev.file and cur.in_f < prev.out_f):
            markers.append(OutMarker(t, "[순서 변경]", "yellow",
                                     f"원본 {data.files[cur.file].path.replace(chr(92), '/').rsplit('/', 1)[-1]}"))
    markers.sort(key=lambda m: m.time)
    return Plan(pieces, words, markers, spans, fps, ntsc, width, height, joints)


def _marker(kind: str, text: str, t: float) -> OutMarker:
    if kind == "heading":
        return OutMarker(t, f"## {text}", "green")
    if kind == "check":
        return OutMarker(t, "[확인]", "red")
    return OutMarker(t, f"메모: {text}"[:60], "orange", text)
