"""Multilingual speech recognition with faster-whisper.

The audio is cut into speech regions (VAD); the language of each region is detected among the
allowed languages, then consecutive regions of one language (at most ~28 s together) are
transcribed in that language with word timestamps. faster_whisper is imported lazily.
"""
from __future__ import annotations

import glob
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from .model import MAIN_LANG, Word

MODEL_NAME = "large-v3"
SAMPLE_RATE = 16000
ALLOWED_LANGS = ("ko", "en", "zh", "ja")
MAX_CHUNK = 28.0      # seconds of audio per recognition chunk (whisper window is 30 s)
LONG_GAP = 3.0       # a silence this long always ends a chunk (whisper invents words in silence)
SHORT_CHUNK = 2.0     # chunks shorter than this keep the previous language unless sure
SURE = 0.8
GPU_BEAM = 5
CPU_BEAM = 2
IMPORT_REASON = "음성 인식 구성요소(faster-whisper)가 설치되어 있지 않습니다"
NO_GPU_REASON = "그래픽카드용 구성요소를 찾지 못했습니다"
_GPU_HINTS = ("cuda", "cudnn", "cublas", "cufft", "curand", "nvrtc", "gpu")
DEV_MODELS = Path(__file__).resolve().parents[1] / "models"


@dataclass
class LangWord:
    word: Word
    lang: str


class Recognizer(Protocol):
    def speech_regions(self, audio: np.ndarray) -> list[tuple[float, float]]: ...
    def detect(self, audio: np.ndarray) -> list[tuple[str, float]]: ...
    def transcribe(self, audio: np.ndarray, lang: str) -> list[Word]: ...


# ------------------------------------------------------------------ pure helpers

def split_long(regions: list[tuple[float, float]], max_len: float = MAX_CHUNK
               ) -> list[tuple[float, float]]:
    """Sorted regions; one longer than `max_len` s is split evenly."""
    out: list[tuple[float, float]] = []
    for s, e in sorted(regions):
        if e <= s:
            continue
        n = max(1, int(np.ceil((e - s) / max_len - 1e-9)))
        step = (e - s) / n
        out += [(s + i * step, s + (i + 1) * step) for i in range(n)]
    return out


def make_chunks(regions: list[tuple[float, float]], max_len: float = MAX_CHUNK,
                langs: list[str] | None = None) -> list[tuple[float, float]]:
    """Merge consecutive speech regions while the chunk stays within `max_len` s, no long
    silence lies inside it and (with `langs`) the language stays the same."""
    regions = split_long(regions, max_len) if langs is None else regions
    chunks: list[list] = []
    for i, (s, e) in enumerate(regions):
        lang = langs[i] if langs is not None else None
        if (chunks and e - chunks[-1][0] <= max_len + 1e-9 and s - chunks[-1][1] < LONG_GAP
                and chunks[-1][2] == lang):
            chunks[-1][1] = max(chunks[-1][1], e)
            continue
        chunks.append([s, e, lang])
    return [(s, e) for s, e, _ in chunks]


def pick_language(probs: list[tuple[str, float]], allowed: tuple[str, ...], prev: str | None,
                  duration: float) -> str:
    """Most probable allowed language; a short region keeps the previous language unless the
    detection is sure."""
    allowed_probs = [(l, p) for l, p in probs if l in allowed]
    if not allowed_probs:
        return prev or MAIN_LANG
    lang, p = max(allowed_probs, key=lambda x: x[1])
    total = sum(p2 for _, p2 in allowed_probs) or 1.0
    if prev and duration < SHORT_CHUNK and p / total < SURE:
        return prev
    return lang


def keep_only(audio: np.ndarray, spans, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Silence everything outside `spans` ([[start, end], ...] s; empty = keep all), so only
    the chosen parts of a file are recognised and diarized while times stay file times."""
    if not spans:
        return audio
    out = np.zeros_like(audio)
    for a, b in spans:
        i, j = max(0, int(a * sr)), min(len(audio), int(np.ceil(b * sr)))
        out[i:j] = audio[i:j]
    return out


DETECT_SHARE = 0.15   # part of the progress bar spent on language detection


def recognize(audio: np.ndarray, rec: Recognizer, allowed: tuple[str, ...] = ALLOWED_LANGS,
              progress: Callable[[float], None] | None = None) -> list[LangWord]:
    """Words of the whole audio (seconds in `audio`) with their language. The language is
    detected per speech region (a speaker turn is usually its own region), then regions of the
    same language are recognised together."""
    duration = len(audio) / SAMPLE_RATE
    regions = [(s, e) for s, e in split_long(rec.speech_regions(audio))
               if e - s >= 0.25]
    langs: list[str] = []
    prev: str | None = None
    for s, e in regions:
        piece = audio[int(s * SAMPLE_RATE):int(e * SAMPLE_RATE)]
        prev = pick_language(rec.detect(piece), allowed, prev, e - s)
        langs.append(prev)
        if progress and duration > 0:
            progress(DETECT_SHARE * min(1.0, e / duration))
    chunks = make_chunks(regions, MAX_CHUNK, langs)
    lang_at = {}
    for (s, e), lang in zip(regions, langs):
        lang_at.setdefault(next(c for c in chunks if c[0] <= s + 1e-9 and e <= c[1] + 1e-9), lang)
    out: list[LangWord] = []
    for s, e in chunks:
        lang = lang_at[(s, e)]
        piece = audio[int(s * SAMPLE_RATE):int(e * SAMPLE_RATE)]
        for w in rec.transcribe(piece, lang):
            ws, we = min(w.start + s, e), min(max(w.end + s, w.start + s), e)
            out.append(LangWord(Word(round(ws, 3), round(we, 3), w.text), lang))
        if progress and duration > 0:
            progress(DETECT_SHARE + (1 - DETECT_SHARE) * min(1.0, e / duration))
    out.sort(key=lambda lw: lw.word.start)
    return out


# ------------------------------------------------------------------ faster-whisper

def model_path() -> str:
    """PREVIEWNOTE_ASR_MODEL -> <exe dir>/models/<name> -> _MEIPASS/models/<name> ->
    models/<name> beside the package (build cache) -> bare name (downloads)."""
    env = os.environ.get("PREVIEWNOTE_ASR_MODEL")
    if env and Path(env).is_dir():
        return env
    candidates = [Path(sys.executable).parent / "models" / MODEL_NAME]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "models" / MODEL_NAME)
    candidates.append(DEV_MODELS / MODEL_NAME)
    for c in candidates:
        if c.is_dir():
            return str(c)
    return MODEL_NAME


def add_cuda_dll_dirs() -> list[str]:
    """Windows: put every nvidia/*/bin folder on the DLL search path and PATH."""
    if os.name != "nt" or not hasattr(os, "add_dll_directory"):
        return []
    roots = [Path(p) for p in sys.path if p]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    roots.append(Path(sys.executable).parent)
    added: list[str] = []
    for root in roots:
        for d in glob.glob(str(root / "nvidia" / "*" / "bin")):
            if d in added or not os.path.isdir(d):
                continue
            try:
                os.add_dll_directory(d)
                added.append(d)
            except OSError:
                pass
    if added:
        os.environ["PATH"] = os.pathsep.join(added + [os.environ.get("PATH", "")])
        import ctypes
        load = getattr(ctypes, "WinDLL", ctypes.CDLL)
        for name in ("cublasLt64_12.dll", "cublas64_12.dll", "cudnn64_9.dll"):
            path = next((os.path.join(d, name) for d in added
                         if os.path.isfile(os.path.join(d, name))), None)
            if path:
                try:
                    load(path)
                except OSError:
                    pass
    return added


def looks_like_gpu_error(exc: BaseException) -> bool:
    return isinstance(exc, RuntimeError) and any(h in str(exc).lower() for h in _GPU_HINTS)


class WhisperRecognizer:
    """Recognizer backed by faster-whisper (cuda/float16, falling back to cpu/int8)."""

    def __init__(self, device: str | None = None):
        from faster_whisper import WhisperModel  # ImportError propagates
        self._cls = WhisperModel
        self.reason = ""
        devices = [("cuda", "float16"), ("cpu", "int8")]
        if device == "cpu":
            devices = [("cpu", "int8")]
        last: Exception | None = None
        for dev, ctype in devices:
            try:
                self._load(dev, ctype)
                return
            except ImportError:
                raise
            except Exception as exc:  # noqa: BLE001 - any CUDA init failure -> cpu
                last = exc
                self.reason = (str(exc) or type(exc).__name__)[:200]
        raise RuntimeError(f"음성 인식 모델을 불러올 수 없습니다: {last}") from last

    def _load(self, device: str, ctype: str) -> None:
        opts: dict = {"device": device, "compute_type": ctype}
        if device == "cpu":
            opts["cpu_threads"] = max(4, (os.cpu_count() or 8) // 2)
        self.model = self._cls(model_path(), **opts)
        self.device = device

    def _gpu_guard(self, fn):
        try:
            return fn()
        except RuntimeError as exc:
            if self.device != "cuda" or not looks_like_gpu_error(exc):
                raise
            self.reason = str(exc)[:200]
            self._load("cpu", "int8")
            return fn()

    def speech_regions(self, audio: np.ndarray) -> list[tuple[float, float]]:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        ts = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=500,
                                                     speech_pad_ms=200))
        return [(t["start"] / SAMPLE_RATE, t["end"] / SAMPLE_RATE) for t in ts]

    def detect(self, audio: np.ndarray) -> list[tuple[str, float]]:
        _lang, _p, probs = self._gpu_guard(lambda: self.model.detect_language(audio=audio))
        return [(l, float(p)) for l, p in probs]

    def transcribe(self, audio: np.ndarray, lang: str) -> list[Word]:
        beam = GPU_BEAM if self.device == "cuda" else CPU_BEAM

        def run():
            segs, _ = self.model.transcribe(
                audio, language=lang, word_timestamps=True, vad_filter=False,
                condition_on_previous_text=False, beam_size=beam)
            words = []
            for seg in segs:
                for w in getattr(seg, "words", None) or []:
                    if (w.word or "").strip():
                        words.append(Word(float(w.start), float(w.end), w.word))
            return words
        return self._gpu_guard(run)
