"""Data kept beside the note (프리뷰노트.data.json): files, paragraphs, word timings."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field

DATA_VERSION = 1
MAIN_LANG = "ko"
# Languages the user can choose (Whisper codes, Korean names), main ones first.
LANGUAGES = [
    ("ko", "한국어"), ("en", "영어"), ("zh", "중국어"), ("ja", "일본어"), ("yue", "광둥어"),
    ("vi", "베트남어"), ("th", "태국어"), ("id", "인도네시아어"), ("ms", "말레이어"),
    ("tl", "필리핀어(타갈로그)"), ("mn", "몽골어"), ("ru", "러시아어"), ("es", "스페인어"),
    ("fr", "프랑스어"), ("de", "독일어"), ("pt", "포르투갈어"), ("it", "이탈리아어"),
    ("ar", "아랍어"), ("hi", "힌디어"), ("tr", "튀르키예어"),
]
LANG_NAMES = dict(LANGUAGES)


@dataclass
class Word:
    start: float  # seconds in its file
    end: float
    text: str


@dataclass
class SourceFile:
    path: str
    duration: float
    fps: float
    width: int = 0
    height: int = 0
    channels: int = 2
    tc_start: int = 0      # frame count of the file's first frame (source timecode)
    tc_drop: bool = False
    ranges: list[list[float]] = field(default_factory=list)  # [[start, end], ...] s; [] = whole file


@dataclass
class Paragraph:
    id: int
    file: int                 # index into NoteData.files
    start: float              # file seconds
    end: float
    speaker: str | None       # key such as "1:2" (file 1, speaker 2); None = unknown
    lang: str | None          # ISO 639-1 ("ko", "en", "zh", "ja"); None for silence
    words: list[Word] = field(default_factory=list)
    silence: bool = False
    pron: str = ""            # Hangul pronunciation (foreign languages only)
    trans: str = ""           # Korean translation (foreign languages only)

    @property
    def text(self) -> str:
        return join_words(self.words, self.lang)


@dataclass
class NoteData:
    files: list[SourceFile]
    paragraphs: list[Paragraph]
    created: str = ""
    version: int = DATA_VERSION

    def paragraph(self, pid: int) -> Paragraph | None:
        return self._index().get(pid)

    def _index(self) -> dict[int, Paragraph]:
        return {p.id: p for p in self.paragraphs}


def join_words(words: list[Word], lang: str | None) -> str:
    """Whisper word texts carry their own leading spaces (also for zh/ja, where they don't)."""
    text = "".join(w.text for w in words)
    return " ".join(text.split())


def speaker_label(key: str | None) -> str:
    if not key:
        return "화자?"
    return f"화자{key.split(':')[-1]}"


def data_path(note_path: str) -> str:
    base, _ = os.path.splitext(note_path)
    return base + ".data.json"


def save(data: NoteData, path: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(asdict(data), f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load(path: str) -> NoteData:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    files = [SourceFile(**x) for x in raw["files"]]
    paras = []
    for p in raw["paragraphs"]:
        words = [Word(**w) for w in p.pop("words", [])]
        paras.append(Paragraph(words=words, **p))
    return NoteData(files=files, paragraphs=paras, created=raw.get("created", ""),
                    version=raw.get("version", DATA_VERSION))
