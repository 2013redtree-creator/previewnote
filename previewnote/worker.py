"""Recognition + diarization in a child process.

A native CUDA/cuDNN failure can kill a process without a Python exception, so the heavy work
runs in a child: its crash becomes a Korean error message instead of a dead window.
"""
from __future__ import annotations

import multiprocessing
import queue as queue_mod
from typing import Callable, Iterator

CRASH_REASON = "음성 인식 프로세스가 비정상 종료되었습니다 (코드 {})"


class AnalysisFailed(RuntimeError):
    """The message is a Korean reason for the user."""


def child_main(tasks: list[str], opts: dict, q) -> None:
    """Messages: ("device", device, reason), ("progress", i, stage, fraction),
    ("warn", text), ("result", i, words [[s, e, text, lang]], segments [[s, e, spk]]),
    ("done",) or ("error", reason)."""
    try:
        from . import media, speakers, transcribe
        transcribe.add_cuda_dll_dirs()
        rec = transcribe.WhisperRecognizer()
        q.put(("device", rec.device, rec.reason))
        allowed = tuple(opts.get("languages") or transcribe.ALLOWED_LANGS)
        diar_ok = bool(opts.get("speakers"))
        for i, task in enumerate(tasks):
            path, spans = (task, []) if isinstance(task, str) else (task[0], task[1])
            audio = transcribe.keep_only(media.read_audio(path, sr=transcribe.SAMPLE_RATE), spans)
            dev = rec.device
            words = transcribe.recognize(
                audio, rec, allowed, progress=lambda f, i=i: q.put(("progress", i, "asr", f)))
            if rec.device != dev:
                q.put(("device", rec.device, rec.reason))
            segs: list = []
            if diar_ok:
                try:
                    segs = speakers.diarize(
                        audio, progress=lambda f, i=i: q.put(("progress", i, "diar", f)))
                except Exception as exc:  # noqa: BLE001 - the note works without speakers
                    q.put(("warn", f"화자 구분을 건너뜁니다: {exc}"))
                    diar_ok = False
            q.put(("result", i,
                   [[lw.word.start, lw.word.end, lw.word.text, lw.lang] for lw in words],
                   [list(s) for s in segs]))
        q.put(("done",))
    except ImportError:
        q.put(("error", "음성 인식 구성요소(faster-whisper)가 설치되어 있지 않습니다"))
    except Exception as exc:  # noqa: BLE001
        q.put(("error", str(exc) or type(exc).__name__))


def run_in_child(tasks: list[str], opts: dict,
                 on_event: Callable[[tuple], None] | None = None,
                 target: Callable | None = None, context=None, poll: float = 0.2
                 ) -> Iterator[tuple[int, list, list]]:
    """Yield (task index, words, segments) as each file finishes. Other messages go to
    on_event. Raises AnalysisFailed with a Korean reason."""
    ctx = context or multiprocessing.get_context("spawn")
    q = ctx.Queue()
    proc = ctx.Process(target=target or child_main, args=(list(tasks), dict(opts), q),
                       daemon=True)
    proc.start()
    try:
        dead = 0
        while True:
            try:
                msg = q.get(timeout=poll)
            except queue_mod.Empty:
                if proc.is_alive():
                    continue
                dead += 1
                if dead < 2:
                    continue
                proc.join()
                raise AnalysisFailed(CRASH_REASON.format(proc.exitcode)) from None
            kind = msg[0]
            if kind == "result":
                yield msg[1], msg[2], msg[3]
            elif kind == "error":
                raise AnalysisFailed(msg[1])
            elif kind == "done":
                return
            elif on_event:
                on_event(tuple(msg))
    finally:
        proc.join(timeout=5)
        if proc.is_alive():
            proc.terminate()
            proc.join()
