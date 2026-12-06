"""Parts of a source file to put in the note ("구간"), typed by the user one per line:

    01:00:10:00 - 01:05:00:00     source timecode (HH:MM:SS:FF, as Premiere shows it)
    10:00 ~ 15:30                 time from the start of the file (MM:SS, HH:MM:SS or seconds)

An empty text means the whole file.
"""
from __future__ import annotations

import re

from . import timecode

Range = tuple[float, float]
_SEP = re.compile(r"\s*(?:~|–|—|\s-\s|-(?=\s*\d))\s*")


class RangeError(ValueError):
    """Korean message for the user."""


def parse_time(text: str, fps: float, tc_start: int = 0) -> float:
    """Seconds from the file's first frame."""
    s = text.strip()
    if not s:
        raise RangeError("시간이 비어 있습니다")
    parts = re.split(r"[:;]", s)
    try:
        if len(parts) == 4:  # source timecode
            base = timecode.timebase(fps or 30)
            frames, _drop = timecode.parse(s, base)
            real = fps or 30.0
            rel = frames - tc_start
            if rel < 0:
                raise RangeError(f"{s} 는 파일 시작 TC보다 앞입니다")
            return rel / real  # a timecode counts real frames
        nums = [float(p) for p in parts]
    except RangeError:
        raise
    except ValueError:
        raise RangeError(f"'{s}' 를 시간으로 읽을 수 없습니다") from None
    if len(nums) > 3 or any(n < 0 for n in nums):
        raise RangeError(f"'{s}' 를 시간으로 읽을 수 없습니다")
    sec = 0.0
    for n in nums:
        sec = sec * 60 + n
    return sec


def parse(text: str, fps: float, tc_start: int, duration: float) -> list[Range]:
    """Sorted, merged ranges within the file. Raises RangeError (Korean)."""
    out: list[Range] = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith(("#", "//")):
            continue
        bits = _SEP.split(line)
        if len(bits) != 2:
            raise RangeError(f"{n}번째 줄 '{line}': '시작 - 끝' 형태로 적으세요")
        a = parse_time(bits[0], fps, tc_start)
        b = parse_time(bits[1], fps, tc_start)
        if b <= a:
            raise RangeError(f"{n}번째 줄 '{line}': 끝이 시작보다 뒤여야 합니다")
        if duration > 0:
            if a >= duration:
                raise RangeError(f"{n}번째 줄 '{line}': 영상 길이를 넘었습니다")
            b = min(b, duration)
        out.append((round(a, 3), round(b, 3)))
    out.sort()
    merged: list[Range] = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def index_of(ranges: list[Range] | list[list[float]], t: float) -> int:
    """Which range a moment belongs to (0 when the whole file is used); -1 = outside all."""
    if not ranges:
        return 0
    for i, (a, b) in enumerate(ranges):
        if a - 1e-6 <= t <= b + 1e-6:
            return i
    return -1


def label(ranges, fps: float, tc_start: int, drop: bool) -> str:
    return ", ".join(f"{timecode.at(a, fps, tc_start, drop)} ~ {timecode.at(b, fps, tc_start, drop)}"
                     for a, b in ranges)
