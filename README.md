# previewnote — 프리뷰 노트 가편집기

원본 영상 → 프리뷰 노트(메모장 .txt, 타임코드·화자·다국어 발음/번역) → 편집자가 노트 수정 → Premiere Pro 가편집 XML + SRT 자막.

- 음성 인식: faster-whisper large-v3 (한국어·영어·중국어·일본어 등 20개 언어 중 선택, 말 덩어리 단위 언어 감지)
- 화자 구분: sherpa-onnx (pyannote segmentation 3.0 + 3D-Speaker), 계정 불필요
- 외국어 한글 발음·한국어 번역: Claude API (`claude-opus-5-5`, 구조화 출력, 서버 측 대체 모델 사용), 글자만 전송
- 출력: FCP7 XML(Premiere 파일 > 가져오기), SRT(원문/발음/번역), 보고서

설치와 사용법: [docs/사용설명서.md](docs/사용설명서.md)

개발:

```
pip install -r requirements.txt pytest
python -m pytest -q
```

Windows 실행 파일: `build_windows.bat`
