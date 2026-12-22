"""Kiểm thử end-to-end với YouTube thật. Chỉ chạy khi RUN_NETWORK_TESTS=1.

    $env:RUN_NETWORK_TESTS="1"; .venv\\Scripts\\python.exe -m pytest tests/test_e2e_network.py -v
"""
import os

import pytest

from services.errors import ErrorCode, TranscriptError
from services.transcript_service import TranscriptService

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(os.environ.get("RUN_NETWORK_TESTS") != "1", reason="set RUN_NETWORK_TESTS=1"),
]

MANUAL_EN = "jNQXAC9IVRw"  # "Me at the zoo": phụ đề thủ công en, de
THAI_DUBBED = "_wSQ2IWqPGU"  # audio gốc tiếng Thái + lồng tiếng tự động tiếng Anh


@pytest.fixture
def svc(settings, cache):
    return TranscriptService(settings, cache=cache)


def test_manual_captions(svc):
    data = svc.get_transcript(f"https://www.youtube.com/watch?v={MANUAL_EN}")
    assert data["source"] == "youtube-transcript-api"
    assert data["language"] == "en" and data["is_generated"] is False
    assert data["segment_count"] > 0


def test_ytdlp_matches_primary(svc):
    a = svc.get_transcript(MANUAL_EN, "en", source="api", save=False)
    b = svc.get_transcript(MANUAL_EN, "en", source="ytdlp", save=False)
    assert [s["text"] for s in a["segments"]] == [s["text"] for s in b["segments"]]
    assert b["video_duration"] and b["validation"]["coverage_ratio"] is not None


@pytest.mark.parametrize("source", ["api", "ytdlp"])
def test_thai_original_language_detected(svc, source):
    data = svc.get_transcript(THAI_DUBBED, source=source, save=False)
    assert data["language"] == "th" and data["is_generated"] is True


def test_thai_unicode_files(svc):
    data = svc.get_transcript(THAI_DUBBED, "th")
    text = open(data["files"]["txt"], encoding="utf-8").read()
    assert any("฀" <= ch <= "๿" for ch in text)


def test_missing_language(svc):
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript(MANUAL_EN, "th", save=False)
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


def test_nonexistent_video(svc):
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript("aaaaaaaaaaa", save=False)
    assert exc.value.code in (ErrorCode.VIDEO_UNAVAILABLE, ErrorCode.NO_TRANSCRIPT)
