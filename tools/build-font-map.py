#!/usr/bin/env python3
"""Rebuild the Marica font code map from the disc's own Shift-JIS table.

`unpacked/japan/SEN.BIN` at 0x630E8 holds 1377 strictly ascending big-endian
16-bit Shift-JIS code words (0x8140 .. 0xE8F2).  Word N is the Shift-JIS code
drawn by glyph slot N of `font-16x14.bin` (`SEN_DATA.DAT` 0xE000, 28 B/slot).

THIS IS THE AUTHORITATIVE SJIS code <-> glyph-index MAPPING.  It is plain disc
data, not code logic: there is nothing to reverse engineer, no pixel matching
and no manual contact-sheet labelling.  The table was found by searching the
disc for the already-identified code of idx 512 (`軽` = 0x8C79); the ascending
run around it has exactly 1377 words.  Verified independently against
`font-sheet-002.png` (idx 512..527 = 軽頚劇撃欠決結血月件健券剣嫌建拳) and the
whole text catalogue.

Earlier revisions of `font-meta.json`, `docs/rom-structure.md` and README
claimed the mapping was PENDING and needed SH-2 disassembly or manual OCR.
That claim is obsolete.  Do not reintroduce it.

Usage:

    python tools/build-font-map.py

Idempotent.  Rewrites only the `char` / `note` columns of `font-map.csv`,
regenerates `font-code-template.csv`, and updates code-table metadata in
`font-meta.json`.  The font bank binary, contact sheets and the disc are never
modified.  The actual work lives in `font_codec.apply_code_map()` (importable
module name has no hyphen); `tools/extract-font.py` calls the same function,
so re-running extraction will NOT wipe the mapping.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from font_codec import (  # noqa: E402
    CODE_TABLE_FILE, CODE_TABLE_FIRST, CODE_TABLE_LAST, CODE_TABLE_OFFSET,
    apply_code_map,
)

DISC_DEFAULT = ROOT / "unpacked" / "japan"
FONT_DIR_DEFAULT = ROOT / "work" / "fonts" / "original"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--disc", type=Path, default=DISC_DEFAULT)
    ap.add_argument("--font-dir", type=Path, default=FONT_DIR_DEFAULT)
    args = ap.parse_args()

    fragment, stats = apply_code_map(args.disc, args.font_dir)
    meta_path = args.font_dir / "font-meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.update(fragment)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")

    print(f"Font code table: {CODE_TABLE_FILE}@0x{CODE_TABLE_OFFSET:X}, "
          f"{stats['table_entries']} words, "
          f"0x{CODE_TABLE_FIRST:04X}..0x{CODE_TABLE_LAST:04X}, strictly ascending")
    print(f"font-map.csv    : {stats['filled']}/{stats['map_rows']} char values filled"
          + (f" ({stats['beyond_table']} probe rows beyond the table)"
             if stats["beyond_table"] else ""))
    print(f"font-code-template.csv: {stats['map_rows']} rows, classes "
          f"{stats['class_counts']}")
    print("font-meta.json  : code_mapping -> RESOLVED, code_table recorded")


if __name__ == "__main__":
    main()
