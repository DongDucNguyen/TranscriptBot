"""Orchestrator: URL -> cache -> extractor chính -> fallback hợp lệ -> kiểm tra -> lưu."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from config import Settings
from services import output
from services.cache import TranscriptCache
from services.cleaner import clean_transcript
from services.errors import ErrorCode, TranscriptError
from services.sentences import split_sentences
from services.url import canonical_url, get_video_id
from services.validator import normalize_segments, validate

log = logging.getLogger(__name__)

SOURCES = ("api", "ytdlp", "whisper")


def _default_extractors() -> dict:
    from extractors import transcript_api, whisper_extractor, ytdlp_extractor

    return {
        "api": transcript_api.extract,
        "ytdlp": ytdlp_extractor.extract,
        "whisper": whisper_extractor.extract,
    }


class TranscriptService:
    def __init__(self, settings: Settings | None = None, cache: TranscriptCache | None = None,
                 extractors: dict | None = None, sleep=time.sleep):
        self.settings = settings or Settings.from_env()
        self.cache = cache if cache is not None else TranscriptCache(
            self.settings.cache_path, self.settings.cache_ttl_days
        )
        self.extractors = extractors or _default_extractors()
        self._sleep = sleep
        self._whisper_gate = threading.BoundedSemaphore(self.settings.whisper_concurrency)

    # ------------------------------------------------------------------ helpers
    def _call_with_retry(self, name: str, fn, *args, **kwargs):
        attempts = self.settings.max_retries + 1
        for i in range(attempts):
            try:
                return fn(*args, **kwargs)
            except TranscriptError as exc:
                if not exc.source:
                    exc.source = name
                if not exc.transient or i == attempts - 1:
                    raise
                delay = min(self.settings.backoff_base * (2 ** i), self.settings.backoff_max)
                log.warning("%s: %s - retry %d/%d in %.1fs", name, exc, i + 1, attempts - 1, delay)
                self._sleep(delay)
            except Exception as exc:  # noqa: BLE001 - lỗi nội bộ của extractor
                log.exception("%s crashed", name)
                raise TranscriptError(ErrorCode.INTERNAL, f"{type(exc).__name__}: {exc}", name) from exc
        raise AssertionError("unreachable")

    def _run_extractor(self, name, video_id, lang, opts):
        fn = self.extractors[name]
        if name == "whisper":
            with self._whisper_gate:
                return self._call_with_retry(name, fn, video_id, lang, self.settings, **opts)
        return self._call_with_retry(name, fn, video_id, lang, self.settings, **opts)

    @staticmethod
    def _final_error(attempts: list[dict], last: TranscriptError) -> TranscriptError:
        codes = [a["code"] for a in attempts]
        if all(c == ErrorCode.NO_TRANSCRIPT.value for c in codes):
            code, msg = ErrorCode.NO_TRANSCRIPT, "No transcript available from any source"
        else:
            code, msg = last.code, last.message
        return TranscriptError(code, msg, last.source, attempts=attempts)

    # --------------------------------------------------------------------- main
    def get_transcript(self, url_or_id: str, lang: str | None = None, *, use_cache: bool = True,
                       source: str = "auto", allow_audio_download: bool = False, audio_file=None,
                       gpu=None, save: bool = True, formats=output.SUPPORTED_FORMATS,
                       timestamps: bool = False, clean: bool = False, sentences: bool = False) -> dict:
        """``clean=True``: lọc [âm nhạc], ♪, >>... khỏi kết quả trả về và file xuất.
        ``sentences=True``: thêm khóa ``sentences`` (từng câu hoàn chỉnh) và ghi TXT mỗi dòng một câu;
        không dùng chung với ``timestamps``.

        Cache luôn lưu bản gốc, nên đổi ``clean``/``sentences`` không cần tải lại từ nguồn.
        """
        if sentences and timestamps:
            raise ValueError("sentences=True cannot be combined with timestamps=True")
        video_id = get_video_id(url_or_id)
        lang = (lang or "").strip() or None

        if source == "auto":
            order = ["api", "ytdlp"]
            if allow_audio_download or audio_file:
                order.append("whisper")
        elif source in SOURCES:
            order = [source]
        else:
            raise TranscriptError(ErrorCode.INTERNAL, f"Unknown source: {source}")

        cache_lang = lang if source == "auto" else f"{lang or 'auto'}@{source}"
        if use_cache and not audio_file:
            cached = self.cache.get(video_id, cache_lang)
            if cached:
                log.info("cache hit %s/%s", video_id, cache_lang)
                cached = self._post_process(cached, clean, sentences)
                if save:
                    cached["files"] = output.save(cached, self.settings.output_dir, formats, timestamps,
                                                  sentences=sentences)
                cached["from_cache"] = True
                return cached

        opts = {"allow_audio_download": allow_audio_download, "audio_file": audio_file, "gpu": gpu}
        attempts: list[dict] = []
        raw = None
        last_error: TranscriptError | None = None
        started = time.monotonic()
        for name in order:
            try:
                raw = self._run_extractor(name, video_id, lang, opts)
                prepared = self._prepare(video_id, raw)
                break
            except TranscriptError as exc:
                exc.source = exc.source or name
                attempts.append({"source": exc.source, "code": exc.code.value, "message": exc.message})
                last_error = exc
                raw = None
                log.warning("%s failed: %s", name, exc)
                if not exc.allows_fallback:
                    raise TranscriptError(exc.code, exc.message, exc.source, attempts=attempts) from exc
        if raw is None:
            raise self._final_error(attempts, last_error)

        data = prepared
        data["attempts"] = attempts
        data["elapsed_seconds"] = round(time.monotonic() - started, 3)
        raw_subtitle = raw.get("raw_subtitle")

        if not audio_file:
            self.cache.set(video_id, cache_lang, data)
        data = self._post_process(data, clean, sentences)
        if save:
            data["files"] = output.save(data, self.settings.output_dir, formats, timestamps, raw_subtitle,
                                        sentences=sentences)
        data["from_cache"] = False
        return data

    @staticmethod
    def _post_process(data: dict, clean: bool, sentences: bool) -> dict:
        """Áp dụng sau cache (cache giữ bản gốc). Lọc trước rồi mới tách câu."""
        if clean:
            data = clean_transcript(data)
        if sentences:
            data = dict(data)
            data["sentences"] = split_sentences(data["segments"])
        return data

    def _prepare(self, video_id: str, raw: dict) -> dict:
        segments, issues = normalize_segments(raw.get("segments"))
        report = validate(
            segments,
            video_duration=raw.get("video_duration"),
            gap_threshold=self.settings.gap_warning_seconds,
            tail_gap_threshold=self.settings.tail_gap_warning_seconds,
            prior_issues=issues,
        )
        data = {
            "video_id": video_id,
            "url": canonical_url(video_id),
            "title": raw.get("title"),
            "source": raw.get("source"),
            "language": raw.get("language") or "unknown",
            "language_name": raw.get("language_name"),
            "is_generated": bool(raw.get("is_generated")),
            "selection_reason": raw.get("selection_reason"),
            "video_duration": report["video_duration"],
            "segment_count": len(segments),
            "last_caption_end": report["last_caption_end"],
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "validation": report,
        }
        for extra in ("available_tracks", "model", "language_probability"):
            if raw.get(extra) is not None:
                data[extra] = raw[extra]
        data["text"] = "\n".join(s["text"] for s in segments)
        data["segments"] = segments
        return data
