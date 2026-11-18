#!/usr/bin/env python3
"""Overlay the rebuilt Chinese font bank onto the built SEN_DATA.DAT.

``tools/import-text.py`` always rebuilds ``work/build/japan/SEN/SEN_DATA.DAT``
from the untouched disc, so the font overlay has to run **after** it.  Only
the 1,377 x 28-byte glyph area at 0xE000 is replaced; every other byte is
copied through unchanged and the result is verified byte-for-byte outside
that window.

Usage:
    python tools/import-text.py --code-map work/fonts/chinese/code-map.csv
    python tools/import-font.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "work" / "fonts" / "chinese" / "font-16x14-cn.bin"
TARGET = ROOT / "work" / "build" / "japan" / "SEN" / "SEN_DATA.DAT"
FONT_OFFSET = 0xE000
GLYPH_BYTES = 28
GLYPH_COUNT = 1377
FONT_SIZE = GLYPH_BYTES * GLYPH_COUNT


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bank", type=Path, default=BANK)
    ap.add_argument("--target", type=Path, default=TARGET)
    ap.add_argument("--offset", type=lambda x: int(x, 0), default=FONT_OFFSET)
    ap.add_argument("--report", type=Path,
                    default=ROOT / "work" / "build" / "reports" / "font-writeback.json")
    ap.add_argument("--title-target", type=Path,
                    help="also update TITLE.BIN's duplicate font bank; automatic for the default target")
    args = ap.parse_args()

    if not args.bank.exists():
        raise SystemExit(f"missing font bank: {args.bank} "
                         "(run tools/build-chinese-font.py)")
    if not args.target.exists():
        raise SystemExit(f"missing {args.target} "
                         "(run tools/import-text.py first)")

    bank = args.bank.read_bytes()
    if len(bank) != FONT_SIZE:
        raise SystemExit(f"font bank must be {FONT_SIZE} bytes, got {len(bank)}")

    data = bytearray(args.target.read_bytes())
    end = args.offset + FONT_SIZE
    if len(data) < end:
        raise SystemExit(f"{args.target} too short: {len(data)} < {end}")

    before = bytes(data)
    data[args.offset:end] = bank
    after = bytes(data)

    outside_same = (before[:args.offset] == after[:args.offset]
                    and before[end:] == after[end:])
    if not outside_same:
        raise SystemExit("internal error: bytes outside the glyph window changed")

    args.target.write_bytes(after)

    changed = sum(1 for i in range(len(before)) if before[i] != after[i])
    report = {
        "target": str(args.target.relative_to(ROOT)).replace("\\", "/"),
        "bank": str(args.bank.relative_to(ROOT)).replace("\\", "/"),
        "offset": f"0x{args.offset:06x}",
        "font_bytes": FONT_SIZE,
        "changed_bytes": changed,
        "outside_window_identical": outside_same,
        "sha256_before": sha256(before),
        "sha256_after": sha256(after),
        "bank_sha256": sha256(bank),
    }
    title_target = args.title_target
    if title_target is None and args.target.resolve() == TARGET.resolve():
        title_target = ROOT / 'work/build/japan/TITLE.BIN'
    if title_target is not None:
        title_original = (ROOT / 'unpacked/japan/TITLE.BIN').read_bytes()
        sen_original = (ROOT / 'unpacked/japan/SEN/SEN_DATA.DAT').read_bytes()
        title_offset = 0x68800
        if title_original[title_offset:title_offset+FONT_SIZE] != sen_original[FONT_OFFSET:FONT_OFFSET+FONT_SIZE]:
            raise SystemExit('TITLE duplicate font layout changed')
        title_before = title_target.read_bytes() if title_target.exists() else title_original
        if len(title_before) != len(title_original):
            raise SystemExit('TITLE target size changed')
        title_after = title_before[:title_offset] + bank + title_before[title_offset+FONT_SIZE:]
        title_target.parent.mkdir(parents=True, exist_ok=True)
        title_target.write_bytes(title_after)
        report['title_font_copy'] = dict(target=str(title_target), offset=hex(title_offset),
                                       font_bytes=FONT_SIZE, outside_window_identical=True,
                                       sha256_after=sha256(title_after))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    print(f"Target        : {report['target']}")
    print(f"Font window   : {report['offset']} + {FONT_SIZE} bytes")
    print(f"Changed bytes : {changed}")
    print(f"Outside window identical: {outside_same}")
    print(f"SHA-256 after : {report['sha256_after']}")
    if 'title_font_copy' in report:
        print(f"TITLE font copy: {report['title_font_copy']['target']} @0x68800")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
