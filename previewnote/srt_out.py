"""Subtitles (SRT) on the rough-cut timeline: original words, Hangul pronunciation, translation."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .cuts import BlockSpan, Plan, TimedWord

MAX_CHARS = {"ko": 20, "zh": 16, "yue": 16, "ja": 18, "en": 42}
DEFAULT_CHARS = 32
MAX_DUR = 4.0
PAUSE = 0.5
MIN_DUR = 0.7
_EPS = 1e-6


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str


def _join(words: list[TimedWord]) -> str:
    out = ""
    for w in words:
        t = w.text.strip()
        if not t:
            continue
        out += (" " if out and w.space_before else "") + t
    return out


def _fix(cues: list[Cue], out_len: float | None) -> list[Cue]:
    """At least MIN_DUR on screen, never overlapping the next cue, clamped to the timeline."""
    out: list[Cue] = []
    for i, c in enumerate(cues):
        start = max(c.start, out[-1].end if out else c.start)
        end = max(c.end, start + MIN_DUR)
        if i + 1 < len(cues):
            end = min(end, cues[i + 1].start)
        if out_len is not None:
            end = min(end, out_len)
        if end - start < 0.04:
            continue
        out.append(Cue(start, end, c.text))
    return out


def original_cues(plan: Plan) -> list[Cue]:
    lang = {s.pid: s.lang for s in plan.spans}
    groups: list[list[TimedWord]] = []
    for w in plan.words:
        if not w.text.strip():
            continue
        if groups:
            cur = groups[-1]
            prev = cur[-1]
            limit = MAX_CHARS.get(lang.get(w.pid) or "", DEFAULT_CHARS)
            split = (len(_join(cur + [w])) > limit
                     or w.end - cur[0].start > MAX_DUR + _EPS
                     or w.start - prev.end >= PAUSE - _EPS
                     or w.pid != prev.pid
                     or any(prev.end - _EPS <= j <= w.start + _EPS for j in plan.joints))
            if not split:
                cur.append(w)
                continue
        groups.append([w])
    cues = [Cue(g[0].start, g[-1].end, _join(g)) for g in groups]
    return _fix(cues, plan.length_f / plan.fps)


def _pieces(text: str, limit: int) -> list[str]:
    """Split text at spaces/punctuation into lines of at most ~limit characters."""
    tokens = re.findall(r"\S+\s*", text.strip())
    lines: list[str] = []
    cur = ""
    for t in tokens:
        if cur and len((cur + t).strip()) > limit:
            lines.append(cur.strip())
            cur = ""
        cur += t
        if cur.strip().endswith((".", "?", "!", "。", "？", "！")) and len(cur.strip()) >= limit // 2:
            lines.append(cur.strip())
            cur = ""
    if cur.strip():
        lines.append(cur.strip())
    out: list[str] = []
    for line in lines:  # a single token longer than the limit (zh/ja text without spaces)
        while len(line) > limit * 1.5:
            out.append(line[:limit])
            line = line[limit:]
        out.append(line)
    return out


def spread_cues(spans: list[BlockSpan], field: str, limit: int = 20) -> list[Cue]:
    """One paragraph's text (pron or trans) spread over its time on the timeline,
    each line's share in proportion to its length."""
    cues: list[Cue] = []
    for s in spans:
        text = getattr(s, field)
        if not text or s.end <= s.start:
            continue
        lines = _pieces(text, limit)
        total = sum(len(x) for x in lines) or 1
        t = s.start
        for line in lines:
            d = (s.end - s.start) * len(line) / total
            cues.append(Cue(t, t + d, line))
            t += d
    return _fix(cues, None)


def stamp(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(cues: list[Cue]) -> str:
    return "".join(f"{i}\r\n{stamp(c.start)} --> {stamp(c.end)}\r\n{c.text}\r\n\r\n"
                   for i, c in enumerate(cues, 1))


def write(path: str, cues: list[Cue]) -> None:
    """UTF-8 with BOM, CRLF (Premiere reads Korean correctly this way)."""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write(to_srt(cues))
