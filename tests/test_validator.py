import math

import pytest

from services.errors import ErrorCode, TranscriptError
from services.validator import normalize_segments, validate


def test_normalize_drops_and_fixes():
    raw = [
        {"text": " hello ", "start": "1.0", "duration": 2},
        {"text": "   ", "start": 2, "duration": 1},
        {"text": "bad start", "start": -1, "duration": 1},
        {"text": "nan", "start": math.nan, "duration": 1},
        {"text": "inf dur", "start": 3, "duration": math.inf},
        {"text": "neg dur", "start": 4, "duration": -2},
        {"text": "win\r\nnewline", "start": 5, "duration": 1},
        "not a dict",
        {"text": None, "start": 6, "duration": 1},
    ]
    segs, issues = normalize_segments(raw)
    assert [s["text"] for s in segs] == ["hello", "inf dur", "neg dur", "win\nnewline"]
    assert segs[1]["duration"] == 0 and segs[2]["duration"] == 0
    assert segs[0]["start"] == 1.0
    assert any("empty" in i for i in issues)
    assert any("invalid timestamp" in i for i in issues)
    assert any("duration" in i for i in issues)


def test_duplicates_are_kept():
    raw = [{"text": "no", "start": 0, "duration": 1}, {"text": "no", "start": 1, "duration": 1}]
    segs, _ = normalize_segments(raw)
    assert len(segs) == 2


def test_empty_transcript_fails():
    with pytest.raises(TranscriptError) as exc:
        validate([])
    assert exc.value.code == ErrorCode.VALIDATION_FAILED


def test_validate_ok():
    segs = [{"text": "a", "start": 0.5, "duration": 2}, {"text": "b", "start": 3, "duration": 2}]
    report = validate(segs, video_duration=6)
    assert report["status"] == "ok"
    assert report["last_caption_end"] == 5
    assert report["coverage_ratio"] == pytest.approx(5 / 6, abs=1e-3)
    assert report["tail_gap"] == 1


def test_validate_warnings():
    segs = [
        {"text": "a", "start": 40, "duration": 2},
        {"text": "b", "start": 100, "duration": 2},
        {"text": "c", "start": 90, "duration": 20},
    ]
    report = validate(segs, video_duration=600, gap_threshold=30)
    assert report["status"] == "warning"
    assert report["out_of_order"] == 1
    assert report["large_gap_count"] == 1
    assert report["large_gaps"][0]["gap"] == 58
    joined = " ".join(report["warnings"])
    assert "first caption" in joined and "last" in joined and "order" in joined


def test_validate_ignores_bad_duration_metadata():
    segs = [{"text": "a", "start": 0, "duration": 1}]
    for dur in (None, 0, -5, "abc", math.nan):
        report = validate(segs, video_duration=dur)
        assert report["video_duration"] is None and report["coverage_ratio"] is None
