"""Ghép các segment phụ đề (thường bị cắt giữa câu) rồi tách lại thành từng câu hoàn chỉnh.

Phụ đề YouTube chia theo thời gian, không theo câu:
    "làm lại theo yêu cầu của Min nha. Năm" / "tôi 10 tuổi, kẻ buôn người giam giữ tôi"
Sau khi tách: "làm lại theo yêu cầu của Min nha." / "Năm tôi 10 tuổi, kẻ buôn người ..."

Câu kết thúc ở ``. ! ? …`` (kèm dấu đóng ngoặc/nháy phía sau) rồi tới khoảng trắng,
hoặc ở ``。！？`` (CJK). Không tách sau từ viết tắt (Mr., Dr., e.g., TP., ...) hoặc chữ cái
viết tắt đơn (J. K.). Văn bản không có dấu câu (vd. phụ đề tự động tiếng Thái, phụ đề tiếng Anh
cũ) được ngắt ở ranh giới segment khi câu đang gom dài quá ``max_chars``.

Câu tách ra không gắn timestamp chính xác (một câu có thể bắt đầu giữa segment), vì vậy chế độ
này không dùng chung với timestamp trong TXT.
"""
from __future__ import annotations

import re

DEFAULT_MAX_CHARS = 300

_CLOSERS = "\"'”’»)]」』）"
# Dấu kết câu + dấu đóng; nhóm "ws" bắt buộc với dấu Latin, không cần với dấu CJK
_END_RE = re.compile(
    rf"(?:[.!?…]+[{re.escape(_CLOSERS)}]*(?=\s|$)|[。！？]+[{re.escape(_CLOSERS)}]*)"
)
_ABBREVIATIONS = frozenset({
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e", "u.s", "u.k",
    "no", "vol", "fig", "approx", "inc", "ltd", "co", "jan", "feb", "mar", "apr", "jun", "jul",
    "aug", "sep", "sept", "oct", "nov", "dec", "tp", "ths", "pgs", "ts", "bs", "gs",
})
_CJK_RE = re.compile(r"[぀-ヿ㐀-鿿가-힯豈-﫿]")
_SPACES_RE = re.compile(r"\s+")


def _is_abbreviation(text: str, dot_index: int) -> bool:
    """``text[dot_index]`` là dấu chấm; True nếu từ đứng trước là viết tắt."""
    start = dot_index
    while start > 0 and not text[start - 1].isspace() and text[start - 1] not in _CLOSERS + "(\"'“‘":
        start -= 1
    word = text[start:dot_index]
    if not word:
        return False
    if len(word) == 1 and word.isalpha() and word.isupper():
        return True  # chữ cái viết tắt: "J. K. Rowling"
    return word.lower() in _ABBREVIATIONS


def _join(buffer: str, piece: str) -> str:
    if not buffer:
        return piece
    # Không chèn khoảng trắng giữa hai chữ CJK (tiếng Trung/Nhật không dùng khoảng trắng)
    if _CJK_RE.match(buffer[-1]) and _CJK_RE.match(piece[0]):
        return buffer + piece
    return f"{buffer} {piece}"


def _cut(buffer: str) -> tuple[list[str], str]:
    """Tách các câu đã hoàn chỉnh khỏi ``buffer``; trả về (các câu, phần còn dở).

    Dấu câu nằm ở cuối buffer chưa được quyết định vì chưa biết chữ tiếp theo (segment sau).
    """
    sentences = []
    pos = 0
    for m in _END_RE.finditer(buffer):
        mark = m.group(0)
        if mark[0] in "。！？":
            pass
        else:
            rest = buffer[m.end():].lstrip()
            if not rest:
                continue  # chờ segment sau
            if rest[0].islower():
                continue  # "really... really long", "approx. five": câu chưa hết
            if mark[0] == "." and len(mark.rstrip(_CLOSERS)) == 1 and _is_abbreviation(buffer, m.start()):
                continue
        sentence = buffer[pos:m.end()].strip()
        if sentence:
            sentences.append(sentence)
        pos = m.end()
    return sentences, buffer[pos:].strip()


def split_sentences(segments: list[dict], max_chars: int = DEFAULT_MAX_CHARS) -> list[str]:
    sentences: list[str] = []
    buffer = ""
    for seg in segments:
        piece = _SPACES_RE.sub(" ", str(seg.get("text") or "")).strip()
        if not piece:
            continue
        done, buffer = _cut(_join(buffer, piece))
        sentences.extend(done)
        if max_chars and len(buffer) >= max_chars:
            # Không có dấu câu: ngắt ở ranh giới segment để tránh một dòng dài vô tận
            sentences.append(buffer)
            buffer = ""
    if buffer:
        sentences.append(buffer)
    return sentences
