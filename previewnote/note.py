"""The Notepad preview note: writing it, and reading the editor's version back.

Layout (UTF-8, CRLF):

    ※ ...usage lines...
    [화자 이름]
    파일1 화자1 =
    ==== [파일 1] A001.MP4 | 길이 00:42:10 | 시작 TC 01:00:00:00 ====
    [#12 01:12:34:10 EN] 화자1
    When we first started, there weren't many people around.
    발음: 웬 위 퍼스트 스타티드, ...
    번역: 저희가 처음 시작했을 때는 ...
    [#14 01:12:52:20] (말 없음 6.2초)
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import datetime

from . import align as align_mod
from . import ranges as ranges_mod
from . import timecode
from .model import MAIN_LANG, NoteData, Paragraph, Word, speaker_label

COMMENT = "※"
SKIP = "//"
PRON = "발음:"
TRANS = "번역:"
MEMO = "메모:"
HEADING = "##"
CHECK = "[확인]"
NAMES_HEADER = "[화자 이름]"
NEWLINE = "\r\n"

_TAG = re.compile(r"^\s*\[#(\d+)\b[^\]]*\](.*)$")
_NAME = re.compile(r"^\s*파일\s*(\d+)\s*화자\s*(\d+)\s*=\s*(.*)$")
_FILE_HDR = re.compile(r"^\s*(?:={3,}|-{3,}).*\[파일")
_PREFIX = re.compile(r"^\s*(발음|번역|메모)\s*[:：]\s*(.*)$")

USAGE = [
    "※ 프리뷰 노트 ({when} 만듦). 고친 뒤 저장하고 프로그램의 '노트로 가편집'에 넣으세요.",
    "※ 필요 없는 말은 지우거나 줄 맨 앞에 // 를 붙이세요. [#번호 ...] 줄부터 다음 [#번호] 줄 앞까지가 한 단락이며, 단락을 통째로 옮기면 순서가 바뀝니다.",
    "※ '메모:'로 시작하는 줄은 Premiere 마커, '##'로 시작하는 줄은 제목 마커가 됩니다. 문장 안에 [확인]을 넣으면 확인 마커가 남습니다.",
    "※ '발음:', '번역:' 줄은 참고용이라 컷에 영향이 없습니다(고치면 발음·번역 자막에 반영). [#번호] 줄의 번호는 고치지 마세요.",
    "※ 같은 폴더의 '{data}' 파일에 단어별 시간이 들어 있습니다. 함께 두고 지우지 마세요.",
]


def _dur(sec: float) -> str:
    s = int(round(sec))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def para_tc(data: NoteData, p: Paragraph) -> str:
    f = data.files[p.file]
    return timecode.at(p.start, f.fps, f.tc_start, f.tc_drop)


def render(data: NoteData, data_name: str, names: dict[str, str] | None = None,
           when: datetime | None = None) -> str:
    names = names or {}
    when = when or datetime.now()
    lines = [u.format(when=when.strftime("%Y-%m-%d %H:%M"), data=data_name) for u in USAGE]
    keys = sorted({p.speaker for p in data.paragraphs if p.speaker},
                  key=lambda k: tuple(int(x) for x in k.split(":")))
    if keys:
        lines += ["", NAMES_HEADER + " (= 오른쪽에 이름을 적으면 마커와 자막에 쓰입니다)"]
        for k in keys:
            fno, sno = k.split(":")
            lines.append(f"파일{fno} 화자{sno} = {names.get(k, '')}".rstrip() + " ")
    for fi, f in enumerate(data.files):
        name = f.path.replace("\\", "/").rsplit("/", 1)[-1]
        tc = timecode.format(f.tc_start, timecode.timebase(f.fps), f.tc_drop)
        part = f" | 구간 {len(f.ranges)}곳" if f.ranges else ""
        lines += ["", f"==================== [파일 {fi + 1}] {name} | 길이 {_dur(f.duration)} "
                      f"| 시작 TC {tc}{part} ===================="]
        cur_range = None
        for p in (p for p in data.paragraphs if p.file == fi):
            r = ranges_mod.index_of(f.ranges, (p.start + p.end) / 2)
            if f.ranges and r != cur_range and r >= 0:
                cur_range = r
                a, b = f.ranges[r]
                lines += ["", f"---------- [파일 {fi + 1} 구간 {r + 1}] "
                              f"{ranges_mod.label([(a, b)], f.fps, f.tc_start, f.tc_drop)} ----------"]
            lines.append("")
            tc = para_tc(data, p)
            if p.silence:
                lines.append(f"[#{p.id} {tc}] (말 없음 {p.end - p.start:.1f}초)")
                continue
            lang = (p.lang or MAIN_LANG).upper()
            who = names.get(p.speaker or "", "") or speaker_label(p.speaker)
            lines.append(f"[#{p.id} {tc} {lang}] {who}")
            lines.append(p.text)
            if p.lang and p.lang != MAIN_LANG:
                if p.pron:
                    lines.append(f"{PRON} {p.pron}")
                if p.trans:
                    lines.append(f"{TRANS} {p.trans}")
    return NEWLINE.join(lines) + NEWLINE


def decode(raw: bytes) -> str:
    """Notepad saves UTF-8 (with or without BOM); older setups save ANSI (cp949)."""
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ------------------------------------------------------------------ reading back

@dataclass
class KeptWord:
    word: Word          # file times
    index: int          # index in its paragraph
    display: str
    space_before: bool


@dataclass
class Block:
    """What survives of one paragraph, in note order."""
    pid: int
    file: int
    silence: bool
    words: list[KeptWord] = field(default_factory=list)
    pron: str = ""
    trans: str = ""
    markers: list[tuple[str, str]] = field(default_factory=list)  # (kind, text) at block start
    partial: bool = False   # some words of a talking paragraph were removed


@dataclass
class Edit:
    blocks: list[Block]
    end_markers: list[tuple[str, str]]
    names: dict[str, str]
    warnings: list[str]
    stats: dict[str, int]


@dataclass
class _Raw:
    pid: int
    tag_rest: str
    text: list[str] = field(default_factory=list)
    pron: list[str] = field(default_factory=list)
    trans: list[str] = field(default_factory=list)
    markers: list[tuple[str, str]] = field(default_factory=list)
    had_pron: bool = False
    had_trans: bool = False


def _scan(text: str) -> tuple[list[_Raw], list[tuple[str, str]], dict[str, str], list[str]]:
    """Split the note into raw paragraphs. Returns (paragraphs, markers after the last
    paragraph, speaker names, text lines before the first paragraph)."""
    raws: list[_Raw] = []
    pending: list[tuple[str, str]] = []
    names: dict[str, str] = {}
    stray: list[str] = []
    in_names = False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(COMMENT) or s.startswith(SKIP) or _FILE_HDR.match(s):
            if _FILE_HDR.match(s):
                in_names = False
            continue
        if s.startswith(NAMES_HEADER):
            in_names = True
            continue
        m = _NAME.match(s)
        if m and (in_names or not raws):
            name = m[3].strip()
            if name:
                names[f"{int(m[1])}:{int(m[2])}"] = name
            continue
        in_names = False
        m = _TAG.match(s)
        if m:
            raws.append(_Raw(int(m[1]), m[2].strip(), markers=pending))
            pending = []
            continue
        if s.startswith(HEADING):
            pending.append(("heading", s.lstrip("#").strip()))
            continue
        m = _PREFIX.match(s)
        kind = m[1] if m else None
        if kind == "메모":
            pending.append(("memo", m[2].strip()))
            continue
        if not raws:
            stray.append(s)
            continue
        cur = raws[-1]
        if kind == "발음":
            cur.pron.append(m[2].strip())
            cur.had_pron = True
        elif kind == "번역":
            cur.trans.append(m[2].strip())
            cur.had_trans = True
        else:
            cur.text.append(s)
    return raws, pending, names, stray


def _short(s: str, n: int = 30) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n] + "…"


def _block(p: Paragraph, body: str, markers: list[tuple[str, str]], pron: str,
           trans: str) -> Block | None:
    res = align_mod.align(p.words, body)
    kept = [KeptWord(w, i, res.display[i], res.space_before[i])
            for i, w in enumerate(p.words) if res.kept[i]]
    if not kept:
        return None
    return Block(p.id, p.file, False, kept, pron, trans, markers,
                 partial=len(kept) < len(p.words))


def _find_orphan(text: str, data: NoteData, seen: set[int], raw_ids: set[int]
                 ) -> Paragraph | None:
    """A paragraph whose tag line is gone from the note and whose text `text` mostly is."""
    t = align_mod.norm(text)
    if len(t) < 6:
        return None
    best, best_score = None, 0.0
    for q in data.paragraphs:
        if q.silence or q.id in seen or q.id in raw_ids or not q.words:
            continue
        qn = align_mod.norm(q.text)
        sm = difflib.SequenceMatcher(None, qn, t, autojunk=False)
        matched = sum(b.size for b in sm.get_matching_blocks())
        score = matched / len(t)
        if score >= 0.8 and matched >= 6 and score > best_score:
            best, best_score = q, score
    return best


def read(text: str, data: NoteData) -> Edit:
    raws, end_markers, names, stray = _scan(text)
    by_id = {p.id: p for p in data.paragraphs}
    warnings: list[str] = []
    stats = {"paragraphs": 0, "new_text": 0, "corrected": 0, "unknown": 0}
    seen: set[int] = set()
    blocks: list[Block] = []
    carry: list[tuple[str, str]] = []
    for s in stray:
        warnings.append(f"단락 밖의 글은 무시했습니다: \"{_short(s)}\"")
        stats["unknown"] += 1
    raw_ids = {r.pid for r in raws}
    for r in raws:
        p = by_id.get(r.pid)
        if p is None:
            warnings.append(f"#{r.pid} 단락은 원래 노트에 없는 번호라 무시했습니다")
            stats["unknown"] += 1
            carry += r.markers
            continue
        if r.pid in seen:
            warnings.append(f"#{r.pid} 단락이 두 번 나와 두 번째는 무시했습니다")
            carry += r.markers
            continue
        seen.add(r.pid)
        markers = carry + r.markers
        carry = []
        body = " ".join(r.text)
        if CHECK in body:
            body = body.replace(CHECK, " ")
            markers.append(("check", "확인"))
        if p.silence:
            if body.strip() and not body.strip().startswith("(말 없음"):
                markers.append(("memo", body.strip()))
            blocks.append(Block(p.id, p.file, True, markers=markers))
            stats["paragraphs"] += 1
            continue
        res = align_mod.align(p.words, body)
        new_text = [t for t in res.inserted if len(align_mod.norm(t)) >= 2]
        stats["corrected"] += res.corrected
        rescued: list[Block] = []
        for t in new_text:
            q = _find_orphan(t, data, seen, raw_ids)
            if q is not None:  # its [#번호] line was deleted but the words were kept
                seen.add(q.id)
                body = body.replace(t, " ", 1)
                b = _block(q, t, [], "", "")
                if b is not None:
                    rescued.append(b)
                    warnings.append(f"#{q.id} 단락은 [#번호] 줄이 없지만 글이 남아 있어 그 자리에 넣었습니다")
                continue
            stats["new_text"] += 1
            if stats["new_text"] <= 5:
                warnings.append(f"#{p.id}: 새로 쓴 글 \"{_short(t)}\"은(는) 컷에 쓰지 않았습니다")
        b = _block(p, body, markers, " ".join(r.pron) if r.had_pron else "",
                   " ".join(r.trans) if r.had_trans else "")
        if b is None:
            carry = markers  # nothing of it is left: its markers go to the next block
        else:
            blocks.append(b)
            stats["paragraphs"] += 1
        blocks += rescued
        stats["paragraphs"] += len(rescued)
    end_markers = carry + end_markers
    kept = {b.pid for b in blocks}
    stats["removed"] = sum(1 for p in data.paragraphs if p.id not in kept)
    return Edit(blocks, end_markers, names, warnings, stats)
