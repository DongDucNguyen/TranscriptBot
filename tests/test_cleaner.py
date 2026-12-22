import pytest

import main
from services.cleaner import clean_segments, clean_text, clean_transcript
from services.errors import ErrorCode, TranscriptError
from services.transcript_service import TranscriptService
from tests.conftest import make_raw

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize("raw, expected", [
    ("còn tôi [âm nhạc] là bị", "còn tôi là bị"),
    ("[âm nhạc] nhằn, tranh cãi với mẹ.", "nhằn, tranh cãi với mẹ."),
    ("mẹ gả [âm nhạc] cho bố chỉ", "mẹ gả cho bố chỉ"),
    ("tôi [âm nhạc].", "tôi."),
    ("[Music]", ""),
    ("[âm nhạc]", ""),
    ("[âm nhạc],", ""),
    ("[Applause] Thank you [Laughter]", "Thank you"),
    ("[hắng giọng] Xin chào", "Xin chào"),
    ("♪ la la la ♪", "la la la"),
    ("♪♫", ""),
    (">> Mẹ tôi mắt đỏ hoe nhìn cậu.", "Mẹ tôi mắt đỏ hoe nhìn cậu."),
    (">> [âm nhạc]", ""),
    ("&gt;&gt; hello", "hello"),
    ("(baaaaaaaaaaahhh!!)", ""),
    ("ภาษาไทย [เพลง] ครับ", "ภาษาไทย ครับ"),
    ("line one\n[Music]\nline two", "line one\nline two"),
])
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


@pytest.mark.parametrize("text", [
    "Giá là 5 (năm) đồng",          # ngoặc tròn trong câu: giữ
    "a > b and c < d",               # một dấu > không phải đổi người nói
    "Không có gì để lọc.",
    "x[" + "a" * 80 + "]",           # ngoặc vuông dài bất thường: không đoán là thẻ
])
def test_clean_text_keeps_speech(text):
    assert clean_text(text) == text


def test_clean_segments_keeps_timing_and_reports():
    segs = [
        {"text": "còn tôi [âm nhạc] là bị", "start": 1.0, "duration": 2.0},
        {"text": "[âm nhạc]", "start": 3.0, "duration": 2.0},
        {"text": "bán đi.", "start": 5.0, "duration": 1.0},
    ]
    out, report = clean_segments(segs)
    assert out == [
        {"text": "còn tôi là bị", "start": 1.0, "duration": 2.0},
        {"text": "bán đi.", "start": 5.0, "duration": 1.0},
    ]
    assert report["segments_dropped"] == 1 and report["segments_modified"] == 1
    assert report["removed"] == {"[âm nhạc]": 2} and report["removed_total"] == 2
    assert segs[0]["text"] == "còn tôi [âm nhạc] là bị"  # không sửa dữ liệu gốc


def test_clean_transcript_is_idempotent():
    data = {"segments": [{"text": "[Music] hi", "start": 0, "duration": 1}], "text": "[Music] hi",
            "segment_count": 1}
    once = clean_transcript(data)
    assert once["text"] == "hi" and once["cleaning"]["removed_total"] == 1
    assert clean_transcript(once) == once
    assert data["text"] == "[Music] hi"


def _svc(settings, cache, calls):
    def api(video_id, lang, settings, **opts):
        calls.append(video_id)
        return make_raw(segments=None) | {"segments": [
            {"text": "[âm nhạc]", "start": 0, "duration": 1},
            {"text": ">> xin [âm nhạc] chào", "start": 1, "duration": 1},
        ]}

    def none(*a, **k):
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "none")

    return TranscriptService(settings, cache=cache, extractors={"api": api, "ytdlp": none, "whisper": none})


def test_service_clean_option_and_raw_cache(settings, cache):
    calls = []
    svc = _svc(settings, cache, calls)
    raw = svc.get_transcript(VID, "en")
    assert raw["segment_count"] == 2 and "cleaning" not in raw
    txt = settings.output_dir / VID / "en.txt"
    assert "[âm nhạc]" in txt.read_text(encoding="utf-8")

    cleaned = svc.get_transcript(VID, "en", clean=True)
    assert cleaned["from_cache"] is True and len(calls) == 1  # lọc trên cache, không tải lại
    assert cleaned["text"] == "xin chào" and cleaned["segment_count"] == 1
    assert txt.read_text(encoding="utf-8") == "xin chào\n"
    assert cache.get(VID, "en")["segment_count"] == 2  # cache vẫn giữ bản gốc

    fresh = svc.get_transcript(VID, "en", clean=True, use_cache=False)
    assert fresh["text"] == "xin chào" and fresh["cleaning"]["segments_dropped"] == 1


def test_cli_clean_flag(settings, cache, capsys):
    svc = _svc(settings, cache, [])
    assert main.main([VID, "--lang", "en", "--clean"], service=svc) == 0
    out = capsys.readouterr().out
    assert "lọc: xóa 3 chú thích" in out
    assert (settings.output_dir / VID / "en.txt").read_text(encoding="utf-8") == "xin chào\n"
