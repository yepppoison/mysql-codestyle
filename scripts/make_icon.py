"""Generate the shared launcher and web icon without third-party packages.

Usage: python scripts/make_icon.py
The icon holds PNG images 16, 24, 32, 48, 64, 128 and 256 px (supported since Windows Vista).
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = (ROOT / "launcher" / "app.ico", ROOT / "web" / "public" / "app.ico")
SIZES = [16, 24, 32, 48, 64, 128, 256]

BG = (37, 99, 235)        # blue
BG_DARK = (29, 78, 216)
DB = (248, 250, 252)      # almost white
DB_LINE = (147, 197, 253)  # light blue
OK = (22, 163, 74)        # green
WHITE = (255, 255, 255)


def _in_round_rect(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def _in_ellipse(x, y, cx, cy, rx, ry):
    return ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _colour(x, y):
    """Colour of a point in unit coordinates (painter's order), None = transparent."""
    c = None
    if _in_round_rect(x, y, 0.03, 0.03, 0.97, 0.97, 0.2):
        c = tuple(round(a + (b - a) * y) for a, b in zip(BG, BG_DARK))  # vertical gradient
    # database cylinder
    cx, rx, ry, top, bottom = 0.44, 0.24, 0.075, 0.24, 0.72
    if (cx - rx <= x <= cx + rx and top <= y <= bottom) or _in_ellipse(x, y, cx, bottom, rx, ry):
        c = DB
        for ly in (0.40, 0.56):  # disk separators: lower half of an ellipse
            d = ((x - cx) / rx) ** 2 + ((y - ly) / ry) ** 2
            if y >= ly and abs(math.sqrt(d) - 1) < 0.09:
                c = DB_LINE
    if _in_ellipse(x, y, cx, top, rx, ry):
        c = DB_LINE if _in_ellipse(x, y, cx, top, rx * 0.86, ry * 0.7) else DB
    # check badge
    bx, by, br = 0.71, 0.71, 0.21
    d = math.hypot(x - bx, y - by)
    if d <= br:
        c = WHITE if d > br - 0.035 else OK
        if min(_seg_dist(x, y, 0.615, 0.715, 0.685, 0.785), _seg_dist(x, y, 0.685, 0.785, 0.805, 0.645)) < 0.03:
            c = WHITE
    return c


def render(size: int, ss: int = 4) -> bytes:
    rows = []
    n = ss * ss
    for py in range(size):
        row = bytearray([0])  # PNG filter: none
        for px in range(size):
            r = g = b = a = 0
            for sy in range(ss):
                for sx in range(ss):
                    col = _colour((px + (sx + 0.5) / ss) / size, (py + (sy + 0.5) / ss) / size)
                    if col:
                        r += col[0]
                        g += col[1]
                        b += col[2]
                        a += 1
            if a:
                row += bytes((r // a, g // a, b // a, 255 * a // n))
            else:
                row += b"\0\0\0\0"
        rows.append(bytes(row))
    return _png(size, b"".join(rows))


def _png(size: int, raw: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    images = [render(s) for s in SIZES]
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = b""
    for s, img in zip(SIZES, images):
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(img), offset)
        offset += len(img)
    icon = head + entries + b"".join(images)
    for out in OUTPUTS:
        out.write_bytes(icon)
        print(f"OK: {out} ({len(icon)} bytes)")


if __name__ == "__main__":
    main()
