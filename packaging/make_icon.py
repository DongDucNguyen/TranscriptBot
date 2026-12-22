"""Vẽ icon ứng dụng (PNG 1024px + ICO nhiều kích thước) bằng Python thuần, không cần Pillow.

Chạy: python packaging/make_icon.py  -> packaging/icon.png, packaging/icon.ico
Hình: ô vuông bo góc màu chàm, nút play trắng và ba dòng chữ (transcript).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
BG = (57, 73, 171)
FG = (255, 255, 255)


def _coverage(x: float, y: float) -> tuple[float, tuple]:
    """Trả về (alpha, màu) tại điểm (x, y) trong hệ tọa độ 0..1."""
    # Ô vuông bo góc
    m, r = 0.06, 0.2
    cx = min(max(x, m + r), 1 - m - r)
    cy = min(max(y, m + r), 1 - m - r)
    if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
        return 0.0, BG
    # Nút play (tam giác) ở nửa trên
    ax, ay, bx, by, px = 0.40, 0.18, 0.40, 0.50, 0.66
    if ax <= x <= px:
        half = (by - ay) / 2 * (1 - (x - ax) / (px - ax))
        if abs(y - (ay + by) / 2) <= half:
            return 1.0, FG
    # Ba dòng chữ ở nửa dưới
    for top, right in ((0.60, 0.78), (0.70, 0.70), (0.80, 0.60)):
        if 0.22 <= x <= right and top <= y <= top + 0.055:
            return 1.0, FG
    return 1.0, BG


def render(size: int, samples: int = 3) -> bytes:
    """RGBA thô, khử răng cưa bằng siêu lấy mẫu."""
    rows = bytearray()
    n = samples * samples
    for j in range(size):
        rows.append(0)  # PNG filter: none
        for i in range(size):
            a = rr = gg = bb = 0.0
            for sj in range(samples):
                for si in range(samples):
                    cov, col = _coverage((i + (si + 0.5) / samples) / size, (j + (sj + 0.5) / samples) / size)
                    a += cov
                    rr += col[0] * cov
                    gg += col[1] * cov
                    bb += col[2] * cov
            if a:
                rows += bytes((round(rr / a), round(gg / a), round(bb / a), round(255 * a / n)))
            else:
                rows += b"\0\0\0\0"
    return bytes(rows)


def png(size: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(render(size), 9)) \
        + chunk(b"IEND", b"")


def ico(sizes=(16, 24, 32, 48, 64, 128, 256)) -> bytes:
    images = [png(s) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for s, data in zip(sizes, images):
        out += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(images)


if __name__ == "__main__":
    (HERE / "icon.png").write_bytes(png(1024))
    (HERE / "icon.ico").write_bytes(ico())
    print("Wrote", HERE / "icon.png", "and", HERE / "icon.ico")
