"""Repack an edited PNG into Marica's on-disc LHA/LZ5 resource.

The whole resource is decoded, the pixel window is replaced, and the resource
is re-compressed into the *same* LHA slot.  File length and every byte outside
the slot are preserved, so no on-disc offset moves.

Usage::

    python tools/repack-images.py --layout analysis/image-layout.csv \
        --png work/images/exported/TITLE_TITL_WK_DT.png \
        --disc-root unpacked/japan --out work/images/repacked/TITLE.BIN
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from tools.lha_codec import bgr555_palette, decompress, find_entry, rebuild


def png_to_indexes(png: Path, width: int, height: int,
                   palette: list[tuple[int, int, int]]) -> bytes:
    im = Image.open(png)
    if im.size != (width, height):
        raise ValueError("PNG is %s, expected %dx%d" % (im.size, width, height))
    if im.mode == "P":
        return im.tobytes()
    # Quantize an RGB edit back onto the original 256-colour palette.
    pal_img = Image.new("P", (1, 1))
    pal_img.putpalette([c for rgb in palette for c in rgb])
    quant = im.convert("RGB").quantize(palette=pal_img, dither=Image.Dither.NONE)
    return quant.tobytes()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", type=Path, required=True)
    ap.add_argument("--png", type=Path, required=True)
    ap.add_argument("--disc-root", type=Path, default=Path("unpacked/japan"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--row", type=int, default=0)
    args = ap.parse_args()

    with args.layout.open(encoding="utf-8-sig", newline="") as f:
        row = list(csv.DictReader(f))[args.row]

    rel = row["file"]
    original = (args.disc_root / rel).read_bytes()
    offset = int(row["entry_offset"], 0) if row.get("entry_offset") else None
    entry = find_entry(original, row["entry_name"], offset)

    width, height = int(row["width"]), int(row["height"])
    pixel_offset = int(row["pixel_offset"], 0)
    size = width * height

    pal_rel = row.get("palette_file") or rel
    pal_data = (args.disc_root / pal_rel).read_bytes()
    pal_offset = int(row.get("palette_offset", "0"), 0)
    palette = bgr555_palette(pal_data[pal_offset:], 256)

    pixels = png_to_indexes(args.png, width, height, palette)
    assert len(pixels) == size

    old_raw = decompress(original, entry)
    new_raw = old_raw[:pixel_offset] + pixels + old_raw[pixel_offset + size:]
    patched = rebuild(original, entry, new_raw)

    # ---- verification -------------------------------------------------
    check_entry = find_entry(patched, entry.name, entry.offset)
    roundtrip = decompress(patched, check_entry)
    changed_outside = sum(
        1 for i, (a, b) in enumerate(zip(original, patched))
        if a != b and not (entry.payload_offset <= i < entry.end_offset))
    print("source            :", rel, entry.name, "@", hex(entry.offset))
    print("file size         : %d -> %d (%s)" %
          (len(original), len(patched), "unchanged" if len(original) == len(patched) else "CHANGED"))
    print("bytes outside slot:", changed_outside, "(must be 0)")
    print("LZ5 payload       : %d -> %d bytes slot" %
          (entry.compressed_size, entry.compressed_size))
    print("pixel window      :", "identical" if roundtrip[pixel_offset:pixel_offset + size] == pixels else "MISMATCH")
    print("other decoded data:", "identical" if
          (roundtrip[:pixel_offset] == old_raw[:pixel_offset] and
           roundtrip[pixel_offset + size:] == old_raw[pixel_offset + size:]) else "MISMATCH")

    ok = (len(original) == len(patched) and changed_outside == 0
          and roundtrip[pixel_offset:pixel_offset + size] == pixels
          and roundtrip[:pixel_offset] == old_raw[:pixel_offset]
          and roundtrip[pixel_offset + size:] == old_raw[pixel_offset + size:])
    if not ok:
        raise SystemExit("verification FAILED - not writing output")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(patched)
    print("verification      : PASS ->", args.out)


if __name__ == "__main__":
    main()
