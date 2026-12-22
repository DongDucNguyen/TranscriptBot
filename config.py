"""Cấu hình tập trung cho YouTube Transcript Bot.

Mọi giá trị có thể ghi đè bằng biến môi trường tiền tố ``TRANSCRIPT_BOT_``.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

def _documents_dir() -> Path:
    """Thư mục Documents thật của người dùng (Windows có thể bị chuyển sang OneDrive)."""
    if sys.platform == "win32":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:  # CSIDL_PERSONAL
                return Path(buf.value)
        except Exception:  # noqa: BLE001
            pass
    return Path.home() / "Documents"


# Chạy từ mã nguồn (thư mục dự án): kết quả nằm trong thư mục dự án.
# Bản đã cài (exe/app đóng gói, hoặc bộ cài script đánh dấu bằng file "installed.txt"): thư mục
# cài đặt thường không ghi được hoặc bị ẩn -> lưu vào Documents/TranscriptBot.
# Đặt file "portable.txt" cạnh file chạy để giữ kết quả ngay cạnh nó (bản portable).
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
INSTALLED = getattr(sys, "frozen", False) or (APP_DIR / "installed.txt").exists()
if INSTALLED and not (APP_DIR / "portable.txt").exists():
    BASE_DIR = _documents_dir() / "TranscriptBot"
else:
    BASE_DIR = APP_DIR


def _env(name: str, default: str) -> str:
    return os.environ.get(f"TRANSCRIPT_BOT_{name}", default)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(f"TRANSCRIPT_BOT_{name}")
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    output_dir: Path = field(default_factory=lambda: BASE_DIR / "outputs")
    cache_path: Path = field(default_factory=lambda: BASE_DIR / "outputs" / "cache.sqlite3")
    # 0 hoặc âm = cache không hết hạn
    cache_ttl_days: float = 30.0

    # Timeout (giây)
    request_timeout: float = 30.0
    ytdlp_timeout: float = 180.0
    audio_download_timeout: float = 1800.0

    # Retry có giới hạn cho lỗi tạm thời
    max_retries: int = 2
    backoff_base: float = 1.0
    backoff_max: float = 10.0

    # Kiểm tra dữ liệu
    gap_warning_seconds: float = 30.0
    tail_gap_warning_seconds: float = 60.0

    # Faster-Whisper
    whisper_model_cpu: str = "small"
    whisper_model_gpu: str = "large-v3"
    whisper_gpu: bool = False
    whisper_concurrency: int = 1

    # API
    max_workers: int = 2
    api_allow_audio_download: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        output_dir = Path(_env("OUTPUT_DIR", str(BASE_DIR / "outputs")))
        return cls(
            output_dir=output_dir,
            cache_path=Path(_env("CACHE_PATH", str(output_dir / "cache.sqlite3"))),
            cache_ttl_days=float(_env("CACHE_TTL_DAYS", "30")),
            request_timeout=float(_env("REQUEST_TIMEOUT", "30")),
            ytdlp_timeout=float(_env("YTDLP_TIMEOUT", "180")),
            audio_download_timeout=float(_env("AUDIO_DOWNLOAD_TIMEOUT", "1800")),
            max_retries=int(_env("MAX_RETRIES", "2")),
            backoff_base=float(_env("BACKOFF_BASE", "1")),
            backoff_max=float(_env("BACKOFF_MAX", "10")),
            gap_warning_seconds=float(_env("GAP_WARNING_SECONDS", "30")),
            tail_gap_warning_seconds=float(_env("TAIL_GAP_WARNING_SECONDS", "60")),
            whisper_model_cpu=_env("WHISPER_MODEL_CPU", "small"),
            whisper_model_gpu=_env("WHISPER_MODEL_GPU", "large-v3"),
            whisper_gpu=_env_bool("WHISPER_GPU", False),
            whisper_concurrency=max(1, int(_env("WHISPER_CONCURRENCY", "1"))),
            max_workers=max(1, int(_env("MAX_WORKERS", "2"))),
            api_allow_audio_download=_env_bool("API_ALLOW_AUDIO_DOWNLOAD", False),
        )

    def with_overrides(self, **kwargs) -> "Settings":
        clean = {k: v for k, v in kwargs.items() if v is not None}
        return replace(self, **clean)
