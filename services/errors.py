"""Phân loại lỗi để orchestrator quyết định retry / fallback / dừng."""
from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    INVALID_URL = "invalid_url"
    NO_TRANSCRIPT = "no_transcript"
    VIDEO_UNAVAILABLE = "video_unavailable"
    ACCESS_RESTRICTED = "access_restricted"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    NETWORK = "network"
    EXTRACTOR_FAILED = "extractor_failed"
    DEPENDENCY_MISSING = "dependency_missing"
    VALIDATION_FAILED = "validation_failed"
    INTERNAL = "internal"


# Lỗi tạm thời: được retry với backoff có giới hạn.
TRANSIENT_CODES = frozenset({ErrorCode.RATE_LIMITED, ErrorCode.TIMEOUT, ErrorCode.NETWORK})

# Lỗi cho phép chuyển sang extractor dự phòng. Các lỗi về quyền truy cập
# (giới hạn tuổi, video riêng tư, bị chặn/429) KHÔNG nằm ở đây: fallback
# không được dùng để vượt quyền truy cập.
FALLBACK_CODES = frozenset(
    {
        ErrorCode.NO_TRANSCRIPT,
        ErrorCode.TIMEOUT,
        ErrorCode.NETWORK,
        ErrorCode.EXTRACTOR_FAILED,
        ErrorCode.DEPENDENCY_MISSING,
        ErrorCode.VALIDATION_FAILED,
    }
)


class TranscriptError(Exception):
    def __init__(self, code: ErrorCode, message: str, source: str | None = None, attempts=None):
        super().__init__(message)
        self.code = ErrorCode(code)
        self.message = message
        self.source = source
        self.attempts = list(attempts or [])

    @property
    def transient(self) -> bool:
        return self.code in TRANSIENT_CODES

    @property
    def allows_fallback(self) -> bool:
        return self.code in FALLBACK_CODES

    def to_dict(self) -> dict:
        data = {"code": self.code.value, "message": self.message}
        if self.source:
            data["source"] = self.source
        if self.attempts:
            data["attempts"] = self.attempts
        return data

    def __str__(self) -> str:
        prefix = f"[{self.source}] " if self.source else ""
        return f"{prefix}{self.code.value}: {self.message}"
