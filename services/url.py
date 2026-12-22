"""Kiểm tra URL YouTube và tách video ID (chống SSRF: chỉ chấp nhận host YouTube)."""
from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from services.errors import ErrorCode, TranscriptError

VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")

YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
SHORT_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
PATH_PREFIXES = ("shorts", "live", "embed", "v", "e")


def _invalid(msg: str) -> TranscriptError:
    return TranscriptError(ErrorCode.INVALID_URL, msg)


def get_video_id(value: str) -> str:
    if not isinstance(value, str):
        raise _invalid("URL must be a string")
    value = value.strip()
    if not value:
        raise _invalid("Empty URL")
    if VIDEO_ID_RE.fullmatch(value):
        return value

    lowered = value.lower()
    if not re.match(r"^[a-z][a-z0-9+.-]*://", lowered):
        # Cho phép dạng "youtu.be/xxx" hoặc "www.youtube.com/watch?v=xxx"
        if lowered.startswith(tuple(h + "/" for h in YOUTUBE_HOSTS | SHORT_HOSTS)):
            value = "https://" + value
        else:
            raise _invalid("Invalid URL scheme")

    url = urlparse(value)
    if url.scheme not in ("http", "https"):
        raise _invalid("Invalid URL scheme")
    if url.username or url.password:
        raise _invalid("Credentials in URL are not allowed")
    try:
        port = url.port
    except ValueError:
        raise _invalid("Invalid port") from None
    if port not in (None, 80, 443):
        raise _invalid("Unexpected port")

    host = (url.hostname or "").lower()
    parts = [p for p in url.path.split("/") if p]
    video_id = ""
    if host in SHORT_HOSTS:
        video_id = parts[0] if parts else ""
    elif host in YOUTUBE_HOSTS:
        if parts[:1] == ["watch"] and len(parts) == 1:
            video_id = parse_qs(url.query).get("v", [""])[0]
        elif len(parts) >= 2 and parts[0] in PATH_PREFIXES:
            video_id = parts[1]
    else:
        raise _invalid(f"Host not allowed: {host or '(none)'}")

    if not VIDEO_ID_RE.fullmatch(video_id):
        raise _invalid("Invalid YouTube video ID")
    return video_id


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"
