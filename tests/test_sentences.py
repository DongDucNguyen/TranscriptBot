import pytest

import main
from services.errors import ErrorCode, TranscriptError
from services.output import to_txt
from services.sentences import split_sentences
from services.transcript_service import TranscriptService
from tests.conftest import make_raw

VID = "dQw4w9WgXcQ"


def segs(*texts):
    return [{"text": t, "start": i * 2.0, "duration": 2.0} for i, t in enumerate(texts)]


def test_rejoins_sentences_split_across_segments():
    out = split_sentences(segs(
        "Xin chào, ở đây có mây và bộ này mình",
        "làm lại theo yêu cầu của Min nha. Năm",
        "tôi 10 tuổi, kẻ buôn người giam giữ tôi",
        "bị cảnh sát triệt phá. Tôi được giải",
        "cứu.",
    ))
    assert out == [
        "Xin chào, ở đây có mây và bộ này mình làm lại theo yêu cầu của Min nha.",
        "Năm tôi 10 tuổi, kẻ buôn người giam giữ tôi bị cảnh sát triệt phá.",
        "Tôi được giải cứu.",
    ]


def test_quotes_question_and_exclamation():
    out = split_sentences(segs('hỏi, "Con còn nhớ bố', 'mẹ không?" Họ muốn đi! Thật', "sao?"))
    assert out == ['hỏi, "Con còn nhớ bố mẹ không?"', "Họ muốn đi!", "Thật sao?"]


@pytest.mark.parametrize("text, expected", [
    ("Mr. Smith went home. Then he slept.", ["Mr. Smith went home.", "Then he slept."]),
    ("I met J. K. Rowling. Nice.", ["I met J. K. Rowling.", "Nice."]),
    ("Use e.g. apples. Or pears.", ["Use e.g. apples.", "Or pears."]),
    ("It costs 3.5 dollars. Cheap.", ["It costs 3.5 dollars.", "Cheap."]),
    ("really... really long trunks.", ["really... really long trunks."]),
    ("Ở TP. Hồ Chí Minh. Trời mưa.", ["Ở TP. Hồ Chí Minh.", "Trời mưa."]),
    ("你好。我很好！", ["你好。", "我很好！"]),
])
def test_split_rules(text, expected):
    assert split_sentences(segs(text)) == expected


def test_decision_at_segment_end_waits_for_next_segment():
    # "Mr." ở cuối segment: không được tách trước khi thấy "Smith"
    assert split_sentences(segs("Hello Mr.", "Smith. Bye")) == ["Hello Mr. Smith.", "Bye"]
    assert split_sentences(segs("wait...", "it works.")) == ["wait... it works."]


def test_cjk_joined_without_space():
    assert split_sentences(segs("你好", "世界。")) == ["你好世界。"]


def test_unpunctuated_text_breaks_at_segment_boundary():
    out = split_sentences(segs(*["คำ " * 20] * 10), max_chars=100)
    assert len(out) > 1 and all(len(s) < 200 for s in out)
    assert " ".join(out).split() == ("คำ " * 200).split()  # không mất chữ


def test_to_txt_sentence_mode_and_conflict():
    data = {"segments": segs("Một câu. Hai", "câu.")}
    assert to_txt(data, sentences=True) == "Một câu.\nHai câu.\n"
    with pytest.raises(ValueError):
        to_txt(data, timestamps=True, sentences=True)


def _svc(settings, cache, calls):
    def api(video_id, lang, settings, **opts):
        calls.append(video_id)
        return make_raw(segments=None) | {"segments": segs("Một [âm nhạc] câu. Hai", "câu nữa.")}

    def none(*a, **k):
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "none")

    return TranscriptService(settings, cache=cache, extractors={"api": api, "ytdlp": none, "whisper": none})


def test_service_sentences(settings, cache):
    calls = []
    svc = _svc(settings, cache, calls)
    data = svc.get_transcript(VID, "en", sentences=True, clean=True)
    assert data["sentences"] == ["Một câu.", "Hai câu nữa."]
    assert data["segment_count"] == 2  # segment + timestamp giữ nguyên cho JSON/SRT
    assert (settings.output_dir / VID / "en.txt").read_text(encoding="utf-8") == "Một câu.\nHai câu nữa.\n"
    assert "sentences" not in cache.get(VID, "en")
    plain = svc.get_transcript(VID, "en")
    assert "sentences" not in plain and len(calls) == 1
    with pytest.raises(ValueError):
        svc.get_transcript(VID, "en", sentences=True, timestamps=True)


def test_cli_sentences(settings, cache, capsys):
    svc = _svc(settings, cache, [])
    assert main.main([VID, "--lang", "en", "--sentences"], service=svc) == 0
    assert (settings.output_dir / VID / "en.txt").read_text(encoding="utf-8") == \
        "Một [âm nhạc] câu.\nHai câu nữa.\n"
    assert main.main([VID, "--sentences", "--timestamps"], service=svc) == 2
    assert "không dùng chung" in capsys.readouterr().err
