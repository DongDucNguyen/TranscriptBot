"""Chuẩn hóa segment và kiểm tra độ đầy đủ (mục 9 của tài liệu hướng dẫn).

Nguyên tắc: không tự điền lời bị thiếu, không xóa đoạn trùng (có thể là lời
nói lặp thật); chỉ loại bỏ segment không hợp lệ và ghi nhận lại.
"""
from __future__ import annotations

import math

from services.errors import ErrorCode, TranscriptError

MAX_REPORTED_GAPS = 20


def _to_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_segments(raw_segments) -> tuple[list[dict], list[str]]:
    segments: list[dict] = []
    issues: list[str] = []
    dropped_empty = dropped_invalid = fixed_duration = 0

    for raw in raw_segments or []:
        if not isinstance(raw, dict):
            dropped_invalid += 1
            continue
        text = str(raw.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        start = _to_float(raw.get("start"))
        duration = _to_float(raw.get("duration"))
        if not text:
            dropped_empty += 1
            continue
        if start is None or start < 0:
            dropped_invalid += 1
            continue
        if duration is None or duration < 0:
            duration = 0.0
            fixed_duration += 1
        segments.append({"text": text, "start": round(start, 3), "duration": round(duration, 3)})

    if dropped_empty:
        issues.append(f"dropped {dropped_empty} empty segment(s)")
    if dropped_invalid:
        issues.append(f"dropped {dropped_invalid} segment(s) with invalid timestamp")
    if fixed_duration:
        issues.append(f"set duration=0 for {fixed_duration} segment(s) with invalid duration")
    return segments, issues


def validate(segments: list[dict], video_duration=None, gap_threshold: float = 30.0,
             tail_gap_threshold: float = 60.0, prior_issues=None) -> dict:
    """Trả về báo cáo kiểm tra. Ném VALIDATION_FAILED nếu transcript rỗng."""
    if not segments:
        raise TranscriptError(ErrorCode.VALIDATION_FAILED, "Transcript is empty after normalization")

    issues = list(prior_issues or [])
    warnings: list[str] = []

    out_of_order = sum(1 for a, b in zip(segments, segments[1:]) if b["start"] < a["start"])
    if out_of_order:
        warnings.append(f"{out_of_order} segment(s) out of chronological order")

    overlaps = 0
    large_gaps = []
    for prev, cur in zip(segments, segments[1:]):
        prev_end = prev["start"] + prev["duration"]
        if cur["start"] < prev_end - 0.001:
            overlaps += 1
        gap = cur["start"] - prev_end
        if gap >= gap_threshold:
            large_gaps.append({"after": round(prev_end, 3), "before": cur["start"], "gap": round(gap, 3)})
    if large_gaps:
        warnings.append(f"{len(large_gaps)} gap(s) >= {gap_threshold:g}s without captions")

    first_start = min(s["start"] for s in segments)
    last_end = max(s["start"] + s["duration"] for s in segments)

    duration = _to_float(video_duration)
    if duration is not None and duration <= 0:
        duration = None
    coverage = tail_gap = None
    if duration:
        coverage = round(min(last_end / duration, 1.0), 4)
        tail_gap = round(max(duration - last_end, 0.0), 3)
        if last_end > duration + 5:
            warnings.append("last caption ends after video duration")
        # Khoảng im lặng/nhạc cuối video không nhất thiết là thiếu phụ đề -> chỉ cảnh báo
        if tail_gap >= max(tail_gap_threshold, duration * 0.1):
            warnings.append(f"no captions for the last {tail_gap:g}s (may be silence/music)")
    if first_start >= gap_threshold:
        warnings.append(f"first caption starts at {first_start:g}s")

    return {
        "status": "warning" if warnings else "ok",
        "segment_count": len(segments),
        "first_start": round(first_start, 3),
        "last_caption_end": round(last_end, 3),
        "video_duration": duration,
        "coverage_ratio": coverage,
        "tail_gap": tail_gap,
        "out_of_order": out_of_order,
        "overlaps": overlaps,
        "large_gaps": large_gaps[:MAX_REPORTED_GAPS],
        "large_gap_count": len(large_gaps),
        "issues": issues,
        "warnings": warnings,
        "manual_review": "recommended: compare start/middle/end with the audio",
    }
