from types import SimpleNamespace

import pytest
import requests
import youtube_transcript_api as yta

from extractors import transcript_api as ta
from services.errors import ErrorCode, TranscriptError


class FakeFetched:
    def __init__(self, code, generated, segments):
        self.language_code = code
        self.language = code.upper()
        self.is_generated = generated
        self._segments = segments

    def to_raw_data(self):
        return self._segments


class FakeTrack:
    def __init__(self, code, generated=False, segments=None):
        self.language_code = code
        self.language = code.upper()
        self.is_generated = generated
        self.is_translatable = True
        self._segments = segments if segments is not None else [{"text": code, "start": 0.0, "duration": 1.0}]

    def fetch(self):
        return FakeFetched(self.language_code, self.is_generated, self._segments)


class FakeApi:
    def __init__(self, tracks=None, exc=None, captions_json=None):
        self.tracks, self.exc = tracks or [], exc
        self._fetcher = SimpleNamespace(_extract_captions_json=lambda *a: captions_json or {})

    def list(self, video_id):
        if self.exc:
            raise self.exc
        self._fetcher._extract_captions_json(None, video_id)
        return iter(self.tracks)


def T(code, gen=False):
    return FakeTrack(code, gen)


def test_select_requested_lang_prefers_manual_and_exact():
    tracks = [T("th", True), T("th-TH"), T("th"), T("en")]
    track, reason = ta.select_track(tracks, "th")
    assert track.language_code == "th" and not track.is_generated
    assert "requested" in reason


def test_select_requested_lang_base_match():
    track, _ = ta.select_track([T("en"), T("th-TH", True)], "th")
    assert track.language_code == "th-TH"
    track, _ = ta.select_track([T("en"), T("th")], "th-TH")
    assert track.language_code == "th"


def test_select_requested_region_mismatch_rejected():
    with pytest.raises(TranscriptError) as exc:
        ta.select_track([T("pt-PT")], "pt-BR")
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


def test_select_missing_lang_lists_available():
    with pytest.raises(TranscriptError) as exc:
        ta.select_track([T("en"), T("de")], "th")
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT
    assert "de, en" in exc.value.message


def test_select_auto_prefers_manual_in_spoken_language():
    track, _ = ta.select_track([T("de"), T("en"), T("en", True)])
    assert track.language_code == "en" and not track.is_generated


def test_select_auto_prefers_asr_over_foreign_manual():
    track, _ = ta.select_track([T("de"), T("th", True)])
    assert track.language_code == "th" and track.is_generated


def test_select_auto_only_manual():
    track, _ = ta.select_track([T("ja"), T("en")])
    assert track.language_code == "ja"


def test_select_uses_original_audio_hint():
    # Video lồng tiếng tự động: ASR tiếng Anh đứng trước nhưng audio gốc là tiếng Thái
    track, reason = ta.select_track([T("en", True), T("th", True)], spoken_hint="th")
    assert track.language_code == "th"
    assert "original audio" in reason


def test_select_empty():
    with pytest.raises(TranscriptError) as exc:
        ta.select_track([])
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


@pytest.mark.parametrize(
    "captions_json,expected",
    [
        ({"audioTracks": [{"audioTrackId": "en-US.10"}, {"audioTrackId": "th.4"}], "defaultAudioTrackIndex": 1},
         "th"),
        ({"audioTracks": [{"audioTrackId": "en.4"}]}, None),
        ({}, None),
        (None, None),
        ({"audioTracks": [{}, {}], "defaultAudioTrackIndex": 5}, None),
    ],
)
def test_spoken_language_hint(captions_json, expected):
    assert ta.spoken_language_hint(captions_json) == expected


def test_extract_with_dubbed_video():
    cj = {"audioTracks": [{"audioTrackId": "en-US.10"}, {"audioTrackId": "th.4"}], "defaultAudioTrackIndex": 1}
    api = FakeApi([T("en", True), T("th", True)], captions_json=cj)
    data = ta.extract("abcdefghijk", api=api)
    assert data["language"] == "th"
    assert data["source"] == ta.SOURCE
    assert data["is_generated"] is True
    assert len(data["available_tracks"]) == 2


def test_extract_empty_transcript():
    api = FakeApi([FakeTrack("en", segments=[{"text": "  ", "start": 0, "duration": 1}])])
    with pytest.raises(TranscriptError) as exc:
        ta.extract("abcdefghijk", api=api)
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


@pytest.mark.parametrize(
    "exc,code",
    [
        (yta.TranscriptsDisabled("abcdefghijk"), ErrorCode.NO_TRANSCRIPT),
        (yta.VideoUnavailable("abcdefghijk"), ErrorCode.VIDEO_UNAVAILABLE),
        (yta.InvalidVideoId("abcdefghijk"), ErrorCode.VIDEO_UNAVAILABLE),
        (yta.AgeRestricted("abcdefghijk"), ErrorCode.ACCESS_RESTRICTED),
        (yta.RequestBlocked("abcdefghijk"), ErrorCode.RATE_LIMITED),
        (yta.IpBlocked("abcdefghijk"), ErrorCode.RATE_LIMITED),
        (requests.Timeout("slow"), ErrorCode.TIMEOUT),
        (requests.ConnectionError("down"), ErrorCode.NETWORK),
        (ValueError("weird"), ErrorCode.EXTRACTOR_FAILED),
    ],
)
def test_error_mapping(exc, code):
    api = FakeApi(exc=exc)
    with pytest.raises(TranscriptError) as err:
        ta.extract("abcdefghijk", api=api)
    assert err.value.code == code
    assert err.value.source == ta.SOURCE


def test_error_message_uses_real_cause():
    err = ta.map_exception(yta.TranscriptsDisabled("abcdefghijk"))
    assert err.message == "TranscriptsDisabled: Subtitles are disabled for this video"
    err = ta.map_exception(yta.VideoUnavailable("abcdefghijk"))
    assert err.message == "VideoUnavailable: The video is no longer available"
    assert ta.map_exception(ValueError("")).message == "ValueError"


def test_list_tracks():
    out = ta.list_tracks("abcdefghijk", api=FakeApi([T("en"), T("th", True)]))
    assert out[1] == {"language": "TH", "language_code": "th", "is_generated": True, "is_translatable": True}


def test_timeout_session_sets_default_timeout(monkeypatch):
    seen = {}

    def fake_request(self, method, url, **kwargs):
        seen.update(kwargs)
        return "ok"

    monkeypatch.setattr(requests.Session, "request", fake_request)
    s = ta._TimeoutSession(7)
    s.request("GET", "https://www.youtube.com")
    assert seen["timeout"] == 7
