"""Build multi-resolution Windows .ico and web/icon.png from assets/icon_master.png.

Preserves pre-built assets/icon.ico & web/icon.png when Pillow is not installed (e.g. clean CI),
and regenerates them automatically whenever assets/icon_master.png is updated with Pillow available.
"""

from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def _build_from_master(master_path: Path, ico_path: Path, web_png: Path) -> bool:
    try:
        from PIL import Image
    except ImportError:
        return False

    master = Image.open(master_path).convert("RGBA")
    web_png.parent.mkdir(parents=True, exist_ok=True)
    master.resize((256, 256), Image.Resampling.LANCZOS).save(web_png, "PNG", optimize=True)

    frames: list[bytes] = []
    for s in ICO_SIZES:
        buf = io.BytesIO()
        master.resize((s, s), Image.Resampling.LANCZOS).save(buf, "PNG", optimize=True)
        frames.append(buf.getvalue())

    header = struct.pack("<HHH", 0, 1, len(ICO_SIZES))
    offset = 6 + 16 * len(ICO_SIZES)
    entries = bytearray()
    for s, data in zip(ICO_SIZES, frames):
        dim = 0 if s >= 256 else s
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)

    ico_path.parent.mkdir(parents=True, exist_ok=True)
    ico_path.write_bytes(header + bytes(entries) + b"".join(frames))
    return True


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    master = root / "assets" / "icon_master.png"
    ico = root / "assets" / "icon.ico"
    web_png = root / "web" / "icon.png"
    force = "--force" in sys.argv

    if master.exists():
        needs_rebuild = (
            force
            or not ico.exists()
            or not web_png.exists()
            or master.stat().st_mtime > ico.stat().st_mtime
        )
        if needs_rebuild and _build_from_master(master, ico, web_png):
            print(f"Built {ico} ({ico.stat().st_size} bytes) & {web_png} ({web_png.stat().st_size} bytes) from {master.name}")
            return
        if ico.exists() and web_png.exists():
            print(f"Using prebuilt {ico} ({ico.stat().st_size} bytes) & {web_png} ({web_png.stat().st_size} bytes)")
            return

    raise SystemExit("Missing assets/icon_master.png and assets/icon.ico")


if __name__ == "__main__":
    main()
