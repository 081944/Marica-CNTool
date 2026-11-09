#!/usr/bin/env python3
"""Assign every translated character to a font slot (full-redraw policy).

Decision (2026-11-09):

* slots ``0..256`` keep the original disc glyphs - punctuation, fullwidth
  alphanumerics, roman numerals and kana.  ``0256 = Ⅳ``, ``0257 = 愛``.
* slots ``257..1376`` are fully redrawn: **no Japanese kanji survives**;
  every slot there becomes a new simplified-Chinese bitmap.
* unused prefix cells can be reassigned. When the original bank is full,
  append canonical CP932 codes above its final code E8F2. Native text and
  subtitles share this extended DRAM bank and its sorted lookup tables.

Outputs (``work/fonts/chinese/``):

* ``charset-plan.csv``  order,char,unicode,occurrences,class,slot_index,
                        sjis,reuse,zone
* ``code-map.csv``      ``char,reuse`` for ``import-text.py --code-map``
* ``font-plan.txt``     human-readable report

The assignment is a **snapshot**: re-running keeps every existing
char -> slot decision and only appends newly discovered characters, so a
translation edit never reshuffles the code table under a built font.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from font_codec import glyph_class  # noqa: E402

EVENTS = ROOT / "work" / "translation" / "events"
VOICE = ROOT / "work" / "translation" / "voice"
AGGREGATE = ROOT / "work" / "build" / "translations.csv"
FONT_MAP = ROOT / "work" / "fonts" / "original" / "font-map.csv"
OUT_DIR = ROOT / "work" / "fonts" / "chinese"

HAN_START = 257
FONT_SLOTS = 1377
CONTROL_TAG = re.compile(r"#[0-9]")


def is_han(ch: str) -> bool:
    o = ord(ch)
    return (0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF
            or 0xF900 <= o <= 0xFAFF)


def is_halfwidth(ch: str) -> bool:
    return 0x20 <= ord(ch) <= 0x7E


def read_texts(use_aggregate: bool) -> list[str]:
    lines: list[str] = []
    if use_aggregate:
        with AGGREGATE.open(encoding="utf-8-sig", newline="") as fh:
            lines = [r["translation"] for r in csv.DictReader(fh) if r["translation"]]
    for path in ([] if use_aggregate else sorted(EVENTS.glob("*.txt"))):
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            if not raw or raw.startswith("#"):
                continue
            parts = raw.split(" | ", 2)
            if len(parts) == 3 and parts[2]:
                lines.append(parts[2])
    # Voice subtitles use TSV worksheets.  Their Chinese column participates
    # in the same shared glyph bank; pending rows are empty and contribute no
    # characters.  Keep this read-only and preserve existing slot assignments.
    for path in sorted(VOICE.glob("*.txt")):
        with path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                text = (row.get("chinese") or "").strip()
                if text:
                    lines.append(text)
    return lines


def borrow_rank(ch: str) -> tuple[int, int]:
    """Lower rank is borrowed first; kana is never reached at 57 slots."""
    o = ord(ch)
    if 0xFF41 <= o <= 0xFF5A:
        return (0, o)          # fullwidth lowercase a-z
    if 0xFF10 <= o <= 0xFF19:
        return (1, o)          # unused fullwidth digits
    if 0xFF21 <= o <= 0xFF3A:
        return (2, o)          # unused fullwidth uppercase
    if ch in ("・", "ー"):
        return (4, o)          # punctuation-like, keep as last non-kana
    if 0x3040 <= o <= 0x30FF:
        return (5, o)          # kana: last resort
    return (3, o)              # other symbols


def read_font() -> list[dict]:
    with FONT_MAP.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    # Append canonical CP932 cells above the original table's last code.
    # Their ascending order preserves native code-table -> bitmap indices.
    for code in range(0xE8F3, 0xFCFD):
        raw = code.to_bytes(2, 'big')
        if not (0x40 <= raw[1] <= 0xFC and raw[1] != 0x7F):
            continue
        try:
            ch = raw.decode('cp932')
            if len(ch) != 1 or ch.encode('cp932') != raw:
                continue
        except UnicodeError:
            continue
        rows.append(dict(index=len(rows), char=ch, note=f'sjis={code:04X}'))
    return rows


def read_existing(path: Path) -> dict[str, int]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["char"]: int(r["slot_index"]) for r in csv.DictReader(fh)
                if r.get("char")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-aggregate", action="store_true",
                    help="read work/build/translations.csv")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--reset", action="store_true",
                    help="discard an existing charset-plan.csv and re-assign")
    args = ap.parse_args()

    texts = read_texts(args.from_aggregate)
    if not texts:
        raise SystemExit("no translations found")

    occ = Counter(ch for line in texts for ch in CONTROL_TAG.sub("", line))
    half = {c for c in occ if is_halfwidth(c)}
    slot_chars = set(occ) | {'　'}
    occ['　'] += 1  # native padding must always remain a blank glyph

    font = read_font()
    by_index = {int(r["index"]): r for r in font}
    prefix = {by_index[i]["char"] for i in range(HAN_START)}

    han = [c for c in slot_chars if is_han(c)]
    symbols = [c for c in slot_chars if not is_han(c)]
    keep_prefix = [c for c in symbols if c in prefix]      # glyph unchanged
    to_place = [c for c in han] + [c for c in symbols if c not in prefix]

    han_slots = [i for i in range(HAN_START, len(font))
                 if len(by_index[i]["char"]) == 1]
    borrow_slots = sorted(
        (i for i in range(HAN_START) if by_index[i]["char"] not in slot_chars),
        key=lambda i: borrow_rank(by_index[i]["char"]))

    args.out_dir.mkdir(parents=True, exist_ok=True)
    plan_path = args.out_dir / "charset-plan.csv"
    existing = {} if args.reset else read_existing(plan_path)

    # Kanji first (so 0257 onwards is Chinese text, not punctuation), then
    # the few symbols that have no original slot.  Frequency order within
    # each group; every existing slot decision is kept.
    ranked = (sorted(han, key=lambda c: (-occ[c], c))
              + sorted((c for c in symbols if c not in prefix),
                       key=lambda c: (-occ[c], c)))
    assigned: dict[str, int] = {}
    used_slots: set[int] = set()
    for ch in ranked:
        slot = existing.get(ch)
        if slot is not None and slot in han_slots + borrow_slots \
                and slot not in used_slots and len(by_index[slot]["char"]) == 1:
            assigned[ch] = slot
            used_slots.add(slot)
    pool = [i for i in han_slots + borrow_slots if i not in used_slots]
    for ch in ranked:
        if ch in assigned:
            continue
        if not pool:
            raise SystemExit(f"out of font slots while placing {ch!r}")
        slot = pool.pop(0)
        assigned[ch] = slot
        used_slots.add(slot)

    # Slot conflict with characters that keep their original glyph.
    kept_slots = {int(r["index"]) for r in font if r["char"] in keep_prefix}
    if kept_slots & used_slots:
        raise SystemExit("internal error: borrowed a slot still in use")

    rows = []
    order = 0
    for ch in ranked:
        slot = assigned[ch]
        src = by_index[slot]
        zone = "extended" if slot >= FONT_SLOTS else ("han" if slot >= HAN_START else "borrow")
        rows.append({
            "order": order, "char": ch, "unicode": f"U+{ord(ch):04X}",
            "occurrences": occ[ch], "class": glyph_class(ch),
            "slot_index": slot, "sjis": src["note"].replace("sjis=", ""),
            "reuse": src["char"], "zone": zone,
        })
        order += 1
    for ch in sorted(keep_prefix, key=lambda c: -occ[c]):
        slot = next(i for i in range(HAN_START) if by_index[i]["char"] == ch)
        rows.append({
            "order": order, "char": ch, "unicode": f"U+{ord(ch):04X}",
            "occurrences": occ[ch], "class": glyph_class(ch),
            "slot_index": slot, "sjis": by_index[slot]["note"].replace("sjis=", ""),
            "reuse": ch, "zone": "prefix-keep",
        })
        order += 1

    fields = ["order", "char", "unicode", "occurrences", "class",
              "slot_index", "sjis", "reuse", "zone"]
    with plan_path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    with (args.out_dir / "code-map.csv").open(
            "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["char", "reuse"])
        for r in rows:
            if r["zone"] != "prefix-keep" and not is_halfwidth(r['char']):
                w.writerow([r["char"], r["reuse"]])

    count = max(FONT_SLOTS, max(int(r['slot_index']) for r in rows) + 1)
    codes = [int(by_index[i]['note'].replace('sjis=', ''), 16) for i in range(count)]
    import bisect
    import struct
    (args.out_dir / 'shared-codes.bin').write_bytes(struct.pack(f'>{count}H', *codes))
    buckets = [bisect.bisect_left(codes, lead << 8) for lead in range(0x81, 0x100)]
    (args.out_dir / 'shared-buckets.bin').write_bytes(struct.pack(f'>{len(buckets)}H', *buckets))

    borrowed = [r for r in rows if r["zone"] == "borrow"]
    extended = [r for r in rows if r["zone"] == "extended"]
    in_han = sum(r['zone'] == 'han' for r in rows)
    original_han_slots = sum(i < FONT_SLOTS for i in han_slots)
    L = [
        "Marica 字库槽位分配（全量重绘）",
        f"汉字区 : {HAN_START}-{FONT_SLOTS - 1}"
        f"（{original_han_slots} 个可分配）",
        f"前缀区 : 0-{HAN_START - 1}（保留原字形）",
        "",
        f"需放置字符      : {len(to_place)}"
        f"（汉字 {len(han)} + 新符号 {len(symbols) - len(keep_prefix)}）",
        f"  放入汉字区    : {in_han}",
        f"  DRAM 扩展槽   : {len(extended)}（总槽位 {count}）",
        f"  借前缀空闲槽  : {len(borrowed)}",
        f"  前缀区沿用    : {len(keep_prefix)}",
        "",
        "借用的前缀槽：",
    ]
    for r in borrowed:
        L.append(f"  idx {r['slot_index']:4d}  {r['sjis']}  "
                 f"原字形 {r['reuse']}  ->  {r['char']}")
    L += [
        "",
        f"码表条目 : {len(to_place)}（code-map.csv）",
        "分配为快照：重跑保留已有 char->slot，只在末尾追加新字符。",
    ]
    (args.out_dir / "font-plan.txt").write_text("\n".join(L) + "\n",
                                                encoding="utf-8")

    print(f"Placed             : {len(to_place)}")
    print(f"  in kanji zone    : {in_han}")
    print(f"  extended DRAM    : {len(extended)} (total slots {count})")
    print(f"  borrowed prefix  : {len(borrowed)}")
    print(f"Prefix glyphs kept : {len(keep_prefix)}")
    print(f"Unused kanji slots : {original_han_slots - in_han}")
    print(f"Output             : {plan_path}")
    if len(borrowed) > 57:
        print("WARNING: borrowing more than the 57 non-kana prefix slots - "
              "kana glyphs are being overwritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
