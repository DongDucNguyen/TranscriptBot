"""Lọc bỏ các thành phần không phải lời nói khỏi transcript (tùy chọn, mặc định tắt).

Phụ đề YouTube (nhất là phụ đề tự động) và Whisper hay chèn các chú thích như:
  - Thẻ âm thanh trong ngoặc vuông: ``[âm nhạc]``, ``[Music]``, ``[Applause]``,
    ``[vỗ tay]``, ``[hắng giọng]``... (có thể nằm giữa câu: "còn tôi [âm nhạc] là bị")
  - Ký hiệu nhạc: ``♪ ♫ ♬ ♩``
  - Dấu đổi người nói: ``>>`` (hoặc ``&gt;&gt;`` chưa được giải mã)
  - Cả đoạn chỉ là mô tả âm thanh trong ngoặc tròn: ``(laughs)``, ``(baaaah!!)``

Nguyên tắc: chỉ xóa phần chú thích, giữ nguyên lời nói và timestamp của đoạn.
Đoạn nào chỉ còn rỗng (không còn chữ/số) sau khi lọc thì bỏ cả đoạn.
Dữ liệu gốc trong cache không bị thay đổi, nên bật/tắt tùy chọn này không cần tải lại.
"""
from __future__ import annotations

import re
from collections import Counter

# Ngoặc vuông ngắn, không lồng nhau, trên một dòng. Giới hạn độ dài để không nuốt cả câu
# nếu phụ đề thủ công dùng ngoặc vuông cho nội dung dài.
_BRACKET = r"\[[^\[\]\n]{1,60}\]"
# Thẻ đứng ngay trước dấu câu: xóa luôn khoảng trắng phía trước ("tôi [âm nhạc]." -> "tôi.")
_BRACKET_BEFORE_PUNCT_RE = re.compile(r"[ \t]*" + _BRACKET + r"(?=[ \t]*[,.!?;:…])")
_BRACKET_RE = re.compile(r"[ \t]*" + _BRACKET + r"[ \t]*")
_MUSIC_RE = re.compile(r"[♪♫♬♩]+")
_SPEAKER_RE = re.compile(r"(?:>>|&gt;&gt;)+")
_PAREN_ONLY_RE = re.compile(r"^\s*\([^()\n]{1,60}\)\s*$")
_SPACES_RE = re.compile(r"[ \t]{2,}")

MAX_REPORTED_TAGS = 30


def _has_content(text: str) -> bool:
    return any(ch.isalnum() for ch in text)


def clean_text(text: str, tags: Counter | None = None) -> str:
    """Trả về ``text`` đã lọc; đếm các thẻ bị xóa vào ``tags`` (nếu có)."""
    if tags is not None:
        for m in re.finditer(_BRACKET, text):
            tags[m.group(0).lower()] += 1
        for m in _MUSIC_RE.finditer(text):
            tags["♪"] += len(m.group(0))
        for m in _SPEAKER_RE.finditer(text):
            tags[">>"] += 1
    out = _BRACKET_BEFORE_PUNCT_RE.sub("", text)
    out = _BRACKET_RE.sub(" ", out)
    out = _MUSIC_RE.sub(" ", out)
    out = _SPEAKER_RE.sub(" ", out)

    lines = []
    for line in out.split("\n"):
        line = _SPACES_RE.sub(" ", line).strip()
        if _PAREN_ONLY_RE.match(line):
            if tags is not None:
                tags[line.lower()] += 1
            continue
        # Chỉ còn dấu câu lẻ (vd. "[âm nhạc]," -> ",") thì bỏ dòng
        if line and _has_content(line):
            lines.append(line)
    return "\n".join(lines)


def clean_segments(segments: list[dict]) -> tuple[list[dict], dict]:
    """Lọc danh sách segment; trả về (segment mới, báo cáo)."""
    tags: Counter = Counter()
    cleaned: list[dict] = []
    changed = dropped = 0
    for seg in segments:
        text = clean_text(seg["text"], tags)
        if not text:
            dropped += 1
            continue
        if text != seg["text"]:
            changed += 1
        cleaned.append({**seg, "text": text})
    report = {
        "enabled": True,
        "segments_before": len(segments),
        "segments_after": len(cleaned),
        "segments_modified": changed,
        "segments_dropped": dropped,
        "removed_total": sum(tags.values()),
        "removed": dict(tags.most_common(MAX_REPORTED_TAGS)),
    }
    return cleaned, report


def cleaning_summary(report: dict) -> str:
    """Một dòng mô tả kết quả lọc, dùng cho log CLI/GUI."""
    top = ", ".join(f"{tag} x{n}" for tag, n in list(report["removed"].items())[:5])
    return (f"lọc: xóa {report['removed_total']} chú thích ({top or 'không có'}); "
            f"bỏ {report['segments_dropped']} đoạn rỗng, sửa {report['segments_modified']} đoạn")


def clean_transcript(data: dict) -> dict:
    """Bản sao của kết quả transcript với segment/text đã lọc và khóa ``cleaning`` mô tả thay đổi.

    Gọi lại trên dữ liệu đã lọc là an toàn (idempotent).
    """
    if (data.get("cleaning") or {}).get("enabled"):
        return dict(data)
    segments, report = clean_segments(data.get("segments") or [])
    out = dict(data)
    out["segments"] = segments
    out["segment_count"] = len(segments)
    out["text"] = "\n".join(s["text"] for s in segments)
    out["cleaning"] = report
    return out
