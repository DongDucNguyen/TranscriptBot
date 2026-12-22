"""Extractor dự phòng: tải riêng phụ đề bằng yt-dlp (``--skip-download``) và parse VTT.

yt-dlp được gọi bằng ``subprocess.run`` với danh sách đối số, có timeout,
không dùng ``shell=True``.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from extractors.transcript_api import base_lang
from services.errors import ErrorCode, TranscriptError
from services.url import canonical_url

SOURCE = "yt-dlp"
log = logging.getLogger(__name__)

INLINE_TAG_RE = re.compile(r"<\d{1,2}:\d{2}:\d{2}[.,]\d{3}>|<c[ .>]|</c>")
IGNORED_SUB_KEYS = {"live_chat", "rechat"}
ROLLING_TRANSITION_SECONDS = 0.05

_STDERR_RULES = [
    (("sign in to confirm your age", "age-restricted", "inappropriate for some users"), ErrorCode.ACCESS_RESTRICTED),
    (("private video", "members-only", "join this channel", "requires payment", "premium members"),
     ErrorCode.ACCESS_RESTRICTED),
    (("sign in to confirm you", "http error 429", "too many requests", "http error 403"), ErrorCode.RATE_LIMITED),
    (("video unavailable", "has been removed", "is not available", "does not exist", "incomplete youtube id"),
     ErrorCode.VIDEO_UNAVAILABLE),
    (("timed out", "timeout"), ErrorCode.TIMEOUT),
    (("unable to download webpage", "getaddrinfo", "name resolution", "connection", "network is unreachable",
      "temporary failure"), ErrorCode.NETWORK),
    (("no module named yt_dlp",), ErrorCode.DEPENDENCY_MISSING),
]


def classify_stderr(stderr: str) -> ErrorCode:
    text = (stderr or "").lower()
    for needles, code in _STDERR_RULES:
        if any(n in text for n in needles):
            return code
    return ErrorCode.EXTRACTOR_FAILED


def _last_error_line(stderr: str) -> str:
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    errors = [ln for ln in lines if ln.startswith("ERROR")]
    return (errors or lines or ["yt-dlp failed"])[-1][:500]


YTDLP_FLAG = "--run-yt-dlp"  # file .exe tự chạy yt-dlp khi nhận cờ này (xem launcher.py)


def ytdlp_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, YTDLP_FLAG]
    return [sys.executable, "-m", "yt_dlp"]


def run_ytdlp(args: list[str], timeout: float, source: str = SOURCE) -> subprocess.CompletedProcess:
    cmd = [*ytdlp_command(), "--ignore-config", "--no-warnings", "--no-progress", *args]
    log.debug("run: %s", cmd)
    extra = {"env": {**os.environ, "PYTHONIOENCODING": "utf-8"}}
    if sys.platform == "win32":
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # không bật cửa sổ console từ GUI
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, check=True, stdin=subprocess.DEVNULL, **extra,
        )
    except subprocess.TimeoutExpired as exc:
        raise TranscriptError(ErrorCode.TIMEOUT, f"yt-dlp timed out after {timeout:g}s", source) from exc
    except subprocess.CalledProcessError as exc:
        raise TranscriptError(classify_stderr(exc.stderr), _last_error_line(exc.stderr), source) from exc
    except OSError as exc:
        raise TranscriptError(ErrorCode.DEPENDENCY_MISSING, f"Cannot run yt-dlp: {exc}", source) from exc


def fetch_info(video_id: str, timeout: float) -> dict:
    proc = run_ytdlp(["--dump-single-json", "--skip-download", "--no-playlist", canonical_url(video_id)], timeout)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise TranscriptError(ErrorCode.EXTRACTOR_FAILED, "yt-dlp returned invalid JSON", SOURCE) from exc


def _matches(key: str, lang: str) -> bool:
    k, w = key.lower(), lang.lower()
    return k == w or (base_lang(k) == base_lang(w) and ("-" not in w or "-" not in k))


def choose_track(info: dict, lang: str | None = None) -> tuple[str, bool, str]:
    """Trả về (key phụ đề trong info, is_generated, lý do). Không dùng bản dịch máy."""
    manual = [k for k, v in (info.get("subtitles") or {}).items() if v and k not in IGNORED_SUB_KEYS]
    autos = info.get("automatic_captions") or {}
    orig_autos = [k for k, v in autos.items() if v and k.endswith("-orig")]
    video_lang = info.get("language")

    def auto_for(wanted: str):
        for k in orig_autos:
            if _matches(k[: -len("-orig")], wanted):
                return k
        # Bản yt-dlp/YouTube không đánh dấu "-orig": chỉ nhận khi đúng ngôn ngữ của video
        if not orig_autos and video_lang and _matches(video_lang, wanted):
            for k, v in autos.items():
                if v and _matches(k, wanted):
                    return k
        return None

    if lang:
        exact = [k for k in manual if k.lower() == lang.lower()] or [k for k in manual if _matches(k, lang)]
        if exact:
            return exact[0], False, f"requested language '{lang}' (manual)"
        key = auto_for(lang)
        if key:
            return key, True, f"requested language '{lang}' (auto-generated)"
        available = sorted(set(manual) | {k[: -len("-orig")] for k in orig_autos})
        raise TranscriptError(
            ErrorCode.NO_TRANSCRIPT,
            f"No subtitle for language '{lang}' (available: {', '.join(available) or 'none'})",
            SOURCE,
        )

    # info["language"] là ngôn ngữ audio gốc (video lồng tiếng tự động có nhiều "-orig")
    spoken = video_lang or (orig_autos[0][: -len("-orig")] if orig_autos else None)
    if spoken:
        same = [k for k in manual if base_lang(k) == base_lang(spoken)]
        if same:
            return same[0], False, "manual track in the spoken language"
        key = auto_for(spoken)
        if key:
            return key, True, "auto-generated track in the spoken language"
    if manual:
        return manual[0], False, "first manual track"
    if orig_autos:
        return orig_autos[0], True, "first auto-generated track"
    raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "Video has no subtitles", SOURCE)


def parse_vtt(text: str, rolling: bool | None = None) -> list[dict]:
    """Parse WebVTT thành segment ``{text, start, duration}`` (giây).

    Phụ đề tự động của YouTube dạng "cuộn" lặp lại dòng trước trong cue sau;
    các dòng lặp (không có tag thời gian nội dòng) được bỏ qua. Phụ đề thường
    giữ nguyên từng cue, kể cả khi trùng nội dung (có thể là lời lặp thật).
    """
    import webvtt

    try:
        vtt = webvtt.from_string(text)
    except Exception as exc:  # noqa: BLE001
        raise TranscriptError(ErrorCode.EXTRACTOR_FAILED, f"Cannot parse VTT: {exc}", SOURCE) from exc

    captions = list(vtt.captions)
    if rolling is None:
        rolling = any(INLINE_TAG_RE.search(c.raw_text or "") for c in captions)

    segments: list[dict] = []
    if not rolling:
        for cap in captions:
            body = html.unescape(cap.text or "").strip()
            if not body:
                continue
            start = cap.start_in_milliseconds / 1000
            end = cap.end_in_milliseconds / 1000
            segments.append({"text": body, "start": start, "duration": max(end - start, 0.0)})
        return segments

    # Cấu trúc cuộn của YouTube: cue chính = [dòng cũ (hoặc trống), dòng mới có tag thời gian];
    # cue chuyển tiếp ~10ms = [dòng vừa xong, trống]. Dòng mới luôn ở cuối cue chính.
    last_line = None
    for cap in captions:
        start = cap.start_in_milliseconds / 1000
        end = cap.end_in_milliseconds / 1000
        transition = (end - start) < ROLLING_TRANSITION_SECONDS
        raw_lines = (cap.raw_text or "").split("\n")
        for idx, raw_line in enumerate(raw_lines):
            tagged = bool(INLINE_TAG_RE.search(raw_line))
            line = html.unescape(re.sub(r"<[^>]+>", "", raw_line)).strip()
            if not line:
                continue
            if tagged:
                keep = True
            elif len(raw_lines) == 1:
                keep = line != last_line and not transition
            else:
                keep = idx == len(raw_lines) - 1 and not transition
            if keep:
                segments.append({"text": line, "start": start, "duration": max(end - start, 0.0)})
                last_line = line
    return segments


def download_subtitle(info: dict, key: str, generated: bool, workdir: Path, timeout: float) -> str:
    info_path = workdir / "info.json"
    info_path.write_text(json.dumps(info), encoding="utf-8")
    run_ytdlp(
        [
            "--load-info-json", str(info_path),
            "--skip-download",
            "--write-auto-subs" if generated else "--write-subs",
            "--sub-langs", f"^{re.escape(key)}$",
            "--sub-format", "vtt",
            "-o", str(workdir / "sub.%(ext)s"),
        ],
        timeout,
    )
    files = sorted(workdir.glob("*.vtt"))
    if not files:
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, f"yt-dlp did not produce a VTT file for '{key}'", SOURCE)
    return files[0].read_text(encoding="utf-8", errors="replace")


def extract(video_id: str, lang: str | None = None, settings=None, **_opts) -> dict:
    timeout = getattr(settings, "ytdlp_timeout", 180.0)
    info = fetch_info(video_id, timeout)
    key, generated, reason = choose_track(info, lang)
    log.info("yt-dlp: chose subtitle %s (%s)", key, reason)
    with tempfile.TemporaryDirectory(prefix="ytsub_") as tmp:
        raw = download_subtitle(info, key, generated, Path(tmp), timeout)
    segments = parse_vtt(raw)
    if not segments:
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "Subtitle file is empty", SOURCE)
    language = key[: -len("-orig")] if key.endswith("-orig") else key
    return {
        "source": SOURCE,
        "language": language,
        "is_generated": generated,
        "selection_reason": reason,
        "title": info.get("title"),
        "video_duration": info.get("duration"),
        "raw_subtitle": raw,
        "segments": segments,
    }
