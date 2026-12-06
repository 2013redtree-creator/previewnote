"""Speaker diarization (who speaks when) with sherpa-onnx; no account or token needed.

Models (downloaded by build_windows.bat into models/diarization):
  segmentation.onnx  pyannote segmentation 3.0 (MIT)
  embedding.onnx     3D-Speaker ERes2Net (Apache-2.0)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

import numpy as np

from .model import Word

DIR_NAME = "diarization"
SEG_MODEL = "segmentation.onnx"
EMB_MODEL = "embedding.onnx"
THRESHOLD = 0.6      # clustering distance; higher = fewer speakers
NEAREST = 1.0        # a word outside every segment takes the nearest one within this many s

Segment = tuple[float, float, int]  # (start, end, speaker index)


def model_dir() -> Path | None:
    env = os.environ.get("PREVIEWNOTE_DIAR_MODELS")
    cands = [Path(env)] if env else []
    cands.append(Path(sys.executable).parent / "models" / DIR_NAME)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cands.append(Path(meipass) / "models" / DIR_NAME)
    cands.append(Path(__file__).resolve().parents[1] / "models" / DIR_NAME)
    for c in cands:
        if (c / SEG_MODEL).is_file() and (c / EMB_MODEL).is_file():
            return c
    return None


def diarize(audio: np.ndarray, sr: int = 16000, models: Path | None = None,
            progress: Callable[[float], None] | None = None) -> list[Segment]:
    """Speaker segments of 16 kHz mono audio. Raises RuntimeError (Korean) when unavailable."""
    try:
        import sherpa_onnx as so
    except ImportError as exc:
        raise RuntimeError("화자 구분 구성요소(sherpa-onnx)가 설치되어 있지 않습니다") from exc
    models = models or model_dir()
    if models is None:
        raise RuntimeError("화자 구분 모델을 찾지 못했습니다")
    threads = max(1, min(4, (os.cpu_count() or 4) // 2))
    cfg = so.OfflineSpeakerDiarizationConfig(
        segmentation=so.OfflineSpeakerSegmentationModelConfig(
            pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(models / SEG_MODEL)), num_threads=threads),
        embedding=so.SpeakerEmbeddingExtractorConfig(
            model=str(models / EMB_MODEL), num_threads=threads),
        clustering=so.FastClusteringConfig(num_clusters=-1, threshold=THRESHOLD),
        min_duration_on=0.3, min_duration_off=0.5)
    if not cfg.validate():
        raise RuntimeError("화자 구분 모델 설정이 올바르지 않습니다")
    sd = so.OfflineSpeakerDiarization(cfg)
    if sd.sample_rate != sr:
        raise RuntimeError(f"화자 구분 모델의 샘플레이트가 다릅니다 ({sd.sample_rate})")

    def cb(done: int, total: int) -> int:
        if progress and total:
            progress(done / total)
        return 0
    result = sd.process(audio, callback=cb)
    return [(float(s.start), float(s.end), int(s.speaker)) for s in result.sort_by_start_time()]


def assign(words: list[Word], segments: list[Segment]) -> list[int | None]:
    """Speaker number (1-based, by order of first appearance) for each word: the segment that
    overlaps it most, else the nearest within NEAREST s, else None."""
    raw: list[int | None] = []
    for w in words:
        best, best_ov = None, 0.0
        for s, e, spk in segments:
            ov = min(e, w.end) - max(s, w.start)
            if ov > best_ov:
                best, best_ov = spk, ov
        if best is None:
            mid = (w.start + w.end) / 2
            near = [(min(abs(mid - s), abs(mid - e)), spk) for s, e, spk in segments]
            near = [x for x in near if x[0] <= NEAREST]
            if near:
                best = min(near)[1]
        raw.append(best)
    order: dict[int, int] = {}
    out: list[int | None] = []
    for r in raw:
        if r is None:
            out.append(None)
            continue
        if r not in order:
            order[r] = len(order) + 1
        out.append(order[r])
    return out
