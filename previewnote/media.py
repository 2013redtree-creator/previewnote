"""ffmpeg/ffprobe access: file info (with source timecode) and audio decoding."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

VIDEO_EXTS = {".mp4", ".mov", ".mxf", ".mts", ".m2ts", ".m4v", ".avi", ".mkv"}
AUDIO_EXTS = {".wav", ".bwf", ".mp3", ".m4a", ".aac", ".flac"}


def bundle_dirs() -> list[Path]:
    """Where a PyInstaller build keeps data: _MEIPASS and the exe folder."""
    dirs = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass))
    dirs.append(Path(sys.executable).parent)
    return dirs


def _resolve_ffmpeg() -> str:
    env = os.environ.get("PREVIEWNOTE_FFMPEG")
    if env:
        return env
    for base in bundle_dirs():
        bundled = base / "ffmpeg" / "ffmpeg.exe"
        if bundled.exists():
            return str(bundled)
    return shutil.which("ffmpeg") or "ffmpeg"


def _resolve_ffprobe() -> str:
    exe = "ffprobe.exe" if FFMPEG.lower().endswith(".exe") else "ffprobe"
    sibling = Path(FFMPEG).with_name(exe)
    if sibling.exists():
        return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def no_window() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


FFMPEG: str = _resolve_ffmpeg()
FFPROBE: str = _resolve_ffprobe()


@dataclass
class MediaInfo:
    duration: float
    fps: float          # 0 for audio-only files
    width: int
    height: int
    audio_channels: int
    timecode: str | None  # source start timecode as written in the file, e.g. "01:00:00;00"


def _rate(s: str) -> float:
    num, _, den = s.partition("/")
    d = float(den) if den else 1.0
    return float(num) / d if d else 0.0


def is_ntsc(fps: float) -> bool:
    return fps > 0 and fps != round(fps) and any(
        abs(fps - n * 1000 / 1001) < 0.01 for n in (24, 30, 48, 60, 120))


def _find_timecode(data: dict) -> str | None:
    tags = [data.get("format", {}).get("tags", {})]
    tags += [s.get("tags", {}) for s in data.get("streams", [])]
    for t in tags:
        for k, v in t.items():
            if k.lower() == "timecode" and v:
                return str(v).strip()
    return None


def parse_probe(data: dict) -> MediaInfo:
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    w, h = int(video.get("width", 0) or 0), int(video.get("height", 0) or 0)
    rot = video.get("tags", {}).get("rotate")
    for sd in video.get("side_data_list", []):
        if "rotation" in sd:
            rot = sd["rotation"]
    if rot is not None and round(float(rot)) % 180 == 90:
        w, h = h, w
    fps = 0.0
    if video:
        fps = _rate(video.get("avg_frame_rate") or "0") or _rate(video.get("r_frame_rate") or "0")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0.0)
    return MediaInfo(duration=duration, fps=fps, width=w, height=h,
                     audio_channels=int(audio.get("channels", 0) or 0),
                     timecode=_find_timecode(data))


def probe(path: str) -> MediaInfo:
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, check=True, **no_window()).stdout
    return parse_probe(json.loads(out))


def read_audio(path: str, sr: int = 16000, start: float = 0.0,
               dur: float | None = None) -> np.ndarray:
    """Decode audio to float32 mono (all channels mixed) in [-1, 1]."""
    cmd = [FFMPEG, "-v", "error"]
    if start:
        cmd += ["-ss", f"{start}"]
    if dur is not None:
        cmd += ["-t", f"{dur}"]
    cmd += ["-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True, **no_window()).stdout
    return np.frombuffer(out, dtype="<f4").astype(np.float32, copy=True)
