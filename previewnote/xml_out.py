"""FCP7 XML (xmeml v4) of the rough cut, for Premiere's File > Import.

One video track (V1) and one audio track per source channel. Every clip points at its whole
source file, so dragging a cut point in Premiere brings removed material back.
"""
from __future__ import annotations

import os
import urllib.parse
import xml.etree.ElementTree as ET

from .cuts import Plan
from .media import is_ntsc
from .model import NoteData, SourceFile

SAMPLE_RATE = 48000
MAX_AUDIO_TRACKS = 8


def _sub(parent: ET.Element, tag: str, text: object | None = None, **attrs: str) -> ET.Element:
    el = ET.SubElement(parent, tag, attrs)
    if text is not None:
        el.text = str(text)
    return el


def _bool(v: bool) -> str:
    return "TRUE" if v else "FALSE"


def _rate(parent: ET.Element, fps: float, ntsc: bool) -> None:
    r = _sub(parent, "rate")
    _sub(r, "timebase", round(fps))
    _sub(r, "ntsc", _bool(ntsc))


def pathurl(path: str) -> str:
    """file:// URL; a UNC path (\\\\host\\share\\...) keeps its host."""
    p = path.replace("\\", "/")
    if p.startswith("//") and not p.startswith("///"):
        host, _, rest = p[2:].partition("/")
        return f"file://{urllib.parse.quote(host)}/" + urllib.parse.quote(rest, safe="/:")
    return "file://localhost/" + urllib.parse.quote(p.lstrip("/"), safe="/:")


def _name(path: str) -> str:
    return os.path.basename(path.replace("\\", "/"))


class _Files:
    def __init__(self, plan: Plan):
        self.plan = plan
        self.ids: dict[str, str] = {}

    def element(self, parent: ET.Element, f: SourceFile) -> None:
        if f.path in self.ids:
            _sub(parent, "file", id=self.ids[f.path])
            return
        fid = self.ids[f.path] = f"file-{len(self.ids) + 1}"
        el = _sub(parent, "file", id=fid)
        _sub(el, "name", _name(f.path))
        _sub(el, "pathurl", pathurl(f.path))
        if f.fps > 0:
            base = round(f.fps)
            _rate(el, base * 1000 / 1001 if is_ntsc(f.fps) else base, is_ntsc(f.fps))
            _sub(el, "duration", round(f.duration * f.fps))
        else:
            _rate(el, self.plan.fps, self.plan.ntsc)
            _sub(el, "duration", round(f.duration * self.plan.fps))
        media = _sub(el, "media")
        if f.fps > 0:
            sc = _sub(_sub(media, "video"), "samplecharacteristics")
            _sub(sc, "width", f.width or self.plan.width)
            _sub(sc, "height", f.height or self.plan.height)
        if f.channels > 0:
            au = _sub(media, "audio")
            sc = _sub(au, "samplecharacteristics")
            _sub(sc, "depth", 16)
            _sub(sc, "samplerate", SAMPLE_RATE)
            _sub(au, "channelcount", f.channels)


def write(path: str, seq_name: str, data: NoteData, plan: Plan) -> None:
    fps, ntsc = plan.fps, plan.ntsc
    files = _Files(plan)
    root = ET.Element("xmeml", version="4")
    seq = _sub(root, "sequence", id="sequence-1")
    _sub(seq, "name", seq_name)
    _sub(seq, "duration", plan.length_f)
    _rate(seq, fps, ntsc)
    tc = _sub(seq, "timecode")
    _rate(tc, fps, ntsc)
    _sub(tc, "string", "00:00:00:00")
    _sub(tc, "frame", 0)
    _sub(tc, "displayformat", "NDF")
    media = _sub(seq, "media")

    n_audio = min(MAX_AUDIO_TRACKS, max([data.files[p.file].channels for p in plan.pieces] or [0]))
    video = _sub(media, "video")
    vsc = _sub(_sub(video, "format"), "samplecharacteristics")
    _rate(vsc, fps, ntsc)
    _sub(vsc, "width", plan.width)
    _sub(vsc, "height", plan.height)
    _sub(vsc, "pixelaspectratio", "square")
    _sub(vsc, "fielddominance", "none")
    vtrack = _sub(video, "track")
    aud = _sub(media, "audio")
    asc = _sub(_sub(aud, "format"), "samplecharacteristics")
    _sub(asc, "depth", 16)
    _sub(asc, "samplerate", SAMPLE_RATE)
    atracks = [_sub(aud, "track") for _ in range(n_audio)]

    counter = 0
    clip_index = [0] * (n_audio + 1)

    def clipitem(track: ET.Element, f: SourceFile, piece, cid: str) -> ET.Element:
        ci = _sub(track, "clipitem", id=cid)
        _sub(ci, "name", _name(f.path))
        _sub(ci, "enabled", "TRUE")
        _sub(ci, "duration", round(f.duration * fps))
        _rate(ci, fps, ntsc)
        _sub(ci, "start", piece.start_f)
        _sub(ci, "end", piece.start_f + piece.length)
        _sub(ci, "in", piece.in_f)
        _sub(ci, "out", piece.out_f)
        files.element(ci, f)
        return ci

    for piece in plan.pieces:
        f = data.files[piece.file]
        group: list[tuple[ET.Element, str, int, str]] = []  # (clip, id, track index, mediatype)
        if f.fps > 0:
            counter += 1
            cid = f"clipitem-{counter}"
            clip_index[0] += 1
            group.append((clipitem(vtrack, f, piece, cid), cid, 1, "video"))
        for ch in range(min(f.channels, n_audio)):
            counter += 1
            cid = f"clipitem-{counter}"
            clip_index[ch + 1] += 1
            ci = clipitem(atracks[ch], f, piece, cid)
            st = _sub(ci, "sourcetrack")
            _sub(st, "mediatype", "audio")
            _sub(st, "trackindex", ch + 1)
            group.append((ci, cid, ch + 1, "audio"))
        for ci, _cid, _ti, _mt in group:
            for _ci2, cid2, ti2, mt2 in group:
                ln = _sub(ci, "link")
                _sub(ln, "linkclipref", cid2)
                _sub(ln, "mediatype", mt2)
                _sub(ln, "trackindex", ti2)
                idx = clip_index[0] if mt2 == "video" else clip_index[ti2]
                _sub(ln, "clipindex", idx)
    for t in [vtrack] + atracks:
        _sub(t, "enabled", "TRUE")
        _sub(t, "locked", "FALSE")

    for m in plan.markers:
        mk = _sub(seq, "marker")
        _sub(mk, "name", m.name)
        _sub(mk, "comment", m.comment)
        _sub(mk, "in", round(m.time * fps))
        _sub(mk, "out", -1)

    ET.indent(root)
    body = ET.tostring(root, encoding="unicode")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n')
        fh.write(body + "\n")
