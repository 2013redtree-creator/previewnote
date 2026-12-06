"""SMPTE timecode <-> frame counts (non-drop and 29.97/59.94 drop-frame)."""
from __future__ import annotations

import re

_TC = re.compile(r"^(\d{1,2})[:;.](\d{2})[:;.](\d{2})([:;.])(\d{2})$")


def timebase(fps: float) -> int:
    """Nominal frames per second used for counting (29.97 -> 30)."""
    return max(1, round(fps)) if fps > 0 else 30


def _drop_count(base: int) -> int:
    return 2 if base == 30 else 4 if base == 60 else 0


def parse(tc: str, base: int) -> tuple[int, bool]:
    """'01:00:00;00' -> (frame count, drop_frame). Raises ValueError for anything else."""
    m = _TC.match(tc.strip())
    if not m:
        raise ValueError(f"timecode not understood: {tc!r}")
    h, mi, s, sep, f = int(m[1]), int(m[2]), int(m[3]), m[4], int(m[5])
    drop = sep == ";" and _drop_count(base) > 0
    frames = ((h * 60 + mi) * 60 + s) * base + f
    if drop:
        d = _drop_count(base)
        total_min = h * 60 + mi
        frames -= d * (total_min - total_min // 10)
    return frames, drop


def format(frames: int, base: int, drop: bool = False) -> str:
    """Frame count -> 'HH:MM:SS:FF' (';' before the frames when drop-frame). Wraps at 24 h."""
    frames = max(0, int(frames))
    if drop and _drop_count(base):
        d = _drop_count(base)
        per_10min = base * 600 - d * 9
        per_min = base * 60 - d
        tens, rem = divmod(frames, per_10min)
        if rem > d:
            frames += d * 9 * tens + d * ((rem - d) // per_min)
        else:
            frames += d * 9 * tens
    f = frames % base
    s = frames // base
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    sep = ";" if drop and _drop_count(base) else ":"
    return f"{h % 24:02d}:{m:02d}:{s:02d}{sep}{f:02d}"


def at(seconds: float, fps: float, start_frames: int = 0, drop: bool = False) -> str:
    """Source timecode of a moment `seconds` into a file whose first frame is `start_frames`."""
    real = fps if fps > 0 else 30.0
    return format(start_frames + round(seconds * real), timebase(real), drop)
