"""Write edited PNGs back into the disc modules, following the export spec.

Input  ``work/imageori/manifests/image-manifest.csv`` tells us, for every
       exported picture, the container file, the LHA entry, the pixel window
       inside the decompressed payload and the palette.
Input  ``work/imageedit/`` mirrors ``work/imageori/``: a PNG placed at the same
       relative path replaces that picture.
Output ``work/build/japan/<same relative path>`` holds patched modules; the
       source tree under ``unpacked/japan`` is never touched.

Writeback rules (see ``docs/image-export-spec.md``):

* the edited image must keep the original width and height;
* every pixel is mapped to a palette index - exact colour match first, nearest
  colour otherwise - so drawing with any colour is allowed;
* the re-compressed ``-lz5-`` stream must fit the original slot, otherwise the
  picture is reported and skipped (a growing stream would move every downstream
  offset);
* after patching, the entry is re-parsed, re-decompressed and compared byte for
  byte, and the module outside the entry slot must be identical.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

from tools.lha_codec import decompress, find_entry, rebuild_with_size, unchanged_outside_entry

REPORT_FIELDS = ["File", "Entry", "Width", "Height", "ExactPixels", "SnappedPixels",
                 "MaxColourDistance", "SlotBytes", "PackedBytes", "SlotFree",
                 "Fits", "Verified", "Output", "Note"]


def load_manifest(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def palette_from_csv(path: Path) -> list[tuple[int, int, int]]:
    palette: list[tuple[int, int, int]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            palette.append((int(row["r"]), int(row["g"]), int(row["b"])))
    if len(palette) != 256:
        raise ValueError("palette csv must hold 256 entries, got %d" % len(palette))
    return palette


def build_lookup(palette: list[tuple[int, int, int]]) -> dict[tuple[int, int, int], int]:
    lookup: dict[tuple[int, int, int], int] = {}
    for index, colour in enumerate(palette):
        lookup.setdefault(colour, index)
    return lookup


def nearest(palette: list[tuple[int, int, int]], colour: tuple[int, int, int]) -> int:
    best_index = 0
    best = 1 << 30
    r, g, b = colour
    for index, (pr, pg, pb) in enumerate(palette):
        distance = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if distance < best:
            best = distance
            best_index = index
    return best_index


def quantise(image: Image.Image, palette: list[tuple[int, int, int]]) -> tuple[bytes, dict]:
    """Map an edited picture back to palette indices."""
    rgba = image.convert("RGBA")
    width, height = rgba.size
    lookup = build_lookup(palette)
    cache: dict[tuple[int, int, int], tuple[int, int]] = {}
    exact = snapped = 0
    worst = 0
    out = bytearray(width * height)
    data = rgba.tobytes()
    for i in range(width * height):
        r, g, b, a = data[4 * i], data[4 * i + 1], data[4 * i + 2], data[4 * i + 3]
        if a == 0:
            key = (0, 0, 0)
        else:
            key = (r, g, b)
        hit = cache.get(key)
        if hit is None:
            index = lookup.get(key)
            if index is None:
                index = nearest(palette, key)
                distance = sum(abs(a1 - b1) for a1, b1 in zip(key, palette[index]))
                hit = (index, distance)
            else:
                hit = (index, 0)
            cache[key] = hit
        index, distance = hit
        if distance == 0:
            exact += 1
        else:
            snapped += 1
            worst = max(worst, distance)
        out[i] = index
    return bytes(out), {"exact": exact, "snapped": snapped, "worst": worst}


def verify_patch(original: bytes, patched: bytes, entry_offset: int, entry_name: str,
                 expected: bytes, window: tuple[int, int]) -> tuple[bool, str]:
    if len(original) != len(patched):
        return False, "module size changed (%d -> %d)" % (len(original), len(patched))
    entry = find_entry(original, entry_name, entry_offset)
    patched_entry = find_entry(patched, entry_name, entry_offset)
    # Everything outside the compressed payload must be identical.
    if not unchanged_outside_entry(original, patched, entry):
        return False, "bytes outside payload and CRC/checksum changed"
    if original[entry.end_offset:] != patched[entry.end_offset:]:
        return False, "trailing bytes changed"
    raw = decompress(patched, patched_entry)
    start, size = window
    if raw[start:start + size] != expected:
        return False, "decompressed pixels differ from the edited image"
    original_raw = decompress(original, entry)
    if len(raw) != len(original_raw):
        return False, "decompressed size changed"
    if raw[:start] != original_raw[:start] or raw[start + size:] != original_raw[start + size:]:
        return False, "bytes outside the pixel window changed"
    return True, "ok"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=Path("work/imageori/manifests/image-manifest.csv"))
    ap.add_argument("--imageori", type=Path, default=Path("work/imageori"))
    ap.add_argument("--imageedit", type=Path, default=Path("work/imageedit"))
    ap.add_argument("--disc-root", type=Path, default=Path("unpacked/japan"))
    ap.add_argument("--out-root", type=Path, default=Path("work/build/japan"))
    ap.add_argument("--report", type=Path, default=Path("analysis/image-import.csv"))
    ap.add_argument("--only", type=Path, help="patch only pictures whose source PNG matches this path")
    ap.add_argument("--stage", type=Path,
                    help="copy one imageori PNG (relative path) into imageedit for editing")
    args = ap.parse_args()

    if args.stage:
        source = args.imageori / args.stage
        target = args.imageedit / args.stage
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
        print("staged %s -> %s" % (source, target))
        return

    rows = load_manifest(args.manifest)
    reports: list[dict] = []
    modules: dict[str, bytes] = {}
    patched_modules: dict[str, bytes] = {}
    touched: set[str] = set()

    for row in rows:
        if not row.get("Png"):
            continue
        png_path = Path(row["Png"])
        try:
            png_rel = png_path.relative_to(args.imageori)
        except ValueError:
            png_rel = Path(png_path.name)
        edited = args.imageedit / png_rel
        indexed_path = Path(row['IndexedPng']) if row.get('IndexedPng') else None
        indexed_edit = args.imageedit / indexed_path.relative_to(args.imageori) if indexed_path else None
        if indexed_edit and indexed_edit.is_file():
            if edited.is_file():
                raise ValueError(f'Both RGB and indexed edits exist for one window: {edited}, {indexed_edit}')
            edited = indexed_edit
        if args.only and edited.resolve() != args.only.resolve():
            continue
        if not edited.is_file():
            continue

        rel = row["File"]
        if rel not in modules:
            pristine = (args.disc_root / rel).read_bytes()
            existing = args.out_root / rel
            modules[rel] = existing.read_bytes() if existing.exists() else pristine
            if len(modules[rel]) != len(pristine):
                raise ValueError(f'existing module size differs from source: {rel}')
            patched_modules[rel] = modules[rel]
        blob = patched_modules[rel]
        entry = find_entry(blob, row["Entry"], int(row["EntryOffset"], 0))

        width, height = int(row["Width"]), int(row["Height"])
        pixel_offset = int(row["PixelOffset"], 0)
        size = width * height
        bpp = int(row["BitsPerPixel"])

        image = Image.open(edited)
        report = {"File": rel, "Entry": row["Entry"], "Width": width, "Height": height,
                  "SlotBytes": entry.compressed_size}
        if image.size != (width, height):
            report.update(Fits="", Verified="no",
                          Note="size mismatch: edited %dx%d, expected %dx%d"
                               % (image.size[0], image.size[1], width, height))
            reports.append(report)
            continue

        palette = palette_from_csv(Path(row["PaletteCsv"]))
        if indexed_edit and edited == indexed_edit:
            with Image.open(indexed_path) as original_image:
                if image.mode != 'P' or image.getpalette() != original_image.getpalette():
                    raise ValueError(f'Indexed edit must retain P mode and palette: {edited}')
            indices = image.tobytes()
            if bpp == 4 and max(indices, default=0) > 15:
                raise ValueError(f'4bpp index exceeds 15: {edited}')
            stats = dict(exact=len(indices), snapped=0, worst=0)
        else:
            indices, stats = quantise(image, palette)
        report.update(ExactPixels=stats["exact"], SnappedPixels=stats["snapped"],
                      MaxColourDistance=stats["worst"])

        raw = bytearray(decompress(blob, entry))
        if bpp == 8:
            patch = indices
        else:
            patch = bytearray(size // 2)
            for i in range(0, size - 1, 2):
                patch[i // 2] = ((indices[i] & 0x0F) << 4) | (indices[i + 1] & 0x0F)
            patch = bytes(patch)
        raw[pixel_offset:pixel_offset + len(patch)] = patch

        try:
            new_blob, packed = rebuild_with_size(blob, entry, bytes(raw))
        except ValueError as exc:
            report.update(Fits="no", Verified="no", Note=str(exc))
            reports.append(report)
            continue
        report["PackedBytes"] = packed
        report["SlotFree"] = entry.compressed_size - packed
        report["Fits"] = "yes"

        # Earlier accepted edits in this module may occupy other entries.
        # Compare this operation with its immediate input, so those edits are
        # preserved without being mistaken for out-of-window corruption.
        original_blob = blob
        ok, note = verify_patch(original_blob, new_blob, entry.offset, row["Entry"],
                               patch, (pixel_offset, len(patch)))
        report["Verified"] = "yes" if ok else "no"
        report["Note"] = note
        if ok:
            patched_modules[rel] = new_blob
            touched.add(rel)
        reports.append(report)

    for rel in sorted(touched):
        target = args.out_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(patched_modules[rel])
    for report in reports:
        if report.get("Verified") == "yes":
            report["Output"] = str(args.out_root / report["File"])

    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REPORT_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(reports)

    patched = sum(1 for r in reports if r.get("Verified") == "yes")
    print("edited pictures: %d; patched and verified: %d; modules written: %d"
          % (len(reports), patched, len(touched)))
    for report in reports:
        if report.get("Verified") != "yes":
            print("  SKIPPED %s %s: %s" % (report["File"], report["Entry"], report.get("Note", "")))
    print("report ->", args.report)
    print("output ->", args.out_root)
    if patched != len(reports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
