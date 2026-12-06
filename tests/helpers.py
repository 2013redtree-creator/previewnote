from previewnote.model import NoteData, Paragraph, SourceFile, Word


def words(spec, start=0.0, step=0.5, dur=0.4):
    """'안녕하세요 반갑습니다' -> Words with leading spaces, 0.5 s apart."""
    out = []
    t = start
    for tok in spec.split():
        out.append(Word(round(t, 3), round(t + dur, 3), " " + tok))
        t += step
    return out


def sample_data():
    """Two files. File 1: #1 ko (화자1), #2 silence, #3 en (화자2), #4 ko. File 2: #5 ko."""
    f1 = SourceFile("/media/A001.MP4", 60.0, 29.97, 1920, 1080, 2, tc_start=108000)
    f2 = SourceFile("/media/A002.MP4", 30.0, 29.97, 1920, 1080, 2)
    p1 = Paragraph(1, 0, 1.0, 2.9, "1:1", "ko", words("안녕하세요 오늘은 날씨가 좋네요", 1.0))
    p2 = Paragraph(2, 0, 2.9, 6.0, None, None, silence=True)
    p3 = Paragraph(3, 0, 6.0, 7.9, "1:2", "en", words("Hello everyone nice day", 6.0),
                   pron="헬로 에브리원 나이스 데이", trans="여러분 안녕하세요 좋은 날이에요")
    p4 = Paragraph(4, 0, 9.0, 10.4, "1:1", "ko", words("그럼 시작하겠습니다 감사합니다", 9.0))
    p5 = Paragraph(5, 1, 2.0, 3.4, "2:1", "ko", words("두 번째 파일입니다", 2.0))
    return NoteData([f1, f2], [p1, p2, p3, p4, p5], created="2026-12-06T12:00:00")
