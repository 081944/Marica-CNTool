"""Export editable PNGs from Marica's on-disc LHA/LZ5 image resources.

Everything is read from ``unpacked/japan/`` only: no emulator, no VRAM dump.
Layout rows in ``analysis/image-layout.csv`` say where the pixel array lives
inside a decompressed resource and where its BGR555 palette lives on disc.

Usage::

    python tools/extract-images.py --layout analysis/image-layout.csv \
        --disc-root unpacked/japan --out work/images/exported
    python tools/extract-images.py --batch --disc-root unpacked/japan \
        --out work/images/batch --limit 40
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from tools.lha_codec import bgr555_palette, decompress, find_entry, parse_entries


def export_row(row: dict, disc_root: Path, out_dir: Path) -> dict:
    rel = row["file"]
    data = (disc_root / rel).read_bytes()
    offset = int(row["entry_offset"], 0) if row.get("entry_offset") else None
    entry = find_entry(data, row["entry_name"], offset)
    raw = decompress(data, entry)
    width = int(row["width"])
    height = int(row["height"])
    pixel_offset = int(row["pixel_offset"], 0)
    size = width * height
    pixels = raw[pixel_offset:pixel_offset + size]
    if len(pixels) != size:
        raise ValueError("pixel array truncated: %d/%d" % (len(pixels), size))

    stem = "%s_%s" % (Path(rel).stem, Path(entry.name).stem)
    out_dir.mkdir(parents=True, exist_ok=True)

    pal_rel = row.get("palette_file") or rel
    pal_data = (disc_root / pal_rel).read_bytes()
    pal_offset = int(row.get("palette_offset", "0"), 0)
    palette = bgr555_palette(pal_data[pal_offset:], 256)

    indexed = Image.frombytes("P", (width, height), pixels)
    flat = [c for rgb in palette for c in rgb]
    indexed.putpalette(flat)
    indexed_path = out_dir / (stem + "-indexed.png")
    indexed.save(indexed_path)

    rgb_path = out_dir / (stem + ".png")
    indexed.convert("RGB").save(rgb_path)
    (out_dir / (stem + ".pal")).write_bytes(pal_data[pal_offset:pal_offset + 512])

    return {
        "file": rel, "entry": entry.name, "entry_offset": hex(entry.offset),
        "uncompressed_size": entry.uncompressed_size,
        "pixel_offset": hex(pixel_offset), "size": "%dx%d" % (width, height),
        "rgb_png": str(rgb_path), "indexed_png": str(indexed_path),
    }


def batch_export(disc_root: Path, out_dir: Path, limit: int) -> list[dict]:
    """Export every resource whose decompressed size is exactly a common
    Saturn 8bpp frame size, as a grayscale index image (no palette known)."""
    sizes = {76800: (320, 240), 71680: (320, 224), 65536: (256, 256),
             131072: (512, 256), 61440: (320, 192), 32768: (256, 128)}
    rows = []
    for p in sorted(disc_root.rglob("*")):
        if not p.is_file():
            continue
        data = p.read_bytes()
        for e in parse_entries(data, strict=True):
            if e.uncompressed_size not in sizes:
                continue
            if not e.name.upper().endswith((".CSB", ".CS", ".P1", ".PT")):
                continue
            w, h = sizes[e.uncompressed_size]
            try:
                raw = decompress(data, e)
            except Exception:
                continue
            stem = "%s_%s" % (p.stem, Path(e.name).stem)
            rel = "%s.png" % stem
            Image.frombytes("L", (w, h), raw[:w * h]).save(out_dir / rel)
            rows.append({"file": str(p.relative_to(disc_root)), "entry": e.name,
                         "entry_offset": hex(e.offset), "size": "%dx%d" % (w, h),
                         "png": str(out_dir / rel)})
            if len(rows) >= limit:
                return rows
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", type=Path)
    ap.add_argument("--batch", action="store_true")
    ap.add_argument("--disc-root", type=Path, default=Path("unpacked/japan"))
    ap.add_argument("--out", type=Path, default=Path("work/images/exported"))
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--summary", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    if args.batch:
        results = batch_export(args.disc_root, args.out, args.limit)
    else:
        if not args.layout:
            ap.error("--layout is required unless --batch is used")
        with args.layout.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                results.append(export_row(row, args.disc_root, args.out))
    for r in results:
        print(r)
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        with args.summary.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(results[0]))
            w.writeheader()
            w.writerows(results)
    print("exported", len(results), "images ->", args.out)


if __name__ == "__main__":
    main()
