"""Export EVERY on-disc LHA/LZ5 resource as a PNG, with no quality filtering.

This is deliberately *not* a replacement for ``tools/export-images.py``.
That tool applies quality gates and only writes pictures that are ready for
writeback into ``work/imageori``.  This one writes an unfiltered survey of all
5370 resources into ``work/imageall`` so a human can decide what is a picture.

Colour rules (the whole point of this pass):

* Saturn CRAM words are ``0BBBBBGGGGGRRRRR`` -- red in the LOW five bits.
  ``image_scan.word_to_rgb`` is the single decoder used here.  Swapping red
  and blue is the bug that once turned the gold title lettering red.
* A 512-byte block only counts as a palette when its words have bit15 clear
  (a real CRAM word never sets it), it has >= 40 distinct entries, and it does
  not overlap any compressed payload.  Compressed bytes score ~0.5 on bit15
  and would otherwise be rendered as rainbow snow.
* Pictures already exported to ``work/imageori`` keep their verified palette
  offsets, so the two collections agree byte-for-byte on those windows.
* When no credible palette exists the image is rendered with a neutral
  grayscale ramp rather than a guessed colour table.  Grayscale is honest;
  a wrong palette is not.

The manifest records every assumption (width, stride mode, palette source,
score, candidate count) so filtering can be done afterwards, by the user.

Usage::

    python tools/export-all-images.py
    python tools/export-all-images.py --jobs 8
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import os
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from tools import image_scan  # noqa: E402
from tools.lha_codec import decompress, parse_entries  # noqa: E402

PALETTE_BYTES = 512
# A CRAM word is 0BBBBBGGGGGRRRRR, so bit15 MUST be 0 for every word.  LZ5
# payloads set it for roughly half their words.  Allowing even a few strays
# let 388 compressed blocks through as "palettes" on the first pass.
MAX_HIGH_BIT_WORDS = 0
MIN_PALETTE_DISTINCT = 40
# Preferred row strides, in the order the game actually uses them.  A payload
# length divisible by 320 is rendered 320-wide without further guessing.
WIDTH_PRIORITY = (320, 256, 512, 640, 384, 352, 288, 128, 64, 32, 16)

FIELDS = [
    "Category", "Ext", "Kind", "Quality", "File", "Entry", "EntryOffset", "UncompressedSize",
    "Width", "Height", "BitsPerPixel", "PixelBytes", "Padded", "StrideMode", "RowDelta",
    "PaletteSource", "PaletteFile", "PaletteOffset", "PaletteHighBitRatio",
    "PaletteDistinct", "PaletteCandidates", "PaletteScore", "VerifiedWindows",
    "IndexedSha256", "Png", "IndexedPng", "PaletteCsv", "Note",
]


def cache_path(cache_root: Path, rel: str, offset: int) -> Path:
    safe = rel.replace("/", "_").replace("\\", "_").replace(".", "_")
    return cache_root / ("%s@%06X.bin" % (safe, offset))


def load_raw(cache_root: Path, rel: str, blob: bytes, entry) -> bytes:
    path = cache_path(cache_root, rel, entry.offset)
    if path.is_file() and path.stat().st_size == entry.uncompressed_size:
        return path.read_bytes()
    return decompress(blob, entry)


def palette_blocks(blob: bytes, entries: list) -> dict[int, tuple[int, float]]:
    """All 512-byte-aligned blocks that are credibly Saturn CRAM palettes.

    Scanning the whole module (not just the header) matters: multi-picture
    containers keep additional palettes between payloads.  ``occupied`` marks
    every byte inside an LHA header/payload so a slice of compressed data can
    never be mistaken for a colour table.
    """
    occupied = bytearray(len(blob))
    for entry in entries:
        occupied[entry.offset:entry.end_offset] = b"\x01" * (entry.end_offset - entry.offset)
    # Containers are laid out as [32-byte descriptor][512-byte palette][entry],
    # so the palette sits at entry.offset - 512, which is usually NOT 512
    # aligned (0x20, not 0x0).  Scanning only aligned offsets reads the block
    # 32 bytes early and shifts every colour index by 16.  Both kinds of
    # positions are needed.
    positions = set(range(0, len(blob) - PALETTE_BYTES + 1, PALETTE_BYTES))
    for entry in entries:
        pos = entry.offset - PALETTE_BYTES
        if 0 <= pos <= len(blob) - PALETTE_BYTES:
            positions.add(pos)
    out: dict[int, tuple[int, float]] = {}
    for pos in sorted(positions):
        high = blob[pos:pos + PALETTE_BYTES:2]
        bad = 0
        for byte in high:
            if byte & 0x80:
                bad += 1
                if bad > MAX_HIGH_BIT_WORDS:
                    break
        if bad > MAX_HIGH_BIT_WORDS:
            continue
        if 1 in occupied[pos:pos + PALETTE_BYTES]:
            continue
        words = image_scan.bgr555_words(blob[pos:pos + PALETTE_BYTES])
        distinct = len(set(words))
        if distinct < MIN_PALETTE_DISTINCT:
            continue
        out[pos] = (distinct, 0.0)
    return out


def geometry(raw: bytes, scan_row: dict) -> tuple[int, int, int, str, float]:
    """Pick a width/height without rejecting anything."""
    size = len(raw)
    bpp = int(scan_row.get("bpp") or 8)
    if bpp == 4:
        views = image_scan.VIEWPORT_BY_SIZE.get(size * 2, [])
        if views:
            return views[0][0], views[0][1], 4, "viewport-4bpp", 0.0
        # No 4bpp viewport fits; fall back to plain 8bpp bytes rather than
        # mixing a 4bpp decoder with a width guessed for 8bpp pixels.
        bpp = 8
    views = image_scan.VIEWPORT_BY_SIZE.get(size, [])
    if views:
        return views[0][0], views[0][1], 8, "viewport", 0.0
    for width in WIDTH_PRIORITY:
        if size >= width and size % width == 0:
            return width, size // width, 8, "divisor-%d" % width, \
                round(image_scan.row_step_delta(raw, width), 3)
    if size < 16:
        return max(1, size), 1, 8, "padded-tiny", 999.0
    return 320, (size + 319) // 320, 8, "padded-320", 999.0


def choose_palette(entry, blocks: dict, pixels: bytes, width: int, height: int,
                   scan_row: dict, override: int | None, blob: bytes):
    """Return (offset | None, source, distinct, high_bit_ratio, score, count)."""
    preceding = sorted(p for p in blocks if p + PALETTE_BYTES <= entry.offset)
    count = len(preceding)
    if override is not None:
        words = image_scan.bgr555_words(blob[override:override + 512])
        return override, "verified", len(set(words)), \
            round(sum(1 for w in words if w & 0x8000) / 256, 4), "", count
    if not preceding:
        return None, "grayscale", 0, "", "", 0
    if count == 1 or not scan_row.get("kind", "").startswith("image-"):
        pos = preceding[-1]
        distinct, high = blocks[pos]
        return pos, "nearest" if count > 1 else "single", distinct, high, "", count
    # For resources shaped like a screen, the right palette minimises the mean
    # colour distance between neighbouring pixels.  Measured: 1.97 correct vs
    # 18.86 for the adjacent wrong block on BBG043.CS.
    pairs = image_scan.neighbour_pairs(pixels, width, height)
    best: tuple[float, int] | None = None
    for pos in preceding:
        palette = [image_scan.word_to_rgb(w) for w in
                   image_scan.bgr555_words(blob[pos:pos + PALETTE_BYTES])]
        score = image_scan.smoothness_from_pairs(pairs, palette)
        if best is None or score < best[0]:
            best = (score, pos)
    assert best is not None
    distinct, high = blocks[best[1]]
    return best[1], "coherence", distinct, high, round(best[0], 3), count


def decode_pixels(raw: bytes, pixel_offset: int, width: int, height: int,
                  bpp: int) -> bytes:
    size = width * height
    if bpp == 4:
        packed = raw[pixel_offset:pixel_offset + (size + 1) // 2]
        pixels = bytearray(size)
        for i, value in enumerate(packed):
            if 2 * i < size:
                pixels[2 * i] = value >> 4
            if 2 * i + 1 < size:
                pixels[2 * i + 1] = value & 0x0F
        return bytes(pixels)
    pixels = raw[pixel_offset:pixel_offset + size]
    return pixels.ljust(size, b"\x00")


def write_pngs(base: Path, pixels: bytes, width: int, height: int,
               blob: bytes, palette_offset: int | None, with_indexed: bool):
    """Render one image; returns (png, indexed_png, palette_csv, palette)."""
    indexed = Image.frombytes("P", (width, height), pixels)
    if palette_offset is None or palette_offset < 0:
        palette = [(i, i, i) for i in range(256)]
        words = [0] * 256
        pal_slice = b""
    else:
        pal_slice = blob[palette_offset:palette_offset + PALETTE_BYTES].ljust(PALETTE_BYTES, b"\x00")
        words = list(image_scan.bgr555_words(pal_slice))
        # Single decoder for the whole pass: 0BBBBBGGGGGRRRRR, red in low bits.
        palette = [image_scan.word_to_rgb(word) for word in words]
    flat: list[int] = []
    for colour in palette:
        flat.extend(colour)
    indexed.putpalette(flat)
    png = str(base) + ".png"
    indexed.convert("RGB").save(png)
    indexed_path = ""
    if with_indexed:
        indexed_path = str(base) + "-indexed.png"
        indexed.save(indexed_path, optimize=False)
    palette_csv = ""
    if with_indexed:
        palette_csv = str(base) + ".palette.csv"
        used = set(pixels)
        with open(palette_csv, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["index", "bgr555", "r", "g", "b", "used"])
            for index, colour in enumerate(palette):
                writer.writerow([index, "0x%04X" % words[index], colour[0], colour[1],
                                 colour[2], int(index in used)])
    return png, indexed_path, palette_csv


def rel_or_abs(path: Path) -> str:
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def process_file(job: dict):
    rel = job["rel"]
    scan_rows = job["scan_rows"]
    window_rows = job["windows"]
    out_root: Path = job["out_root"]
    cache_root: Path = job["cache_root"]
    blob = (ROOT / "unpacked/japan" / rel).read_bytes()
    entries = parse_entries(blob, strict=True)
    by_offset = {e.offset: e for e in entries}
    blocks = palette_blocks(blob, entries)

    # Verified windows win outright: their palette offsets were confirmed
    # against the emulator's CRAM / VDP1 VRAM dumps.
    overrides: dict[int, list[dict]] = collections.defaultdict(list)
    for win in window_rows:
        try:
            off = int(win["EntryOffset"], 0)
        except (KeyError, ValueError):
            continue
        overrides[off].append(win)

    results: list[dict] = []
    checks: list[dict] = []
    for scan_row in scan_rows:
        try:
            offset = int(scan_row["entry_offset"], 0)
        except (KeyError, ValueError):
            continue
        entry = by_offset.get(offset)
        if entry is None:
            continue
        ext = (scan_row.get("ext") or Path(entry.name).suffix.lstrip(".")).upper() or "NONE"
        note_bits = []
        try:
            raw = load_raw(cache_root, rel, blob, entry)
            width, height, bpp, stride_mode, row_delta = geometry(raw, scan_row)
            padded = "yes" if width * height > len(raw) else "no"
            pixel_offset = int(str(scan_row.get("pixel_offset") or "0"), 0)
            pixels = decode_pixels(raw, pixel_offset, width, height, bpp)

            wins = overrides.get(offset, [])
            first_palette = None
            if wins:
                try:
                    first_palette = int(wins[0]["PaletteOffset"], 0)
                except (KeyError, ValueError):
                    first_palette = None
            pal_offset, pal_source, pal_distinct, pal_high, pal_score, pal_count = \
                choose_palette(entry, blocks, pixels, width, height, scan_row,
                               first_palette, blob)

            stem = "%s@%06X" % (Path(entry.name).stem, offset)
            target = out_root / ext / Path(rel).parent / Path(rel).name
            target.mkdir(parents=True, exist_ok=True)
            base = target / stem
            png, indexed_png, palette_csv = write_pngs(
                base, pixels, width, height, blob, pal_offset, with_indexed=True)

            if wins:
                note_bits.append("multi-window container: %d verified window(s)" % len(wins))
            if pal_source == "grayscale":
                note_bits.append("no credible CRAM palette in container; grayscale is neutral")
            elif pal_source == "nearest":
                note_bits.append("palette is nearest preceding block, not coherence-checked")
            if scan_row.get("kind") == "table":
                note_bits.append("scan classified as index/attribute table")
            elif scan_row.get("kind") == "data" and pal_source != "verified":
                note_bits.append("scan classified as data; may be a tile atlas, not a screen")

            # Re-export each verified window with its own palette so the two
            # collections can be compared pixel-for-pixel as a colour check.
            win_dir = out_root / "windows" / ext / Path(rel).parent / Path(rel).name
            win_dir.mkdir(parents=True, exist_ok=True)
            for win in wins:
                try:
                    w = int(win["Width"])
                    h = int(win["Height"])
                    po = int(str(win.get("PixelOffset") or "0"), 0)
                    po_pal = int(str(win.get("PaletteOffset") or "0"), 0)
                    label = Path(win["Png"]).stem
                    wbase = win_dir / ("%s@%06X" % (label, po))
                    wbpp = int(win.get("BitsPerPixel") or 8)
                    wpixels = decode_pixels(raw, po, w, h, wbpp)
                    wpng, _, _ = write_pngs(wbase, wpixels, w, h, blob, po_pal,
                                            with_indexed=False)
                    checks.append({"all": wpng, "ori": win["Png"],
                                   "label": label, "file": rel, "entry": entry.name})
                except Exception as exc:
                    checks.append({"all": "", "ori": win["Png"], "label": "error",
                                   "file": rel, "entry": entry.name, "error": repr(exc)})

            results.append({
                "Category": ext,
                "Ext": ext,
                "Kind": scan_row.get("kind") or "",
                "Quality": scan_row.get("quality") or "",
                "File": rel,
                "Entry": entry.name,
                "EntryOffset": "0x%X" % offset,
                "UncompressedSize": len(raw),
                "Width": width,
                "Height": height,
                "BitsPerPixel": bpp,
                "PixelBytes": len(pixels),
                "Padded": padded,
                "StrideMode": stride_mode,
                "RowDelta": row_delta,
                "PaletteSource": pal_source,
                "PaletteFile": rel if pal_offset is not None else "",
                "PaletteOffset": "0x%X" % pal_offset if pal_offset is not None else "",
                "PaletteHighBitRatio": pal_high,
                "PaletteDistinct": pal_distinct,
                "PaletteCandidates": pal_count,
                "PaletteScore": pal_score,
                "VerifiedWindows": len(wins),
                "IndexedSha256": hashlib.sha256(pixels).hexdigest().upper(),
                "Png": rel_or_abs(Path(png)),
                "IndexedPng": rel_or_abs(Path(indexed_png)) if indexed_png else "",
                "PaletteCsv": rel_or_abs(Path(palette_csv)) if palette_csv else "",
                "Note": "; ".join(note_bits),
            })
        except Exception as exc:
            results.append({
                "Category": ext, "Ext": ext, "Kind": scan_row.get("kind") or "", "File": rel,
                "Entry": entry.name, "EntryOffset": "0x%X" % offset,
                "PaletteSource": "error", "Note": repr(exc),
            })
    return results, checks


def load_jobs(scan_csv: Path, manifest_csv: Path, out_root: Path,
              cache_root: Path) -> list[dict]:
    scan_by_file: dict[str, list[dict]] = collections.defaultdict(list)
    with scan_csv.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            scan_by_file[row["file"].replace("\\", "/")].append(row)
    win_by_file: dict[str, list[dict]] = collections.defaultdict(list)
    if manifest_csv.is_file():
        with manifest_csv.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not row.get("Png"):
                    continue
                win_by_file[row["File"].replace("\\", "/")].append(row)
    return [{"rel": rel, "scan_rows": rows, "windows": win_by_file.get(rel, []),
             "out_root": out_root, "cache_root": cache_root}
            for rel, rows in sorted(scan_by_file.items())]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--disc-root", type=Path, default=ROOT / "unpacked/japan")
    ap.add_argument("--scan", type=Path, default=ROOT / "analysis/image-scan.csv")
    ap.add_argument("--verified-manifest", type=Path,
                    default=ROOT / "work/imageori/manifests/image-manifest.csv")
    ap.add_argument("--cache", type=Path, default=ROOT / "work/decoded")
    ap.add_argument("--out", type=Path, default=ROOT / "work/imageall")
    ap.add_argument("--manifest", type=Path,
                    default=ROOT / "work/imageall/manifests/image-all-manifest.csv")
    ap.add_argument("--summary", type=Path,
                    default=ROOT / "analysis/image-export-all-summary.json")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) // 2))
    ap.add_argument("--limit-files", type=int, default=0, help="smoke test: only N containers")
    args = ap.parse_args()

    jobs = load_jobs(args.scan, args.verified_manifest, args.out, args.cache)
    if args.limit_files:
        jobs = jobs[:args.limit_files]
    print("exporting %d containers / %d resources, %d jobs"
          % (len(jobs), sum(len(j["scan_rows"]) for j in jobs), args.jobs), flush=True)

    rows: list[dict] = []
    checks: list[dict] = []
    if args.jobs > 1:
        with Pool(args.jobs) as pool:
            for index, (chunk, chk) in enumerate(pool.imap_unordered(process_file, jobs), 1):
                rows.extend(chunk)
                checks.extend(chk)
                if index % 100 == 0:
                    print("  %d/%d containers, %d images" % (index, len(jobs), len(rows)),
                          flush=True)
    else:
        for index, job in enumerate(jobs, 1):
            chunk, chk = process_file(job)
            rows.extend(chunk)
            checks.extend(chk)
            if index % 100 == 0:
                print("  %d/%d containers, %d images" % (index, len(jobs), len(rows)),
                      flush=True)

    rows.sort(key=lambda r: (r.get("Ext", ""), r.get("File", ""),
                             r.get("EntryOffset", ""), r.get("Entry", "")))
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    with args.manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)

    identical = 0
    mismatched = []
    for check in checks:
        if not check["all"] or not check.get("ori"):
            mismatched.append(check)
            continue
        all_path = ROOT / check["all"]
        ori_path = ROOT / check["ori"]
        if not all_path.is_file() or not ori_path.is_file():
            mismatched.append(check)
            continue
        if Image.open(all_path).convert("RGB").tobytes() == \
           Image.open(ori_path).convert("RGB").tobytes():
            identical += 1
        else:
            mismatched.append(check)

    summary = {
        "containers": len(jobs),
        "resources": len(rows),
        "exported": sum(1 for r in rows if r.get("Png")),
        "errors": sum(1 for r in rows if r.get("PaletteSource") == "error"),
        "by_ext": dict(collections.Counter(r.get("Ext", "") for r in rows)),
        "by_kind": dict(collections.Counter(r.get("Kind", "") for r in rows)),
        "by_palette_source": dict(collections.Counter(r.get("PaletteSource", "") for r in rows)),
        "verified_windows": len(checks),
        "verified_windows_pixel_identical": identical,
        "verified_windows_mismatched": len(mismatched),
        "mismatch_samples": [m for m in mismatched[:10]],
    }
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    print("manifest ->", args.manifest)
    return 0 if not mismatched and summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
