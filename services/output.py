"""Xuất kết quả ra TXT / JSON / SRT (UTF-8, an toàn cho tiếng Thái)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from services.sentences import split_sentences

SUPPORTED_FORMATS = ("json", "txt", "srt")


def safe_name(value: str) -> str:
    # Chỉ bỏ dấu chấm ở đầu/cuối (tránh "..", file ẩn); giữ "_" và "-" vì video ID có thể bắt đầu bằng chúng
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", value or "unknown").strip(".")
    return cleaned or "unknown"


def format_timestamp(seconds: float, srt: bool = False) -> str:
    total_ms = int(round(max(seconds, 0.0) * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    if srt:
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def to_txt(data: dict, timestamps: bool = False, sentences: bool = False) -> str:
    """``sentences=True``: mỗi dòng một câu hoàn chỉnh (không dùng chung với ``timestamps``)."""
    if sentences:
        if timestamps:
            raise ValueError("TXT sentence mode cannot be combined with timestamps")
        lines = data.get("sentences")
        if lines is None:
            lines = split_sentences(data["segments"])
        return "\n".join(lines) + "\n"
    if not timestamps:
        return "\n".join(s["text"] for s in data["segments"]) + "\n"
    lines = [f"[{format_timestamp(s['start'])}] {s['text']}" for s in data["segments"]]
    return "\n".join(lines) + "\n"


def to_srt(data: dict) -> str:
    segments = data["segments"]
    blocks = []
    for i, seg in enumerate(segments):
        start = seg["start"]
        end = start + seg["duration"]
        nxt = segments[i + 1]["start"] if i + 1 < len(segments) else None
        if seg["duration"] <= 0:
            end = nxt if nxt is not None and nxt > start else start + 2.0
        elif nxt is not None and start < nxt < end:
            # Phụ đề tự động của YouTube chồng lấn thời gian; cắt để player không hiện 2 cue chồng nhau
            end = nxt
        blocks.append(
            f"{i + 1}\n{format_timestamp(start, srt=True)} --> {format_timestamp(end, srt=True)}\n{seg['text']}\n"
        )
    return "\n".join(blocks)


def to_json(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def save(data: dict, output_dir: Path, formats=SUPPORTED_FORMATS, timestamps: bool = False,
         raw_subtitle: str | None = None, sentences: bool = False) -> dict:
    """Ghi file vào ``output_dir/<video_id>/<language>.<ext>``; trả về map format -> path."""
    folder = Path(output_dir) / safe_name(data["video_id"])
    folder.mkdir(parents=True, exist_ok=True)
    stem = safe_name(data.get("language") or "unknown")
    written = {}
    for fmt in formats:
        if fmt not in SUPPORTED_FORMATS:
            raise ValueError(f"Unsupported format: {fmt}")
        if fmt == "json":
            content = to_json(data)
        elif fmt == "txt":
            content = to_txt(data, timestamps=timestamps, sentences=sentences)
        else:
            content = to_srt(data)
        path = folder / f"{stem}.{fmt}"
        path.write_text(content, encoding="utf-8", newline="\n")
        written[fmt] = str(path)
    vtt_path = folder / f"{stem}.source.vtt"
    if raw_subtitle:
        vtt_path.write_text(raw_subtitle, encoding="utf-8", newline="\n")
        written["source_vtt"] = str(vtt_path)
    elif vtt_path.exists():
        if data.get("source") == "yt-dlp":
            written["source_vtt"] = str(vtt_path)  # cache hit: bản VTT gốc vẫn tương ứng
        else:
            vtt_path.unlink()  # VTT cũ từ nguồn khác, không còn khớp với JSON/TXT
    return written
