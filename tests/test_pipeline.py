import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

from previewnote import note, pipeline
from previewnote.model import load
from previewnote.settings import Settings

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg needed")


def make_video(path, seconds=12):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=size=320x240:rate=30000/1001:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
                    "-ac", "2", "-shortest", "-timecode", "01:00:00:00", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


WORDS = [[0.5, 0.9, " 안녕하세요", "ko"], [1.0, 1.4, " 반갑습니다", "ko"],
         [4.0, 4.3, " Hello", "en"], [4.4, 4.8, " everyone", "en"],
         [8.0, 8.4, " 다음", "ko"], [8.5, 8.9, " 질문입니다", "ko"]]
SEGS = [[0.4, 1.5, 0], [3.9, 4.9, 1], [7.9, 9.0, 0]]


def fake_runner(calls):
    def run(paths, opts, on_event):
        calls.append(paths)
        on_event(("device", "cuda", ""))
        for k, _ in enumerate(paths):
            on_event(("progress", k, "asr", 0.5))
            yield k, WORDS, SEGS
    return run


def fake_call(client, model, user):
    ids = [json.loads(l)["id"] for l in user.splitlines()[2:]]
    return json.dumps({"items": [{"id": i, "pronunciation": "헬로 에브리원",
                                  "translation": "여러분 안녕하세요"} for i in ids]})


class FakeClient:
    pass


def test_note_then_roughcut(tmp_path, monkeypatch):
    video = tmp_path / "A001.mp4"
    make_video(video)
    monkeypatch.setattr(pipeline.korean, "call_claude", fake_call)
    monkeypatch.setattr(pipeline.korean.annotate, "__defaults__",
                        (None, None, fake_call))
    calls = []
    note_path = pipeline.default_note_path([str(video)])
    assert note_path.endswith("프리뷰노트_A001.txt")
    progress = []
    res = pipeline.make_note([str(video)], note_path, Settings(), progress=lambda l, f: progress.append(f),
                             runner=fake_runner(calls), client=FakeClient())
    assert progress[-1] == 1.0 and res.warnings == []
    raw = open(note_path, "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf")
    text = note.decode(raw)
    assert "[#1 01:00:00:" in text and "안녕하세요 반갑습니다" in text
    assert "Hello everyone" in text and "발음: 헬로 에브리원" in text and "번역: 여러분 안녕하세요" in text
    assert "화자2" in text and "(말 없음" in text
    data = load(res.data_path)
    assert data.files[0].tc_start == 108000 and data.files[0].channels == 2

    # second run uses the cache
    pipeline.make_note([str(video)], note_path, Settings(), runner=fake_runner(calls), client=FakeClient())
    assert len(calls) == 1

    # editor removes a word, names a speaker, moves the English paragraph to the top
    text = text.replace("안녕하세요 반갑습니다", "반갑습니다").replace("파일1 화자1 =", "파일1 화자1 = 진행자")
    lines = text.split("\r\n")
    i = next(k for k, l in enumerate(lines) if " EN] " in l)
    blk = lines[i:i + 4]
    del lines[i:i + 4]
    j = next(k for k, l in enumerate(lines) if l.startswith("[#1 "))
    lines[j:j] = blk
    open(note_path, "w", encoding="cp949", newline="").write("\r\n".join(lines))  # ANSI save

    out = tmp_path / "out"
    out.mkdir()
    cut = pipeline.make_roughcut(note_path, str(out))
    assert "남긴 단락" in cut.summary
    root = ET.parse(cut.xml_path).getroot()
    clips = root.findall("sequence/media/video/track/clipitem")
    assert len(clips) >= 3
    names = [m.findtext("name") for m in root.iter("marker")]
    assert "[순서 변경]" in names and any("진행자" in n for n in names)
    assert len(cut.srt_paths) == 3
    srt = open(cut.srt_paths[0], encoding="utf-8-sig").read()
    assert srt.startswith("1\n") or srt.startswith("1\r\n") or srt.startswith("1")
    assert "Hello everyone" in srt and "반갑습니다" in srt and "안녕하세요" not in srt
    report = open(cut.report_path, encoding="utf-8-sig").read()
    assert "진행자" in report and "A001.mp4" in report


def test_missing_data_file(tmp_path):
    p = tmp_path / "프리뷰노트_x.txt"
    p.write_text("x", encoding="utf-8")
    with pytest.raises(pipeline.UserError, match="data.json"):
        pipeline.make_roughcut(str(p))


def test_no_audio_rejected(tmp_path):
    v = tmp_path / "mute.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v)], check=True)
    with pytest.raises(pipeline.UserError, match="소리가 없는"):
        pipeline.make_note([str(v)], str(tmp_path / "n.txt"), Settings(), runner=fake_runner([]))


def test_no_api_key_warns(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    video = tmp_path / "B.mp4"
    make_video(video, 10)
    res = pipeline.make_note([str(video)], str(tmp_path / "n.txt"), Settings(api_key=""),
                             runner=fake_runner([]))
    assert any("API 키가 없어" in w for w in res.warnings)
