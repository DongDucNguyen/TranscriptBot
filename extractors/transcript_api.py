"""Extractor chính: youtube-transcript-api (chỉ đọc phụ đề, không tải video)."""
from __future__ import annotations

import logging

import requests

from services.errors import ErrorCode, TranscriptError

SOURCE = "youtube-transcript-api"
log = logging.getLogger(__name__)


def base_lang(code: str | None) -> str:
    return (code or "").lower().replace("_", "-").split("-")[0]


def lang_matches(code: str, wanted: str) -> bool:
    code_l, wanted_l = code.lower().replace("_", "-"), wanted.lower().replace("_", "-")
    if code_l == wanted_l:
        return True
    # "th" khớp "th-TH"; "th-TH" khớp "th"
    return base_lang(code_l) == base_lang(wanted_l) and ("-" not in wanted_l or "-" not in code_l)


def track_info(track) -> dict:
    return {
        "language": getattr(track, "language", None),
        "language_code": track.language_code,
        "is_generated": bool(track.is_generated),
        "is_translatable": bool(getattr(track, "is_translatable", False)),
    }


def spoken_language_hint(captions_json) -> str | None:
    """Ngôn ngữ của audio track mặc định (gốc), nếu YouTube cung cấp.

    Video có lồng tiếng tự động có nhiều audio track (vd. "en-US.10", "th.4") và
    mỗi track có phụ đề ASR riêng; ``defaultAudioTrackIndex`` trỏ tới audio gốc.
    """
    try:
        audio_tracks = captions_json.get("audioTracks") or []
        if len(audio_tracks) < 2:
            return None
        idx = captions_json.get("defaultAudioTrackIndex", 0)
        track_id = audio_tracks[idx].get("audioTrackId") or ""
        lang = track_id.split(".")[0]
        return lang or None
    except (AttributeError, IndexError, TypeError):
        return None


def select_track(tracks, lang: str | None = None, spoken_hint: str | None = None):
    """Chọn track phụ đề. Trả về (track, lý do chọn).

    - Có ``lang``: khớp chính xác trước, sau đó khớp ngôn ngữ gốc (th ~ th-TH);
      ưu tiên phụ đề thủ công hơn phụ đề tự động.
    - Không có ``lang``: phụ đề tự động (ASR) thường cùng ngôn ngữ lời nói,
      nên ưu tiên phụ đề thủ công cùng ngôn ngữ đó, rồi tới chính track ASR,
      cuối cùng là phụ đề thủ công đầu tiên. ``spoken_hint`` (ngôn ngữ audio
      gốc) được ưu tiên khi có. Đây chỉ là suy đoán ngôn ngữ gốc.
    """
    tracks = list(tracks)
    if not tracks:
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "Video has no transcript tracks", SOURCE)

    if lang:
        candidates = [t for t in tracks if lang_matches(t.language_code, lang)]
        if not candidates:
            available = ", ".join(sorted({t.language_code for t in tracks}))
            raise TranscriptError(
                ErrorCode.NO_TRANSCRIPT, f"No transcript track for language '{lang}' (available: {available})", SOURCE
            )
        candidates.sort(key=lambda t: (t.language_code.lower() != lang.lower(), bool(t.is_generated)))
        chosen = candidates[0]
        kind = "auto-generated" if chosen.is_generated else "manual"
        return chosen, f"requested language '{lang}' ({kind})"

    generated = [t for t in tracks if t.is_generated]
    manual = [t for t in tracks if not t.is_generated]
    if spoken_hint:
        hint = base_lang(spoken_hint)
        same = [t for t in manual if base_lang(t.language_code) == hint]
        if same:
            return same[0], "manual track in the original audio language"
        same = [t for t in generated if base_lang(t.language_code) == hint]
        if same:
            return same[0], "auto-generated track of the original audio"
    if generated:
        spoken = base_lang(generated[0].language_code)
        same = [t for t in manual if base_lang(t.language_code) == spoken]
        if same:
            return same[0], "manual track in the auto-detected spoken language"
        return generated[0], "auto-generated track (likely the spoken language)"
    return manual[0], "first manual track (no auto-generated track to infer original language)"


class _TimeoutSession(requests.Session):
    def __init__(self, timeout: float):
        super().__init__()
        self._timeout = timeout

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", self._timeout)
        return super().request(method, url, **kwargs)


def map_exception(exc: Exception) -> TranscriptError:
    if isinstance(exc, TranscriptError):
        return exc
    import youtube_transcript_api as yta

    # CouldNotRetrieveTranscript có thuộc tính ``cause`` chứa nguyên nhân thật;
    # dòng đầu của str(exc) chỉ là câu chung chung.
    detail = ""
    try:
        detail = str(getattr(exc, "cause", "") or "")
    except Exception:  # noqa: BLE001
        detail = ""
    detail = detail or str(exc)
    detail = next((ln.strip() for ln in detail.splitlines() if ln.strip()), "")
    msg = f"{type(exc).__name__}: {detail[:300]}".rstrip(": ")
    checks = [
        ((yta.TranscriptsDisabled, yta.NoTranscriptFound), ErrorCode.NO_TRANSCRIPT),
        ((yta.InvalidVideoId, yta.VideoUnavailable), ErrorCode.VIDEO_UNAVAILABLE),
        ((yta.AgeRestricted, yta.VideoUnplayable), ErrorCode.ACCESS_RESTRICTED),
        ((yta.RequestBlocked,), ErrorCode.RATE_LIMITED),
        ((yta.YouTubeRequestFailed,), ErrorCode.NETWORK),
        ((requests.Timeout,), ErrorCode.TIMEOUT),
        ((requests.ConnectionError,), ErrorCode.NETWORK),
        ((yta.CouldNotRetrieveTranscript,), ErrorCode.EXTRACTOR_FAILED),
    ]
    for types, code in checks:
        if isinstance(exc, types):
            return TranscriptError(code, msg, SOURCE)
    return TranscriptError(ErrorCode.EXTRACTOR_FAILED, msg, SOURCE)


def _make_api(timeout: float):
    from youtube_transcript_api import YouTubeTranscriptApi

    return YouTubeTranscriptApi(http_client=_TimeoutSession(timeout))


def _capture_captions_json(api) -> dict:
    """Ghi lại captions JSON mà thư viện đã tải (không tạo thêm request).

    Dựa vào chi tiết nội bộ của youtube-transcript-api; nếu thư viện thay đổi,
    chỉ mất gợi ý ngôn ngữ gốc chứ không lỗi.
    """
    box: dict = {}
    fetcher = getattr(api, "_fetcher", None)
    original = getattr(fetcher, "_extract_captions_json", None)
    if fetcher is None or not callable(original):
        return box

    def wrapper(*args, **kwargs):
        result = original(*args, **kwargs)
        box["captions_json"] = result
        return result

    try:
        fetcher._extract_captions_json = wrapper
    except AttributeError:
        pass
    return box


def list_tracks(video_id: str, timeout: float = 30.0, api=None) -> list[dict]:
    api = api or _make_api(timeout)
    try:
        return [track_info(t) for t in api.list(video_id)]
    except Exception as exc:  # noqa: BLE001
        raise map_exception(exc) from exc


def extract(video_id: str, lang: str | None = None, settings=None, api=None, **_opts) -> dict:
    timeout = getattr(settings, "request_timeout", 30.0)
    api = api or _make_api(timeout)
    captured = _capture_captions_json(api)
    try:
        tracks = list(api.list(video_id))
        hint = spoken_language_hint(captured.get("captions_json"))
        track, reason = select_track(tracks, lang, spoken_hint=hint)
        log.info("youtube-transcript-api: chose %s (%s)", track.language_code, reason)
        fetched = track.fetch()
        segments = fetched.to_raw_data()
    except Exception as exc:  # noqa: BLE001
        raise map_exception(exc) from exc

    if not segments or not any(str(s.get("text", "")).strip() for s in segments):
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "Transcript track is empty", SOURCE)

    return {
        "source": SOURCE,
        "language": fetched.language_code,
        "language_name": getattr(fetched, "language", None),
        "is_generated": bool(fetched.is_generated),
        "selection_reason": reason,
        "available_tracks": [track_info(t) for t in tracks],
        "segments": segments,
    }
