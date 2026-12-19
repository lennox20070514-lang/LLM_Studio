"""Generate minimalist Claude-terracotta PNG-encoded Windows .ico without extra dependencies."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _render_icon_png(size: int) -> bytes:
    # Warm alabaster rounded square (#FAF9F5) + subtle border + terracotta emblem (#D97757)
    bg = (250, 249, 245, 255)
    soft = (244, 232, 224, 255)
    accent = (217, 119, 87, 255)
    border = (217, 119, 87, 75)

    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    r_pad = size * 0.06
    half = size / 2.0 - r_pad
    corner = size * 0.22

    rows = bytearray()
    for y in range(size):
        rows.append(0)  # PNG filter type 0
        for x in range(size):
            # Signed distance to rounded rect
            dx = abs(x - cx) - (half - corner)
            dy = abs(y - cy) - (half - corner)
            sd_rect = math.hypot(max(dx, 0.0), max(dy, 0.0)) + min(max(dx, dy), 0.0) - corner

            if sd_rect > 0.8:
                rows.extend((0, 0, 0, 0))
                continue

            # Inside rounded tile
            alpha_edge = max(0.0, min(1.0, 0.5 - sd_rect))
            col = list(soft if sd_rect < -size * 0.04 else bg)

            # Subtle border
            if -size * 0.04 <= sd_rect <= 0.0:
                t = 0.28
                col[0] = int(col[0] * (1 - t) + accent[0] * t)
                col[1] = int(col[1] * (1 - t) + accent[1] * t)
                col[2] = int(col[2] * (1 - t) + accent[2] * t)

            # Emblem: outer ring + inner dot + 4 cardinal ticks
            dist = math.hypot(x - cx, y - cy)
            ring_r = size * 0.29
            ring_w = max(1.3, size * 0.045)
            dot_r = size * 0.11
            tick_w = max(1.2, size * 0.04)

            on_ring = abs(dist - ring_r) <= ring_w * 0.65
            on_dot = dist <= dot_r
            on_vtick = abs(x - cx) <= tick_w * 0.6 and (size * 0.17 <= abs(y - cy) <= size * 0.31)
            on_htick = abs(y - cy) <= tick_w * 0.6 and (size * 0.17 <= abs(x - cx) <= size * 0.31)

            if on_ring or on_dot or on_vtick or on_htick:
                col = list(accent)

            col[3] = int(255 * alpha_edge)
            rows.extend(col)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def build_ico(out_path: Path) -> None:
    sizes = [16, 32, 48, 64, 128, 256]
    pngs = [_render_icon_png(s) for s in sizes]
    out_path.parent.mkdir(parents=True, exist_ok=True)

    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + 16 * len(sizes)
    entries = bytearray()
    for s, data in zip(sizes, pngs):
        dim = 0 if s >= 256 else s
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)

    out_path.write_bytes(header + bytes(entries) + b"".join(pngs))


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    ico = root / "assets" / "icon.ico"
    build_ico(ico)
    png_out = root / "web" / "icon.png"
    png_out.write_bytes(_render_icon_png(256))
    print(f"Generated {ico} ({ico.stat().st_size} bytes) and {png_out} ({png_out.stat().st_size} bytes)")
