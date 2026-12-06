import os
import subprocess

import pytest

from previewnote import media


def test_parse_probe_timecode_and_rotation():
    data = {"format": {"duration": "12.5", "tags": {}},
            "streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                         "avg_frame_rate": "30000/1001", "tags": {"timecode": "01:00:00;00", "rotate": "90"}},
                        {"codec_type": "audio", "channels": 2}]}
    info = media.parse_probe(data)
    assert info.timecode == "01:00:00;00"
    assert (info.width, info.height) == (1080, 1920)
    assert media.is_ntsc(info.fps)
    assert info.audio_channels == 2


@pytest.mark.skipif(not os.path.exists(media.FFMPEG) and media.FFMPEG == "ffmpeg", reason="ffmpeg")
def test_probe_real_file(tmp_path):
    p = tmp_path / "a.mov"
    subprocess.run([media.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=25:d=2",
                    "-f", "lavfi", "-i", "sine=f=440:d=2", "-shortest", "-timecode", "10:00:00:00",
                    "-c:v", "mpeg4", "-c:a", "aac", str(p)], check=True)
    info = media.probe(str(p))
    assert info.timecode == "10:00:00:00"
    assert abs(info.duration - 2) < 0.2
    audio = media.read_audio(str(p))
    assert 30000 < len(audio) < 34000
