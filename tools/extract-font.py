"""Step 1b - extract the 16x14 bitmap font.

The font lives inside SEN/SEN_DATA.DAT at 0xE000. Stride and phase were
established numerically (see docs/rom-structure.md section 4), NOT by eye:

    * Ink-segment starts in the Latin area are 702, 716, 730, ... - exactly
      14 rows apart (1051 of 1839 segments have delta 14).
    * With a 28-byte stride, "first and last row of every glyph are blank"
      holds for 100% of the bank; with 24/26/30/32/34/36 it is ~19%.
    * Decoded as 14 rows x 2 bytes, indices 32-40 read 1..9, 41-47 read A..G,
      48-66 read H..Z, 67+ read lowercase. Every slot is a single complete
      glyph.

The earlier 16x16 / 32-byte interpretation was WRONG: it accumulated a 2-row
shift per glyph, producing "top half of one char + bottom half of the next"
across the whole contact sheet. Any reinsertion based on that stride would
have corrupted the font bank.

Boundary: index 0-1376 (0xE000-0x1769C) is a solid run of glyphs; index 1377
onwards is a long zero gap, and 0x19000+ holds data that is NOT 16x14 glyphs
(likely packed graphics). Use --full-bank to dump the whole 0xE000-0x2E000
range for probing, but keep the default for translation work.

Byte layout is defined once, reversibly, in tools/font_codec.py:
    row r = (b[2r] << 8) | b[2r+1], MSB = leftmost pixel, top row first,
    14 rows per glyph, rows 0 and 13 are blank padding.
Every glyph is round-tripped through decode/encode before the sheet is
written, and `infer_step` re-confirms the stride against the source file.

Outputs (default work/fonts/original):
    font-16x14.bin      raw glyph bitmap bank
    font-map.csv        one row per glyph slot, with a blank `char` column
    font-code-template.csv  index -> character mapping worksheet
    font-sheet-NNN.png  contact sheets, 256 glyphs each
    font-verify.png     large, isolated sample glyphs for visual QA
    font-meta.json      extraction parameters + stride/alignment self-check
    sen-data-post-font.bin  bytes after the bank, kept in work/extracted/

The character code assignment is NOT claimed here: this disc uses a custom
glyph index order, so the mapping must be confirmed later by disassembling the
text renderer or by annotating the contact sheets. Keep font-map.csv in git
once characters are filled in, exactly like the reference project does.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from font_codec import (  # noqa: E402
    GLYPH_BYTES, GLYPH_H, GLYPH_W, apply_code_map, decode_rows, encode_rows,
    infer_step, verify_bank,
)

DEFAULT_OFFSET = 0xE000
DEFAULT_COUNT = 1377         # 0xE000 + 1377*28 = 0x1769C (last real glyph)
FULL_BANK_COUNT = 4681       # 0xE000 + 4681*28 ~ 0x2E000 (probing range)
BANK_NAME = "font-16x14.bin"

# Contact sheet geometry. The index label lives in its OWN band above the
# glyph box; nothing is ever drawn below a glyph inside its cell.
SHEET_SCALE = 3
SHEET_COLS = SHEET_ROWS = 16
LABEL_H = 16
PAD = 6
HEADER_H = 30
CELL_W = GLYPH_W * SHEET_SCALE + 2 * PAD
CELL_H = LABEL_H + GLYPH_H * SHEET_SCALE + 2 * PAD


def glyph_quality(block: bytes) -> tuple[str, int]:
    """Only distinguish blank slots from inked ones.

    A heuristic "looks like a clean glyph" check is misleading here: dense
    kanji easily have many non-zero bytes, so any ink threshold mislabels real
    characters as noise. Alignment is verified numerically instead.
    """
    ink = sum(1 for b in block if b)
    return ("blank" if ink == 0 else "glyph"), ink


def paint_glyph(dr: ImageDraw.ImageDraw, block: bytes, x: int, y: int,
                scale: int) -> None:
    """Paint one glyph into an exactly 16*scale x 14*scale box at (x, y)."""
    rows = decode_rows(block)
    for r in range(GLYPH_H):
        for c in range(GLYPH_W):
            if rows[r] & (1 << (GLYPH_W - 1 - c)):
                px, py = x + c * scale, y + r * scale
                dr.rectangle([px, py, px + scale - 1, py + scale - 1], fill="black")


def render_sheet(blocks: list[bytes], first_index: int, out: Path) -> None:
    width = SHEET_COLS * CELL_W + 2 * PAD
    height = HEADER_H + SHEET_ROWS * CELL_H + PAD
    img = Image.new("RGB", (width, height), "white")
    dr = ImageDraw.Draw(img)
    dr.text((PAD + 2, 8),
            f"Marica 16x14 font | index {first_index:04d}-{first_index + 255:04d} "
            f"| 28B/glyph, 2B per row, MSB left, rows 0/13 blank", fill="black")

    for n, block in enumerate(blocks):
        gx = PAD + (n % SHEET_COLS) * CELL_W
        gy = HEADER_H + (n // SHEET_COLS) * CELL_H
        # label band - strictly above the glyph, strictly inside this cell
        dr.text((gx + CELL_W // 2, gy + 1), f"{first_index + n:04d}",
                fill=(110, 110, 110), anchor="mt")
        ix = gx + PAD
        iy = gy + LABEL_H + PAD
        dr.rectangle([ix - 1, iy - 1,
                      ix + GLYPH_W * SHEET_SCALE, iy + GLYPH_H * SHEET_SCALE],
                     outline=(205, 205, 205))
        paint_glyph(dr, block, ix, iy, SHEET_SCALE)
    img.save(out)


def render_verify(bank: bytes, out: Path) -> list[int]:
    """Large isolated glyphs with generous spacing - no shared edges, no
    labels touching pixels. Used to eyeball alignment without ambiguity."""
    picks = (list(range(32, 48)) + list(range(48, 64))
             + list(range(240, 248)) + list(range(1000, 1008)))
    scale, cols = 7, 8
    gw, gh = GLYPH_W * scale, GLYPH_H * scale
    cw, ch = gw + 28, gh + 42
    img = Image.new("RGB", (cols * cw + 20, 4 * ch + 40), "white")
    dr = ImageDraw.Draw(img)
    dr.text((10, 8), "Marica font alignment QA - 16x14, one isolated glyph per box",
            fill="black")
    for n, idx in enumerate(picks):
        cx = 10 + (n % cols) * cw
        cy = 28 + (n // cols) * ch
        dr.text((cx + 2, cy + 1), f"idx {idx}", fill=(150, 60, 60))
        ix, iy = cx + 6, cy + 20
        dr.rectangle([ix - 2, iy - 2, ix + gw + 1, iy + gh + 1],
                     outline=(210, 210, 210))
        block = bank[idx * GLYPH_BYTES:(idx + 1) * GLYPH_BYTES]
        paint_glyph(dr, block, ix, iy, scale)
    img.save(out)
    return picks


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract the Marica bitmap font")
    ap.add_argument("--source", type=Path,
                    default=ROOT / "unpacked" / "japan" / "SEN" / "SEN_DATA.DAT")
    ap.add_argument("--output", type=Path, default=ROOT / "work" / "fonts" / "original")
    ap.add_argument("--offset", type=lambda x: int(x, 0), default=DEFAULT_OFFSET)
    ap.add_argument("--glyph-bytes", type=int, default=GLYPH_BYTES)
    ap.add_argument("--count", type=int, default=None,
                    help=f"glyph count (default {DEFAULT_COUNT}, "
                         f"or {FULL_BANK_COUNT} with --full-bank)")
    ap.add_argument("--full-bank", action="store_true",
                    help="dump the whole 0xE000-0x2E000 range for probing")
    args = ap.parse_args()
    if args.glyph_bytes != GLYPH_BYTES:
        raise SystemExit(f"font_codec.py is fixed at {GLYPH_BYTES} bytes per "
                         f"{GLYPH_W}x{GLYPH_H} glyph")
    if args.count is None:
        args.count = FULL_BANK_COUNT if args.full_bank else DEFAULT_COUNT

    if not args.source.exists():
        raise SystemExit(f"missing {args.source} - run analysis/extract-iso.py first")
    data = args.source.read_bytes()
    size = args.glyph_bytes * args.count
    end = args.offset + size
    if end > len(data):
        raise SystemExit(f"font range 0x{args.offset:x}-0x{end:x} exceeds file size {len(data)}")

    # Re-derive the stride from the source instead of trusting a constant.
    stride = infer_step(data, args.offset)
    if not stride["confirmed"]:
        raise SystemExit(f"stride self-check FAILED: {stride}")

    bank = data[args.offset:end]
    blocks = [bank[i:i + args.glyph_bytes] for i in range(0, size, args.glyph_bytes)]

    # Hard guarantees: decode/encode is lossless for every slot AND the
    # blank-edge signature holds (a wrong stride/phase would fail here).
    check = verify_bank(bank)
    if not check["roundtrip_ok"] or not check["alignment_ok"]:
        raise SystemExit(f"font alignment FAILED: {check}")
    for block in blocks:
        assert encode_rows(decode_rows(block)) == block

    args.output.mkdir(parents=True, exist_ok=True)
    stale_bank = args.output / "font-16x16.bin"
    if stale_bank.exists():
        stale_bank.unlink()          # remove the wrongly-strided 32B bank
    (args.output / BANK_NAME).write_bytes(bank)
    rows = []
    for i, block in enumerate(blocks):
        quality, ink = glyph_quality(block)
        rows.append({
            "index": i,
            "offset": f"0x{args.offset + i * args.glyph_bytes:05x}",
            "quality": quality,
            "ink_bytes": ink,
            "glyph_sha1": hashlib.sha1(block).hexdigest()[:12],
            "char": "",
            "note": "",
        })
    with (args.output / "font-map.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    # The disc carries its own SJIS -> glyph-index table as plain data
    # (SEN.BIN @ 0x630E8).  Fill both CSVs from it here, so re-running the
    # extraction can never revert the mapping to the old blank/PENDING state.
    code_meta, code_stats = apply_code_map(ROOT / "unpacked" / "japan", args.output)

    for stale in args.output.glob("font-sheet-*.png"):
        stale.unlink()
    sheets = 0
    for start in range(0, args.count, SHEET_COLS * SHEET_ROWS):
        sheet = blocks[start:start + SHEET_COLS * SHEET_ROWS]
        if len(sheet) < SHEET_COLS * SHEET_ROWS:
            sheet += [b"\x00" * args.glyph_bytes] * (SHEET_COLS * SHEET_ROWS - len(sheet))
        render_sheet(sheet, start, args.output / f"font-sheet-{start // 256:03d}.png")
        sheets += 1
    picks = render_verify(bank, args.output / "font-verify.png")

    quality_count: dict[str, int] = {}
    for r in rows:
        quality_count[r["quality"]] = quality_count.get(r["quality"], 0) + 1
    inks = [r["ink_bytes"] for r in rows]
    meta = {
        "source": str(args.source.relative_to(ROOT)).replace("\\", "/"),
        "source_size": len(data),
        "offset": f"0x{args.offset:x}",
        "glyph_bytes": args.glyph_bytes,
        "glyph_width": GLYPH_W,
        "glyph_height": GLYPH_H,
        "bpp": 1,
        "bit_order": "msb-first",
        "byte_layout": ("row r = (b[2r] << 8) | b[2r+1]; "
                        "b[2r]=cols 0-7, b[2r+1]=cols 8-15; "
                        "14 rows per glyph, rows 0 and 13 blank; "
                        "top row first; see tools/font_codec.py"),
        "count": args.count,
        "bank_size": size,
        "bank_file": BANK_NAME,
        "tail_offset": f"0x{end:x}",
        "tail_bytes": len(data) - end,
        "quality": quality_count,
        "unique_glyphs": len(set(blocks)),
        "ink_bytes": {"min": min(inks), "max": max(inks),
                      "avg": round(sum(inks) / len(inks), 1)},
        "sheets": sheets,
        "sheet_layout": {
            "cols": SHEET_COLS, "rows": SHEET_ROWS, "scale": SHEET_SCALE,
            "label_band_px": LABEL_H, "padding_px": PAD,
            "note": ("index label is in its own band above the glyph box; "
                     "no drawing crosses cell boundaries"),
        },
        "stride_check": stride,
        "codec_check": check,
        "verify_sample_indices": picks,
        "confirmed_range": "0xE000-0x1769C / index 0-1376 (stride fit + zero-gap check)",
        "post_font_note": ("bytes after the bank are NOT 16x14 glyphs: a zero gap "
                           "from 0x1769C, then packed data from 0x19000; kept for "
                           "later analysis, never reinsert as font"),
        "correction_note": ("Earlier revision wrongly assumed 16x16 / 32-byte "
                            "glyphs. That accumulates a 2-row shift per glyph. "
                            "All assets from that revision are invalid."),
    }
    meta.update(code_meta)   # code_mapping / code_table / ascii_region
    (args.output / "font-meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    tail = data[end:]
    tail_path = ROOT / "work" / "extracted" / "sen-data-post-font.bin"
    if tail:
        tail_path.parent.mkdir(parents=True, exist_ok=True)
        tail_path.write_bytes(tail)
        stale = tail_path.with_name("sen-data-tail.bin")
        if stale.exists():
            stale.unlink()

    print(f"Font bank: {args.count} glyphs x {args.glyph_bytes} B = {size:,} B "
          f"@ {meta['offset']} -> {args.output / BANK_NAME}")
    print(f"Stride   : infer_step best={stride['best_step']} "
          f"score={stride['best_score']} (others ~0.19)")
    print(f"Quality  : {quality_count}")
    print(f"Codec    : round-trip OK for all {check['glyphs']} glyphs, "
          f"edge-blank ratio {check['edge_blank_ratio']}, "
          f"multi-run {check['multi_ink_run_glyphs']}")
    print(f"Sheets   : {sheets} PNG contact sheets + font-verify.png")
    print(f"Post-font: {len(tail):,} bytes -> {tail_path.name if tail else '(none)'}")
    print(f"Code map : {code_stats['filled']} glyphs mapped from "
          f"SEN.BIN @ 0x630E8 (RESOLVED, disc's own code table)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
