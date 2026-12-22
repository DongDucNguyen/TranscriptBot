"""Fallback Speech-to-Text bằng Faster-Whisper.

Chỉ dùng với audio bạn có quyền tải và xử lý. Việc tải audio từ YouTube chỉ
xảy ra khi người dùng bật rõ ràng ``allow_audio_download`` (CLI: ``--allow-audio``).
Faster-Whisper là phụ thuộc tùy chọn: ``pip install faster-whisper``.
"""
from __future__ import annotations

import logging
import tempfile
import threading
from pathlib import Path

from extractors.ytdlp_extractor import run_ytdlp
from services.errors import ErrorCode, TranscriptError
from services.url import canonical_url

SOURCE = "faster-whisper"
log = logging.getLogger(__name__)

_models: dict = {}
_models_lock = threading.Lock()


def _load_model(name: str, gpu: bool):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptError(
            ErrorCode.DEPENDENCY_MISSING, "faster-whisper is not installed (pip install faster-whisper)", SOURCE
        ) from exc
    key = (name, gpu)
    with _models_lock:
        if key not in _models:
            log.info("Loading Whisper model %s (gpu=%s) - first run downloads the model", name, gpu)
            _models[key] = WhisperModel(
                name,
                device="cuda" if gpu else "cpu",
                compute_type="float16" if gpu else "int8",
            )
        return _models[key]


def _decode_with_pyav(path: str, sampling_rate: int = 16000):
    """Giải mã audio về mono float32 16 kHz bằng PyAV (tương thích PyAV mới)."""
    import av
    import numpy as np

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=sampling_rate)
    chunks = []
    with av.open(path, mode="r") as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def decode_audio(path: str):
    """Dùng decoder của faster-whisper; nếu không tương thích phiên bản PyAV thì tự giải mã.

    faster-whisper 1.2.x gọi ``av.open(..., metadata_errors=...)`` mà PyAV >= 15 đã bỏ.
    """
    from faster_whisper.audio import decode_audio as fw_decode

    try:
        return fw_decode(path, sampling_rate=16000)
    except TypeError as exc:
        if "metadata_errors" not in str(exc):
            raise
        log.debug("faster-whisper decode_audio incompatible with installed PyAV; using fallback decoder")
        return _decode_with_pyav(path)


def transcribe_audio(path, language=None, gpu=False, model_name=None, settings=None) -> dict:
    if not Path(path).is_file():
        raise TranscriptError(ErrorCode.INTERNAL, f"Audio file not found: {path}", SOURCE)
    if model_name is None:
        if settings is not None:
            model_name = settings.whisper_model_gpu if gpu else settings.whisper_model_cpu
        else:
            model_name = "large-v3" if gpu else "small"
    model = _load_model(model_name, gpu)
    try:
        audio = decode_audio(str(path))
        if len(audio) == 0:
            raise TranscriptError(ErrorCode.EXTRACTOR_FAILED, "Audio file contains no decodable audio", SOURCE)
        segments, info = model.transcribe(audio, language=language, beam_size=5)
        rows = [
            {"text": s.text.strip(), "start": s.start, "duration": max(s.end - s.start, 0.0)}
            for s in segments
        ]
    except TranscriptError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise TranscriptError(ErrorCode.EXTRACTOR_FAILED, f"Whisper failed: {exc}", SOURCE) from exc
    return {
        "source": SOURCE,
        "language": info.language,
        "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 4),
        "is_generated": True,
        "model": model_name,
        "video_duration": getattr(info, "duration", None),
        "segments": rows,
        "text": "\n".join(r["text"] for r in rows),
    }


def download_audio(video_id: str, workdir: Path, timeout: float) -> Path:
    """Tải luồng audio tốt nhất (không cần FFmpeg; PyAV của faster-whisper tự giải mã)."""
    run_ytdlp(
        ["-f", "bestaudio/best", "--no-playlist", "-o", str(workdir / "audio.%(ext)s"), canonical_url(video_id)],
        timeout,
        source=SOURCE,
    )
    files = [p for p in workdir.glob("audio.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise TranscriptError(ErrorCode.EXTRACTOR_FAILED, "Audio download produced no file", SOURCE)
    return files[0]


def extract(video_id: str, lang: str | None = None, settings=None, audio_file=None,
            allow_audio_download: bool = False, gpu=None, **_opts) -> dict:
    gpu = bool(settings.whisper_gpu if gpu is None and settings is not None else gpu)
    if audio_file:
        return transcribe_audio(audio_file, language=lang, gpu=gpu, settings=settings)
    if not allow_audio_download:
        raise TranscriptError(
            ErrorCode.NO_TRANSCRIPT,
            "No subtitles; Speech-to-Text needs authorized audio (use --allow-audio or --audio-file)",
            SOURCE,
        )
    # Kiểm tra phụ thuộc trước khi tải audio để không tải vô ích
    try:
        import faster_whisper  # noqa: F401
    except ImportError as exc:
        raise TranscriptError(
            ErrorCode.DEPENDENCY_MISSING, "faster-whisper is not installed (pip install faster-whisper)", SOURCE
        ) from exc
    timeout = getattr(settings, "audio_download_timeout", 1800.0)
    with tempfile.TemporaryDirectory(prefix="ytaudio_") as tmp:
        audio = download_audio(video_id, Path(tmp), timeout)
        return transcribe_audio(audio, language=lang, gpu=gpu, settings=settings)
