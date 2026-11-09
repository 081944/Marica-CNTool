#!/usr/bin/env python3
"""Build the simplified-Chinese 16x14 font bank from charset-plan.csv.

Policy (2026-11-09, matches the user's decision):

* slots ``0..256`` are copied verbatim from the original disc bank;
* every slot in ``charset-plan.csv`` with ``zone=han``, ``borrow`` or ``extended`` is
  replaced by a freshly rendered simplified-Chinese glyph - **no Japanese
  kanji survives** in slots 257..1376;
* the cell is 16x14 with rows 0 and 13 blank, so the drawable area is
  16x12.  Glyphs are rendered at 12 px (SimSun's built-in 12 px bitmap
  strike) and centred; the five new punctuation marks keep the original
  disc's punctuation anchoring instead of being centred.

Outputs (``work/fonts/chinese/``):

* ``font-16x14-cn.bin``   shared bank, 28 bytes per slot, extended as needed
* ``font-sheet-cn-NNN.png`` contact sheets for visual QA
* ``font-verify-cn.png``  enlarged high-frequency sample
* ``font-meta-cn.json``   font file, hash, rendering parameters, statistics

The original bank and ``unpacked/japan`` are never modified.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from font_codec import (  # noqa: E402
    GLYPH_BYTES, GLYPH_H, GLYPH_W, decode_rows, encode_rows,
)

ORIGINAL = ROOT / "work" / "fonts" / "original" / "font-16x14.bin"
ORIGINAL_MAP = ROOT / "work" / "fonts" / "original" / "font-map.csv"
PLAN = ROOT / "work" / "fonts" / "chinese" / "charset-plan.csv"
OUT_DIR = ROOT / "work" / "fonts" / "chinese"
BANK_NAME = "font-16x14-cn.bin"

DEFAULT_FONT = "C:/Windows/Fonts/simsun.ttc"
DRAW_X = 2
DRAW_Y = 0


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def render_cell(ch: str, font: ImageFont.FreeTypeFont, threshold: int) -> Image.Image:
    """Render one character into a 16x14 cell (255 = ink).

    Uses ``draw.text`` rather than ``getmask``: getmask returns the ink bbox
    with the vertical position stripped, which would centre `、` and `。`
    instead of leaving them on the baseline.  At 12 px the font's ascent is
    11 rows, so drawing at y=0 fills rows 1-12 and keeps rows 0/13 blank,
    exactly like the original bank.
    """
    cell = Image.new("L", (GLYPH_W, GLYPH_H), 0)
    ImageDraw.Draw(cell).text((DRAW_X, DRAW_Y), ch, font=font, fill=255)
    return cell.point(lambda p: 255 if p > threshold else 0)


def cell_to_bytes(cell: Image.Image) -> bytes:
    rows = [0] * GLYPH_H
    for r in range(GLYPH_H):
        for c in range(GLYPH_W):
            if cell.getpixel((c, r)) > 127:
                rows[r] |= 1 << (GLYPH_W - 1 - c)
    return encode_rows(rows)


def ink_bytes(block: bytes) -> int:
    return sum(bin(row).count("1") for row in decode_rows(block))


def write_sheets(bank: bytes, plan_rows: list[dict], out_dir: Path,
                 scale: int = 3, cols: int = 16) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    by_slot = {int(r["slot_index"]): r for r in plan_rows}
    slots = [int(r["slot_index"]) for r in plan_rows]
    slots.sort()
    label_h, pad = 14, 3
    cell_w = GLYPH_W * scale + 2 * pad
    cell_h = label_h + GLYPH_H * scale + 2 * pad
    paths = []
    for page in range((len(slots) + cols * cols - 1) // (cols * cols)):
        chunk = slots[page * cols * cols:(page + 1) * cols * cols]
        rows_n = (len(chunk) + cols - 1) // cols
        img = Image.new("RGB", (cols * cell_w, rows_n * cell_h), "white")
        draw = ImageDraw.Draw(img)
        for i, slot in enumerate(chunk):
            cx = (i % cols) * cell_w
            cy = (i // cols) * cell_h
            block = bank[slot * GLYPH_BYTES:(slot + 1) * GLYPH_BYTES]
            glyph = Image.new("L", (GLYPH_W, GLYPH_H), 255)
            for r, row in enumerate(decode_rows(block)):
                for c in range(GLYPH_W):
                    if row & (1 << (GLYPH_W - 1 - c)):
                        glyph.putpixel((c, r), 0)
            glyph = glyph.resize((GLYPH_W * scale, GLYPH_H * scale),
                                 Image.NEAREST)
            img.paste(glyph.convert("RGB"), (cx + pad, cy + label_h + pad))
            row = by_slot.get(slot)
            label = f"{slot:04d} {row['char'] if row else ''}"
            draw.text((cx + pad + 1, cy + 1), label, fill="#333333")
            draw.rectangle([cx, cy, cx + cell_w - 1, cy + cell_h - 1],
                           outline="#dddddd")
        path = out_dir / f"font-sheet-cn-{page:03d}.png"
        img.save(path)
        paths.append(path)
    return paths


def write_verify(bank: bytes, plan_rows: list[dict], out_dir: Path,
                 sample: int = 48, scale: int = 6) -> Path:
    by_slot = {int(r["slot_index"]): r for r in plan_rows}
    slots = [int(r["slot_index"]) for r in plan_rows][:sample]
    cols = 12
    rows_n = (len(slots) + cols - 1) // cols
    img = Image.new("RGB", (cols * (GLYPH_W + 2) * scale,
                            rows_n * (GLYPH_H + 2) * scale), "white")
    for i, slot in enumerate(slots):
        block = bank[slot * GLYPH_BYTES:(slot + 1) * GLYPH_BYTES]
        glyph = Image.new("L", (GLYPH_W, GLYPH_H), 255)
        for r, row in enumerate(decode_rows(block)):
            for c in range(GLYPH_W):
                if row & (1 << (GLYPH_W - 1 - c)):
                    glyph.putpixel((c, r), 0)
        glyph = glyph.resize((GLYPH_W * scale, GLYPH_H * scale), Image.NEAREST)
        x = (i % cols) * (GLYPH_W + 2) * scale + scale
        y = (i // cols) * (GLYPH_H + 2) * scale + scale
        img.paste(glyph.convert("RGB"), (x, y))
    path = out_dir / "font-verify-cn.png"
    img.save(path)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--font", default=DEFAULT_FONT,
                    help="TTF/TTC used to render glyphs")
    ap.add_argument("--size", type=int, default=12)
    ap.add_argument("--index", type=int, default=0, help="face index in a .ttc")
    ap.add_argument("--threshold", type=int, default=110)
    ap.add_argument("--bank", type=Path, default=ORIGINAL)
    ap.add_argument("--plan", type=Path, default=PLAN)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()

    font_path = Path(args.font)
    if not font_path.exists():
        raise SystemExit(f"font not found: {font_path}")
    if not args.plan.exists():
        raise SystemExit(f"missing {args.plan}; run tools/build-font-plan.py")

    base = args.bank.read_bytes()
    if len(base) != 1377 * GLYPH_BYTES:
        raise SystemExit(f"bad base bank: {len(base)} bytes")

    with args.plan.open(encoding="utf-8-sig", newline="") as fh:
        plan = list(csv.DictReader(fh))
    draw_rows = [r for r in plan if r["zone"] != "prefix-keep"]
    if not draw_rows:
        raise SystemExit("plan has nothing to draw")

    font = ImageFont.truetype(str(font_path), args.size, index=args.index)
    count = max(1377, max(int(r['slot_index']) for r in plan) + 1)
    bank = bytearray(base + bytes((count - 1377) * GLYPH_BYTES))
    empty: list[str] = []
    replaced = []
    for r in draw_rows:
        slot = int(r["slot_index"])
        ch = r["char"]
        block = cell_to_bytes(render_cell(ch, font, args.threshold))
        if ink_bytes(block) == 0 and not ch.isspace():
            empty.append(f"{slot:04d} {ch}")
        bank[slot * GLYPH_BYTES:(slot + 1) * GLYPH_BYTES] = block
        replaced.append(slot)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    bank_path = out_dir / BANK_NAME
    bank_path.write_bytes(bytes(bank))

    changed = sum(1 for i in range(count)
                  if bank[i * GLYPH_BYTES:(i + 1) * GLYPH_BYTES]
                  != base[i * GLYPH_BYTES:(i + 1) * GLYPH_BYTES])
    sheets = write_sheets(bytes(bank), plan, out_dir)
    verify = write_verify(bytes(bank), plan, out_dir)

    meta = {
        "source_bank": str(args.bank.relative_to(ROOT)).replace("\\", "/"),
        "source_bank_sha256": sha256(args.bank),
        "output_bank": str(bank_path.relative_to(ROOT)).replace("\\", "/"),
        "output_bank_sha256": sha256(bank_path),
        "glyph_bytes": GLYPH_BYTES,
        "glyph_width": GLYPH_W,
        "glyph_height": GLYPH_H,
        "drawable_rows": [1, 12],
        "draw_origin": [DRAW_X, DRAW_Y],
        "policy": ("snapshot assignments; unused prefix and original kanji cells "
                   "redrawn, with canonical CP932 extension cells appended; "
                   "native text and subtitles share one DRAM font bank"),
        "total_slots": count,
        "font": str(font_path),
        "font_sha256": sha256(font_path),
        "font_size": args.size,
        "font_index": args.index,
        "threshold": args.threshold,
        "glyphs_drawn": len(draw_rows),
        "slots_changed": changed,
        "empty_glyphs": empty,
        "han_zone": [257, 1376],
        "sheets": [p.name for p in sheets],
    }
    (out_dir / "font-meta-cn.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Bank               : {bank_path}  ({len(bank)} bytes)")
    print(f"Glyphs drawn       : {len(draw_rows)}")
    print(f"Slots changed      : {changed}")
    print(f"Empty glyphs       : {len(empty)}  {empty[:6]}")
    print(f"Sheets             : {len(sheets)}  + {verify.name}")
    print(f"Font               : {font_path.name} size={args.size} "
          f"sha256={meta['font_sha256'][:16]}")
    return 0 if not empty else 1


if __name__ == "__main__":
    raise SystemExit(main())
