"""Export every confirmed picture to ``work/imageori`` following the project spec.

The spec (``docs/image-export-spec.md``) fixes three things this tool obeys:

* directory shape    ``work/imageori/<category>/<relative source path>/<entry>.*``
* file set per image ``<entry>.png`` (RGB preview), ``<entry>-indexed.png``
                     (P-mode, writeback source) and ``<entry>.palette.csv``
* manifest           ``work/imageori/manifests/image-manifest.csv``

Only bytes from ``unpacked/japan`` are read: the picture is the decompressed
LHA payload, the colours are the 512-byte BGR555 block recorded by the scan.

Usage::

    python tools/export-images.py                     # export every scanned image
    python tools/export-images.py --limit 20           # smoke test
    python tools/export-images.py --layout analysis/image-layout.csv --only-layout
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from tools import image_scan
from tools.lha_codec import decompress, find_entry, parse_entries

MANIFEST_FIELDS = [
    "Category", "File", "Entry", "EntryOffset", "Method", "CompressedSize",
    "UncompressedSize", "Width", "Height", "BitsPerPixel", "PixelOffset",
    "PixelBytes", "PaletteFile", "PaletteOffset", "PaletteConfidence",
    "PaletteScore", "IndexedSha256", "DecodedSha256", "Png", "IndexedPng",
    "PaletteCsv", "Source",
]


def category_for(rel: str) -> str:
    upper = rel.upper()
    if upper.startswith("TITLE"):
        return "title"
    if upper.startswith("LAST"):
        return "cinema"
    if "/FACE/" in upper or "FACE" in upper:
        return "face"
    if "HAI" in upper or "_BG" in upper or "BBG" in upper:
        return "background"
    return "scene"


def palette_rgb(data: bytes, offset: int) -> list[tuple[int, int, int]]:
    if offset is None or offset < 0 or offset + image_scan.PALETTE_BYTES > len(data):
        return [(i * 255 // 255, i, i) for i in range(256)]
    words = image_scan.bgr555_words(data[offset:offset + image_scan.PALETTE_BYTES])
    return [image_scan.word_to_rgb(word) for word in words]


def read_overrides(path: Path) -> dict[tuple[str, str], tuple[str, int]]:
    if not path.is_file():
        return {}
    out: dict[tuple[str, str], tuple[str, int]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("palette_offset"):
                out[(row["file"], row["entry_name"])] = (
                    row.get("palette_file") or row["file"],
                    int(row["palette_offset"], 0))
    return out


def export_one(row: dict, disc_root: Path, out_root: Path, override) -> dict:
    rel = row["file"]
    data = (disc_root / rel).read_bytes()
    offset = int(row["entry_offset"], 0)
    entry = find_entry(data, row["entry_name"], offset)
    raw = decompress(data, entry)
    width, height = int(row["width"]), int(row["height"])
    pixel_offset = int(str(row.get("pixel_offset") or "0"), 0)
    bpp = int(row.get("bpp") or 8)
    size = width * height
    stored = size if bpp == 8 else (size + 1) // 2
    if pixel_offset + stored > len(raw):
        raise ValueError("pixel window exceeds payload: %s %s" % (rel, entry.name))
    packed = raw[pixel_offset:pixel_offset + stored]
    if bpp == 8:
        pixels = packed
    else:
        # Saturn 4bpp: high nibble is the left pixel.
        pixels = bytearray(size)
        for i, value in enumerate(packed):
            pixels[2 * i] = value >> 4
            if 2 * i + 1 < size:
                pixels[2 * i + 1] = value & 0x0F
        pixels = bytes(pixels)

    pal_rel = row["file"]
    pal_offset = int(row["palette_offset"], 0) if row.get("palette_offset") else -1
    confidence = row.get("palette_confidence") or "missing"
    if override:
        pal_rel, pal_offset = override
        confidence = "override"
    pal_data = data if pal_rel == rel else (disc_root / pal_rel).read_bytes()
    palette = palette_rgb(pal_data, pal_offset)
    if rel == 'LAST/O01.D' and entry.name in {'OP_02.CSB','OP_08.CSB','OP_15.CSB','OP_22.CSB','OP_29.CSB'}:
        # These screens use a dynamic grayscale CRAM bank. Nearby palettes
        # scored by the generic scanner are from unrelated scenes. Keep the
        # indices exact and label this display ramp as an approximation.
        palette = [((max(0,64-i)*4,)*3 if i<65 else (255,255,255)) for i in range(256)]
        palette[0] = palette[1] = palette[255] = (255,255,255)
        pal_rel, pal_offset, confidence = '', -1, 'reference-preview-approximate'

    # A multi-picture container exports several windows from one entry, so an
    # explicit layout row may name its own stem.
    stem = row.get("label") or Path(entry.name).stem
    # Keep the source file name (extension included) as the leaf directory so a
    # bare stem such as ``B0102`` cannot collide between containers.
    target = out_root / category_for(rel) / Path(rel).parent / Path(rel).name
    target.mkdir(parents=True, exist_ok=True)

    indexed = Image.frombytes("P", (width, height), pixels)
    flat: list[int] = []
    for colour in palette:
        flat.extend(colour)
    indexed.putpalette(flat)
    indexed_path = target / (stem + "-indexed.png")
    indexed.save(indexed_path, optimize=False)

    rgb_path = target / (stem + ".png")
    indexed.convert("RGB").save(rgb_path)

    palette_path = target / (stem + ".palette.csv")
    with palette_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["index", "bgr555", "r", "g", "b", "used"])
        used = set(pixels)
        for index, colour in enumerate(palette):
            word = 0
            if confidence == 'reference-preview-approximate':
                word = (colour[0]//8) | (colour[1]//8)<<5 | (colour[2]//8)<<10
            if pal_offset >= 0 and pal_offset + 2 * index + 2 <= len(pal_data):
                word = (pal_data[pal_offset + 2 * index] << 8) | pal_data[pal_offset + 2 * index + 1]
            writer.writerow([index, "0x%04X" % word, colour[0], colour[1], colour[2],
                             int(index in used)])

    return {
        "Category": category_for(rel),
        "File": rel,
        "Entry": entry.name,
        "EntryOffset": "0x%X" % entry.offset,
        "Method": entry.method,
        "CompressedSize": entry.compressed_size,
        "UncompressedSize": entry.uncompressed_size,
        "Width": width,
        "Height": height,
        "BitsPerPixel": row.get("bpp") or 8,
        "PixelOffset": "0x%X" % pixel_offset,
        "PixelBytes": size,
        "PaletteFile": pal_rel,
        "PaletteOffset": "0x%X" % pal_offset if pal_offset >= 0 else "",
        "PaletteConfidence": confidence,
        "PaletteScore": row.get("palette_score") or "",
        "IndexedSha256": hashlib.sha256(pixels).hexdigest().upper(),
        "DecodedSha256": row.get("decoded_sha256") or hashlib.sha256(raw).hexdigest().upper(),
        "Png": rgb_path.as_posix(),
        "IndexedPng": indexed_path.as_posix(),
        "PaletteCsv": palette_path.as_posix(),
        "Source": row.get("source") or "scan",
    }


def export_layout_row(row: dict) -> dict:
    """Turn an explicit layout row into the scan-row shape ``export_one`` wants."""
    return {
        "file": row["file"],
        "entry_name": row["entry_name"],
        "entry_offset": row["entry_offset"],
        "width": row["width"],
        "height": row["height"],
        "pixel_offset": row.get("pixel_offset") or "0",
        "bpp": row.get("bpp") or "8",
        "palette_offset": row.get("palette_offset") or "",
        "palette_confidence": "layout",
        "decoded_sha256": "",
        "palette_score": "",
        "label": row.get("label") or "",
        "source": "layout",
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--disc-root", type=Path, default=Path("unpacked/japan"))
    ap.add_argument("--scan", type=Path, default=Path("analysis/image-scan.csv"))
    ap.add_argument("--layout", type=Path, action="append",
                    help="extra explicit layout rows (verified pictures); repeatable")
    ap.add_argument("--overrides", type=Path, default=Path("analysis/palette-overrides.csv"))
    ap.add_argument("--out", type=Path, default=Path("work/imageori"))
    ap.add_argument("--manifest", type=Path, default=Path("work/imageori/manifests/image-manifest.csv"))
    ap.add_argument("--report", type=Path, default=Path("analysis/image-export.csv"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--all-images", action="store_true",
                    help="export the full research set instead of the localization selection")
    ap.add_argument("--include-suspect", action="store_true",
                    help="also export rows the scan marked suspect (wrong depth / not pixels)")
    ap.add_argument("--include-missing-palette", action="store_true",
                    help="export pictures whose palette could not be located (grayscale)")
    ap.add_argument("--only-layout", action="store_true",
                    help="export nothing but the explicit --layout rows, merging them into "
                         "the existing manifest instead of rewriting it")
    args = ap.parse_args()

    # Freeze the reviewed windows so routine exports do not repopulate the
    # translation workspace with portraits, backgrounds and scan experiments.
    curated = not args.all_images and not args.layout and not args.only_layout
    if curated:
        selection = Path(__file__).resolve().parents[1] / "analysis/localization-images.csv"
        with selection.open(encoding="utf-8-sig", newline="") as handle:
            selected = list(csv.DictReader(handle))

    overrides = read_overrides(args.overrides)
    layout_rows: list[dict] = []
    for layout_path in (args.layout or []):
        if not layout_path.is_file():
            continue
        with layout_path.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("palette_file") and row["palette_file"] != row["file"]:
                    overrides[(row["file"], row["entry_name"])] = (
                        row["palette_file"], int(row.get("palette_offset") or "0", 0))
                layout_rows.append(export_layout_row(row))
    # An explicit layout row wins over the scan row for the same entry: it was
    # placed by the palette-right-in-front rule that the scan cannot express.
    layout_keys = {(row["file"], row["entry_name"]) for row in layout_rows}

    rows: list[dict] = []
    if curated:
        for item in selected:
            rows.append({
                "file": item["File"], "entry_name": item["Entry"],
                "entry_offset": item["EntryOffset"], "width": item["Width"],
                "height": item["Height"], "bpp": item["BitsPerPixel"],
                "pixel_offset": item["PixelOffset"], "label": Path(item["Png"]).stem,
                "palette_offset": item["PaletteOffset"],
                "palette_confidence": item["PaletteConfidence"],
                "palette_score": item["PaletteScore"], "source": item["Source"],
            })
            overrides[(item["File"], item["Entry"])] = (
                item["PaletteFile"], int(item["PaletteOffset"], 0))
    elif not args.only_layout:
        with args.scan.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not row["kind"].startswith("image-"):
                    continue
                if (row["file"], row["entry_name"]) in layout_keys:
                    continue
                quality = row.get("quality") or ""
                if quality == "suspect" and not args.include_suspect:
                    continue
                if row["palette_confidence"] == "missing" and not args.include_missing_palette:
                    continue
                rows.append(row)
    rows.extend(layout_rows)

    results: list[dict] = []
    for index, row in enumerate(rows, 1):
        if args.limit and index > args.limit:
            break
        override = overrides.get((row["file"], row["entry_name"]))
        try:
            results.append(export_one(row, args.disc_root, args.out, override))
        except Exception as exc:  # keep going, report the failure
            results.append({"Category": "", "File": row["file"], "Entry": row["entry_name"],
                            "PaletteConfidence": "error", "Png": "", "IndexedPng": "",
                            "PaletteCsv": "", "Source": "error: %r" % exc})
        if index % 25 == 0:
            print("exported %d/%d" % (index, min(len(rows), args.limit or len(rows))), flush=True)

    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    merged = results
    if args.only_layout and args.manifest.is_file():
        with args.manifest.open(encoding="utf-8-sig", newline="") as handle:
            key = lambda r: (r["File"], r["Entry"], r.get("PixelOffset", ""))  # noqa: E731
            fresh = {key(r) for r in results}
            keep = [old for old in csv.DictReader(handle) if key(old) not in fresh]
        merged = keep + results
        merged.sort(key=lambda r: (r["Category"], r["File"], r["Entry"]))
    with args.manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(merged)
    report = args.report if not args.only_layout else args.report.with_name(args.report.stem + "-layout.csv")
    with report.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["Category", "File", "Entry", "Width", "Height",
                                                    "PaletteOffset", "PaletteConfidence",
                                                    "Png", "IndexedPng", "PaletteCsv", "Source"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(results)
    ok = sum(1 for r in results if r.get("IndexedPng"))
    print("exported %d/%d pictures -> %s" % (ok, len(results), args.out))
    print("manifest ->", args.manifest)


if __name__ == "__main__":
    main()
