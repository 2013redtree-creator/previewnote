"""The two jobs: source videos -> preview note, and edited note -> rough cut."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Iterator

from . import cuts, korean, media, note, paragraphs, settings as settings_mod, srt_out
from . import ranges as ranges_mod, timecode, xml_out
from .model import NoteData, SourceFile, Word, data_path, load, save, speaker_label
from .speakers import assign

Progress = Callable[[str, float], None]  # (Korean stage label, 0..1 of the whole job)
Runner = Callable[..., Iterator[tuple[int, list, list]]]
CACHE_DIR = ".previewnote_cache"


class UserError(RuntimeError):
    """A problem the user can fix; the message is shown as is."""


@dataclass
class NoteResult:
    note_path: str
    data_path: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class CutResult:
    xml_path: str
    srt_paths: list[str]
    report_path: str
    warnings: list[str]
    summary: str


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path.replace("\\", "/")))[0]


def source_file(path: str, info: media.MediaInfo) -> SourceFile:
    tc_start, drop = 0, False
    if info.timecode:
        try:
            tc_start, drop = timecode.parse(info.timecode, timecode.timebase(info.fps or 30))
        except ValueError:
            pass
    return SourceFile(path=os.path.abspath(path), duration=info.duration, fps=info.fps,
                      width=info.width, height=info.height, channels=info.audio_channels,
                      tc_start=tc_start, tc_drop=drop)


def _cache_key(path: str, opts: dict, spans: list | None = None) -> str:
    st = os.stat(path)
    raw = json.dumps([os.path.abspath(path), st.st_size, int(st.st_mtime),
                      sorted(opts.get("languages") or []), bool(opts.get("speakers"))]
                     + ([[list(r) for r in spans]] if spans else []))
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def default_note_path(paths: list[str], out_dir: str | None = None) -> str:
    folder = out_dir or os.path.dirname(os.path.abspath(paths[0]))
    stem = _stem(paths[0]) + (f"_외{len(paths) - 1}" if len(paths) > 1 else "")
    return os.path.join(folder, f"프리뷰노트_{stem}.txt")


def make_note(paths: list[str], note_path: str, cfg: settings_mod.Settings,
              progress: Progress | None = None, runner: Runner | None = None,
              client=None, ranges: dict[int, str] | None = None) -> NoteResult:
    """Recognise every file and write the note + its data file. `ranges` maps a file's index
    to the parts of it to use (see ranges.py); files without an entry are used whole."""
    if not paths:
        raise UserError("영상 파일을 하나 이상 넣으세요.")
    prog = progress or (lambda label, f: None)
    warnings: list[str] = []
    files: list[SourceFile] = []
    for p in paths:
        try:
            info = media.probe(p)
        except Exception as exc:  # noqa: BLE001
            raise UserError(f"파일을 읽을 수 없습니다: {p} ({exc})") from exc
        if info.audio_channels == 0:
            raise UserError(f"소리가 없는 파일입니다: {os.path.basename(p)}")
        f = source_file(p, info)
        text = (ranges or {}).get(len(files), "")
        if text.strip():
            try:
                f.ranges = [list(r) for r in ranges_mod.parse(text, f.fps, f.tc_start, f.duration)]
            except ranges_mod.RangeError as exc:
                raise UserError(f"{os.path.basename(p)} 구간: {exc}") from exc
        files.append(f)
    prog("파일 확인", 0.02)

    opts = {"languages": list(cfg.languages), "speakers": cfg.speakers}
    out_dir = os.path.dirname(os.path.abspath(note_path))
    cache_dir = os.path.join(out_dir, CACHE_DIR)
    results: dict[int, tuple[list, list]] = {}
    todo: list[int] = []
    for i, f in enumerate(files):
        cp = os.path.join(cache_dir, _cache_key(f.path, opts, f.ranges) + ".json")
        try:
            with open(cp, encoding="utf-8") as fh:
                c = json.load(fh)
            results[i] = (c["words"], c["segments"])
        except (OSError, ValueError, KeyError):
            todo.append(i)

    total = sum(files[i].duration for i in todo) or 1.0  # masked parts still take a little time
    done_before = {i: sum(files[j].duration for j in todo[:k]) for k, i in enumerate(todo)}

    def on_event(msg: tuple) -> None:
        kind = msg[0]
        if kind == "progress":
            ti, stage, frac = todo[msg[1]], msg[2], msg[3]
            share = 0.75 if stage == "asr" else 0.25
            base = 0.0 if stage == "asr" else 0.75
            f = (done_before[ti] + files[ti].duration * (base + share * frac)) / total
            label = "음성 인식" if stage == "asr" else "화자 구분"
            prog(f"{label} ({todo.index(ti) + 1}/{len(todo)})", 0.03 + 0.8 * f)
        elif kind == "device" and msg[1] == "cpu":
            warnings.append("그래픽카드를 쓸 수 없어 CPU로 음성 인식을 했습니다 (느릴 수 있음): "
                            + (msg[2] or "알 수 없는 이유"))
        elif kind == "warn":
            warnings.append(msg[1])

    if todo:
        run = runner or _default_runner()
        try:
            tasks = [[files[i].path, files[i].ranges] for i in todo]
            for k, words, segs in run(tasks, opts, on_event=on_event):
                i = todo[k]
                results[i] = (words, segs)
                os.makedirs(cache_dir, exist_ok=True)
                with open(os.path.join(cache_dir, _cache_key(files[i].path, opts, files[i].ranges)
                                       + ".json"),
                          "w", encoding="utf-8") as fh:
                    json.dump({"words": words, "segments": segs}, fh, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            raise UserError(f"음성 인식에 실패했습니다: {exc}") from exc

    paras = []
    next_id = 1
    for i, f in enumerate(files):
        raw_words, segs = results[i]
        ws = [Word(float(a), float(b), str(t)) for a, b, t, _ in raw_words]
        langs = [str(l) for _, _, _, l in raw_words]
        spk = assign(ws, [(float(a), float(b), int(c)) for a, b, c in segs]) if segs else [None] * len(ws)
        keys = [f"{i + 1}:{n}" if n is not None else None for n in spk]
        if segs:  # fill words no segment covers with the speaker before them
            last = None
            for j, k in enumerate(keys):
                keys[j] = k or last
                last = keys[j]
        for a, b in (f.ranges or [[0.0, f.duration]]):
            sel = [j for j, w in enumerate(ws) if a <= (w.start + w.end) / 2 <= b]
            ps = paragraphs.build([ws[j] for j in sel], [langs[j] for j in sel],
                                  [keys[j] for j in sel], i, b, next_id, start=a)
            next_id += len(ps)
            paras += ps
        if not ws:
            warnings.append(f"{os.path.basename(f.path)}: 알아들은 말이 없습니다")
    data = NoteData(files=files, paragraphs=paras,
                    created=datetime.now().isoformat(timespec="seconds"))
    dpath = data_path(note_path)
    save(data, dpath)
    prog("발음·번역", 0.85)

    if cfg.translate and any(korean.needs_work(p) for p in paras):
        key = settings_mod.api_key(cfg)
        if client is None and not key:
            warnings.append("Claude API 키가 없어 발음·번역을 건너뜁니다 (설정에서 입력하세요)")
        else:
            try:
                cl = client or korean.make_client(key)
            except ImportError:
                cl = None
                warnings.append("Claude API 구성요소(anthropic)가 설치되어 있지 않아 발음·번역을 건너뜁니다")
            if cl is not None:
                warnings += korean.annotate(
                    paras, cl, cfg.model,
                    progress=lambda f: prog("발음·번역", 0.85 + 0.13 * f),
                    saved=lambda: save(data, dpath))
                save(data, dpath)

    text = note.render(data, os.path.basename(dpath))
    with open(note_path, "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(text)
    prog("완료", 1.0)
    return NoteResult(note_path, dpath, warnings)


def _default_runner() -> Runner:
    from .worker import run_in_child
    return run_in_child


# ------------------------------------------------------------------ rough cut

def make_roughcut(note_path: str, out_dir: str | None = None,
                  progress: Progress | None = None) -> CutResult:
    prog = progress or (lambda label, f: None)
    dpath = data_path(note_path)
    alt = os.path.splitext(note_path)[0] + ".json"  # renamed by hand without ".data"
    if not os.path.isfile(dpath) and os.path.isfile(alt):
        dpath = alt
    if not os.path.isfile(dpath):
        raise UserError(f"'{os.path.basename(dpath)}' 파일이 노트와 같은 폴더에 없습니다.\n"
                        "가편집은 '1. 노트 만들기' 탭에서 영상으로 만든 노트만 쓸 수 있습니다. "
                        "먼저 1번 탭에서 영상을 넣고 노트를 만든 뒤, 그 노트를 고쳐서 넣으세요.")
    try:
        data = load(dpath)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UserError(f"'{os.path.basename(dpath)}' 파일을 읽을 수 없습니다: {exc}") from exc
    with open(note_path, "rb") as fh:
        text = note.decode(fh.read())
    prog("노트 읽기", 0.2)
    edit = note.read(text, data)
    if not edit.blocks:
        raise UserError("노트에 남은 말이 없습니다. 지우지 않은 단락이 하나 이상 있어야 합니다.")
    plan = cuts.plan(data, edit)
    prog("가편집 만들기", 0.5)

    out_dir = out_dir or os.path.dirname(os.path.abspath(note_path))
    stem = _stem(note_path).replace("프리뷰노트_", "")
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    base = os.path.join(out_dir, f"가편집_{stem}_{stamp}")
    seq_name = f"노트가편집_{stem}_{stamp}"
    xml_out.write(base + ".xml", seq_name, data, plan)

    warnings = list(edit.warnings)
    srts: list[str] = []
    orig = srt_out.original_cues(plan)
    if orig:
        srt_out.write(base + "_자막_원문.srt", orig)
        srts.append(base + "_자막_원문.srt")
    for field_name, label, limit in (("pron", "발음", 24), ("trans", "번역", 20)):
        cues = srt_out.spread_cues(plan.spans, field_name, limit)
        if cues:
            p = f"{base}_자막_{label}.srt"
            srt_out.write(p, cues)
            srts.append(p)
    partial = [s.pid for s in plan.spans if s.partial and (s.pron or s.trans)]
    if partial:
        warnings.append(f"일부만 남긴 외국어 단락 {len(partial)}개(#"
                        + ", #".join(str(x) for x in partial[:10])
                        + "): 발음·번역 자막은 단락 전체 문장이라 직접 다듬어야 합니다")
    missing = [f.path for f in data.files if not os.path.exists(f.path)]
    for m in missing:
        warnings.append(f"원본 파일을 찾을 수 없습니다 (Premiere에서 미디어 연결 필요): {m}")
    prog("보고서", 0.9)

    length = plan.length_f / plan.fps
    summary = (f"남긴 단락 {edit.stats['paragraphs']}개, 조각 {len(plan.pieces)}개, "
               f"총 길이 {int(length // 60)}분 {int(length % 60)}초")
    report = _report(data, edit, plan, summary, warnings)
    with open(base + "_보고서.txt", "w", encoding="utf-8-sig", newline="") as fh:
        fh.write(report)
    prog("완료", 1.0)
    return CutResult(base + ".xml", srts, base + "_보고서.txt", warnings, summary)


def _report(data: NoteData, edit: note.Edit, plan: cuts.Plan, summary: str,
            warnings: list[str]) -> str:
    fps = plan.fps
    base = timecode.timebase(fps)
    lines = ["가편집 보고서", summary,
             f"새로 쓴 글(컷에 미반영) {edit.stats['new_text']}곳, 고친 단어 {edit.stats['corrected']}개, "
             f"뺀 단락 {edit.stats['removed']}개", ""]
    if warnings:
        lines.append("[확인할 것]")
        lines += [f"- {w}" for w in warnings]
        lines.append("")
    if edit.names:
        lines.append("[화자 이름]")
        lines += [f"- {speaker_label(k)} (파일{k.split(':')[0]}) = {v}" for k, v in sorted(edit.names.items())]
        lines.append("")
    lines.append("[조각 목록] 순번 | 가편집 위치 | 원본 파일 | 원본 TC 시작 - 끝")
    for n, pc in enumerate(plan.pieces, 1):
        f = data.files[pc.file]
        a = timecode.at(pc.in_f / fps, f.fps or fps, f.tc_start, f.tc_drop)
        b = timecode.at(pc.out_f / fps, f.fps or fps, f.tc_start, f.tc_drop)
        pos = timecode.format(pc.start_f, base)
        lines.append(f"{n:4d} | {pos} | {os.path.basename(f.path)} | {a} - {b}")
    return "\r\n".join(lines) + "\r\n"
