import threading

import pytest

from services.errors import ErrorCode, TranscriptError
from services.transcript_service import TranscriptService
from tests.conftest import make_raw

VID = "dQw4w9WgXcQ"


class Recorder:
    """Extractor giả: trả về lần lượt các phần tử của ``outcomes`` (exception hoặc dict)."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, video_id, lang, settings, **opts):
        self.calls.append((video_id, lang, opts))
        item = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(item, Exception):
            raise item
        return item


def err(code, msg="x", source=None):
    return TranscriptError(code, msg, source)


def make_service(settings, cache, **extractors):
    base = {
        "api": Recorder(err(ErrorCode.NO_TRANSCRIPT)),
        "ytdlp": Recorder(err(ErrorCode.NO_TRANSCRIPT)),
        "whisper": Recorder(err(ErrorCode.NO_TRANSCRIPT)),
    }
    base.update(extractors)
    sleeps = []
    svc = TranscriptService(settings, cache=cache, extractors=base, sleep=sleeps.append)
    svc.sleeps = sleeps
    return svc


def test_primary_success_saves_and_caches(settings, cache):
    api = Recorder(make_raw(language="th", generated=True))
    svc = make_service(settings, cache, api=api)
    data = svc.get_transcript(f"https://youtu.be/{VID}", "th")
    assert data["source"] == "youtube-transcript-api"
    assert data["language"] == "th" and data["is_generated"] is True
    assert data["segment_count"] == 3 and data["text"] == "line 0\nline 1\nline 2"
    assert data["validation"]["status"] == "ok"
    assert data["from_cache"] is False
    assert set(data["files"]) == {"json", "txt", "srt"}
    assert api.calls[0][1] == "th"
    assert svc.extractors["ytdlp"].calls == []

    again = svc.get_transcript(VID, "th")
    assert again["from_cache"] is True and len(api.calls) == 1
    # use_cache=False lấy lại từ nguồn
    svc.get_transcript(VID, "th", use_cache=False)
    assert len(api.calls) == 2


def test_fallback_to_ytdlp_keeps_raw_vtt(settings, cache):
    ytdlp = Recorder(make_raw(source="yt-dlp", raw_subtitle="WEBVTT\n", video_duration=10, title="T"))
    svc = make_service(settings, cache, ytdlp=ytdlp)
    data = svc.get_transcript(VID)
    assert data["source"] == "yt-dlp" and data["title"] == "T" and data["video_duration"] == 10
    assert data["attempts"] == [{"source": "api", "code": "no_transcript", "message": "x"}]
    assert "raw_subtitle" not in data
    assert "source_vtt" in data["files"]


def test_whisper_not_used_without_permission(settings, cache):
    svc = make_service(settings, cache)
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript(VID)
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT
    assert [a["source"] for a in exc.value.attempts] == ["api", "ytdlp"]
    assert svc.extractors["whisper"].calls == []


def test_whisper_used_when_allowed(settings, cache):
    whisper = Recorder(make_raw(source="faster-whisper", generated=True, model="small"))
    svc = make_service(settings, cache, whisper=whisper)
    data = svc.get_transcript(VID, allow_audio_download=True)
    assert data["source"] == "faster-whisper" and data["model"] == "small"
    assert whisper.calls[0][2]["allow_audio_download"] is True


def test_audio_file_not_cached(settings, cache, tmp_path):
    whisper = Recorder(make_raw(source="faster-whisper", generated=True))
    svc = make_service(settings, cache, whisper=whisper)
    svc.get_transcript(VID, source="whisper", audio_file=str(tmp_path / "a.wav"))
    assert cache.get(VID, "auto@whisper") is None


@pytest.mark.parametrize("code", [ErrorCode.ACCESS_RESTRICTED, ErrorCode.VIDEO_UNAVAILABLE])
def test_no_fallback_for_access_errors(settings, cache, code):
    svc = make_service(settings, cache, api=Recorder(err(code)))
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript(VID, allow_audio_download=True)
    assert exc.value.code == code
    assert svc.extractors["ytdlp"].calls == [] and svc.extractors["whisper"].calls == []


def test_rate_limit_retries_then_stops(settings, cache):
    api = Recorder(err(ErrorCode.RATE_LIMITED))
    svc = make_service(settings, cache, api=api)
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript(VID)
    assert exc.value.code == ErrorCode.RATE_LIMITED
    assert len(api.calls) == settings.max_retries + 1  # retry có giới hạn
    assert len(svc.sleeps) == settings.max_retries
    assert svc.extractors["ytdlp"].calls == []  # không dùng fallback để vượt giới hạn


def test_transient_error_then_success(settings, cache):
    api = Recorder(err(ErrorCode.NETWORK), make_raw())
    svc = make_service(settings, cache, api=api)
    data = svc.get_transcript(VID)
    assert data["source"] == "youtube-transcript-api" and len(api.calls) == 2


def test_timeout_exhausted_falls_back(settings, cache):
    api = Recorder(err(ErrorCode.TIMEOUT))
    ytdlp = Recorder(make_raw(source="yt-dlp"))
    svc = make_service(settings, cache, api=api, ytdlp=ytdlp)
    data = svc.get_transcript(VID)
    assert data["source"] == "yt-dlp" and len(api.calls) == 3
    assert data["attempts"][0]["code"] == "timeout"


def test_backoff_is_exponential_and_capped(settings, cache):
    s = settings.with_overrides(max_retries=4, backoff_base=1.0, backoff_max=3.0)
    api = Recorder(err(ErrorCode.NETWORK))
    svc = make_service(s, cache, api=api)
    with pytest.raises(TranscriptError):
        svc.get_transcript(VID, source="api")
    assert svc.sleeps == [1.0, 2.0, 3.0, 3.0]


def test_empty_result_falls_back(settings, cache):
    api = Recorder(make_raw(n=0))
    ytdlp = Recorder(make_raw(source="yt-dlp"))
    svc = make_service(settings, cache, api=api, ytdlp=ytdlp)
    data = svc.get_transcript(VID)
    assert data["source"] == "yt-dlp"
    assert data["attempts"][0]["code"] == "validation_failed"


def test_crashing_extractor_is_internal_error(settings, cache):
    svc = make_service(settings, cache, api=Recorder(RuntimeError("boom")))
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript(VID)
    assert exc.value.code == ErrorCode.INTERNAL


def test_invalid_url(settings, cache):
    svc = make_service(settings, cache)
    with pytest.raises(TranscriptError) as exc:
        svc.get_transcript("https://evil.com/watch?v=" + VID)
    assert exc.value.code == ErrorCode.INVALID_URL


def test_forced_source_uses_separate_cache(settings, cache):
    api = Recorder(make_raw())
    ytdlp = Recorder(make_raw(source="yt-dlp"))
    svc = make_service(settings, cache, api=api, ytdlp=ytdlp)
    assert svc.get_transcript(VID, source="ytdlp")["source"] == "yt-dlp"
    assert svc.get_transcript(VID)["source"] == "youtube-transcript-api"
    assert svc.get_transcript(VID, source="ytdlp")["from_cache"] is True
    with pytest.raises(TranscriptError):
        svc.get_transcript(VID, source="nope")


def test_whisper_concurrency_limited(settings, cache):
    active, peak = [0], [0]
    lock = threading.Lock()

    def slow_whisper(video_id, lang, settings, **opts):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        threading.Event().wait(0.05)
        with lock:
            active[0] -= 1
        return make_raw(source="faster-whisper")

    svc = make_service(settings, cache, whisper=slow_whisper)
    ids = ["aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"]
    threads = [threading.Thread(target=svc.get_transcript, args=(i,), kwargs={"source": "whisper", "save": False})
               for i in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak[0] == 1
