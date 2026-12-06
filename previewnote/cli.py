"""Command line: python -m previewnote note <files...> | cut <note.txt>"""
from __future__ import annotations

import argparse
import sys

from . import pipeline, settings as settings_mod


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="previewnote")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("note", help="원본 영상에서 프리뷰 노트 만들기")
    a.add_argument("files", nargs="+")
    a.add_argument("-o", "--out", help="노트 파일 경로 (.txt)")
    a.add_argument("--no-speakers", action="store_true")
    a.add_argument("--no-translate", action="store_true")
    a.add_argument("--languages", default=None, help="예: ko,en,zh,ja")
    a.add_argument("--range", action="append", default=[], metavar="N=시작-끝",
                   help="N번째 파일의 이 구간만 (여러 번 가능). 예: 1=01:00:10:00-01:05:00:00, 2=10:00-15:30")
    b = sub.add_parser("cut", help="고친 노트로 가편집 만들기")
    b.add_argument("note")
    b.add_argument("-o", "--out-dir")
    args = ap.parse_args(argv)

    def prog(label: str, f: float) -> None:
        print(f"\r{label} {f * 100:5.1f}%", end="", file=sys.stderr, flush=True)

    try:
        if args.cmd == "note":
            cfg = settings_mod.load()
            cfg.speakers = not args.no_speakers
            cfg.translate = not args.no_translate
            if args.languages:
                cfg.languages = [x.strip() for x in args.languages.split(",") if x.strip()]
            spans: dict[int, str] = {}
            for r in args.range:
                n, _, text = r.partition("=")
                if not n.strip().isdigit() or not text.strip():
                    raise pipeline.UserError(f"--range '{r}': '파일번호=시작-끝' 형태로 적으세요")
                k = int(n) - 1
                spans[k] = spans.get(k, "") + text + "\n"
            out = args.out or pipeline.default_note_path(args.files)
            res = pipeline.make_note(args.files, out, cfg, prog, ranges=spans)
            print(f"\n노트: {res.note_path}")
        else:
            res = pipeline.make_roughcut(args.note, args.out_dir, prog)
            print(f"\n{res.summary}\n가편집: {res.xml_path}")
            for s in res.srt_paths:
                print(f"자막: {s}")
        for w in res.warnings:
            print(f"주의: {w}")
        return 0
    except pipeline.UserError as exc:
        print(f"\n오류: {exc}", file=sys.stderr)
        return 1
