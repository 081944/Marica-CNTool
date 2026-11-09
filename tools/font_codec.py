"""Reversible 16x14 1bpp glyph codec for the Marica font bank.

Byte layout (verified against the disc; see docs/rom-structure.md):

    glyph = 28 bytes = 14 rows x 2 bytes, top row first
    row r = (glyph[2*r] << 8) | glyph[2*r+1]
    pixel (r, c) = (row >> (15 - c)) & 1      # MSB is the LEFTMOST pixel
    glyph[2*r]     -> columns 0..7  of row r
    glyph[2*r + 1] -> columns 8..15 of row r

    Rows 0 and 13 are blank padding; the inked glyph occupies rows 1..12.
    Consecutive glyphs are 28 bytes apart, i.e. there are NO 16-row glyphs.
    Reading this bank as 32-byte 16x16 glyphs shifts every subsequent glyph
    by 2 rows and produces the "top half of one char + bottom half of the
    next" artefact. Do not change GLYPH_BYTES without re-running
    ``infer_step`` against the disc.

This module is the single source of truth for both extraction and reinsertion.
`decode_rows` and `encode_rows` are exact inverses; `verify_bank` asserts that
for every glyph slot, and `check_alignment` / `infer_step` detect a wrong
stride or a wrong phase so a future repacker cannot silently scramble the font.
"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

from PIL import Image

GLYPH_W = 16
GLYPH_H = 14
ROW_BYTES = GLYPH_W // 8          # 2
GLYPH_BYTES = ROW_BYTES * GLYPH_H  # 28

# Rows 0 and 13 of every real glyph are blank. This is the strongest
# measurable signature of the correct stride: with 28-byte steps it holds
# for 100% of the bank, with any other stride it collapses to ~20%.
BLANK_EDGE_ROWS = (0, GLYPH_H - 1)


def decode_rows(block: bytes) -> list[int]:
    """28 raw bytes -> 14 row bitmasks (bit 15 = leftmost pixel)."""
    if len(block) != GLYPH_BYTES:
        raise ValueError(f"glyph must be {GLYPH_BYTES} bytes, got {len(block)}")
    return [(block[r * ROW_BYTES] << 8) | block[r * ROW_BYTES + 1]
            for r in range(GLYPH_H)]


def encode_rows(rows: list[int]) -> bytes:
    """14 row bitmasks -> 28 raw bytes. Exact inverse of decode_rows."""
    if len(rows) != GLYPH_H:
        raise ValueError(f"glyph must have {GLYPH_H} rows, got {len(rows)}")
    out = bytearray(GLYPH_BYTES)
    for r, row in enumerate(rows):
        row &= 0xFFFF
        out[r * ROW_BYTES] = row >> 8
        out[r * ROW_BYTES + 1] = row & 0xFF
    return bytes(out)


def pixel(rows: list[int], r: int, c: int) -> int:
    return (rows[r] >> (GLYPH_W - 1 - c)) & 1


def set_pixel(rows: list[int], r: int, c: int, on: bool) -> None:
    mask = 1 << (GLYPH_W - 1 - c)
    if on:
        rows[r] |= mask
    else:
        rows[r] &= ~mask & 0xFFFF


def to_image(block: bytes, scale: int = 1) -> Image.Image:
    """Render one glyph as a 16*scale x 14*scale grayscale image (0/255)."""
    rows = decode_rows(block)
    img = Image.new("L", (GLYPH_W * scale, GLYPH_H * scale), 255)
    px = img.load()
    for r in range(GLYPH_H):
        for c in range(GLYPH_W):
            if pixel(rows, r, c):
                for dy in range(scale):
                    for dx in range(scale):
                        px[c * scale + dx, r * scale + dy] = 0
    return img


def from_image(img: Image.Image, scale: int = 1) -> bytes:
    """Inverse of to_image: read back a scaled 1bpp glyph image."""
    src = img.convert("L")
    rows = [0] * GLYPH_H
    for r in range(GLYPH_H):
        for c in range(GLYPH_W):
            # sample the centre of each scaled pixel
            v = src.getpixel((c * scale + scale // 2, r * scale + scale // 2))
            if v < 128:
                rows[r] |= 1 << (GLYPH_W - 1 - c)
    return encode_rows(rows)


def infer_step(data: bytes, offset: int, sample: int = 800,
               candidates: tuple[int, ...] = (24, 26, 28, 30, 32, 34, 36)) -> dict:
    """Empirically confirm the glyph stride from the disc bytes.

    For each candidate step, measure how often the first and last 2-byte row
    of a slot are both blank. The true stride (28) scores 1.0; a wrong stride
    scores ~0.2. Also tests phase so a shifted start is caught.
    """
    scores: dict[int, float] = {}
    for step in candidates:
        n = ok = 0
        for g in range(60, 60 + sample):
            p = offset + g * step
            if p + step > len(data):
                break
            n += 1
            if data[p] == 0 and data[p + 1] == 0 and \
               data[p + step - 2] == 0 and data[p + step - 1] == 0:
                ok += 1
        scores[step] = round(ok / max(n, 1), 4)
    best = max(scores, key=lambda k: scores[k])
    return {
        "scores": scores,
        "best_step": best,
        "best_score": scores[best],
        "confirmed": best == GLYPH_BYTES and scores[best] >= 0.99,
    }


def check_alignment(bank: bytes) -> dict:
    """Detect a wrong stride / phase that would corrupt reinsertion.

    ``edge_blank_ratio`` must be >= 0.99. ``multi_ink_run_glyphs`` counts
    glyphs whose inked rows are split into 2+ separated bands - a hallmark of
    half-glyph phase error. ``mid_seam_ratio`` is kept for compatibility but
    is NOT a reliable stride test (it was misleading in an earlier revision).
    """
    if len(bank) % GLYPH_BYTES:
        raise ValueError("bank size is not a multiple of the glyph size")
    n = len(bank) // GLYPH_BYTES
    bad = []
    edge_blank = 0
    multi_run = 0
    blank = 0
    ink_rows = []
    for i in range(n):
        block = bank[i * GLYPH_BYTES:(i + 1) * GLYPH_BYTES]
        rows = decode_rows(block)
        if encode_rows(rows) != block:
            bad.append(i)
        if rows[0] == 0 and rows[-1] == 0:
            edge_blank += 1
        ink = [bool(v) for v in rows]
        runs = sum(1 for k, v in enumerate(ink) if v and (k == 0 or not ink[k - 1]))
        if runs >= 2:
            multi_run += 1
        if not any(ink):
            blank += 1
        ink_rows.append(sum(ink))
    return {
        "glyphs": n,
        "roundtrip_failures": bad,
        "roundtrip_ok": not bad,
        "edge_blank_ratio": round(edge_blank / max(n, 1), 4),
        "multi_ink_run_glyphs": multi_run,
        "multi_ink_run_ratio": round(multi_run / max(n, 1), 4),
        "blank_glyphs": blank,
        "ink_rows_avg": round(sum(ink_rows) / max(n, 1), 2),
        "alignment_ok": not bad and edge_blank / max(n, 1) >= 0.99,
    }


# Backwards-compatible name used by check-assets.py / extract-font.py.
def verify_bank(bank: bytes) -> dict:
    result = check_alignment(bank)
    result["mid_seam_ratio"] = None  # retired: not a valid stride test
    return result


# ---------------------------------------------------------------------------
# Code table: Shift-JIS code -> glyph index
#
# The game ships this conversion as PLAIN DATA, not as code logic.  Word N of
# the table is the Shift-JIS code drawn by glyph slot N of font-16x14.bin.
# There is nothing to reverse engineer and no pixel matching is involved.
#
# Do not reintroduce the old "mapping pending / needs disassembly" claim.  The
# table was located by searching the disc for the already-identified code of
# idx 512 (`軽` = 0x8C79); the ascending run around it has exactly 1377 words.
# ---------------------------------------------------------------------------

CODE_TABLE_FILE = "SEN.BIN"
CODE_TABLE_OFFSET = 0x630E8
CODE_TABLE_COUNT = 1377
CODE_TABLE_FIRST = 0x8140
CODE_TABLE_LAST = 0xE8F2
CODE_TABLE_ANCHORS = {
    0: 0x8140,     # 　 (full-width space)
    32: 0x8250,    # １
    41: 0x8260,    # Ａ
    93: 0x829F,    # ぁ
    176: 0x8343,   # イ
    256: 0x8757,   # Ⅳ
    512: 0x8C79,   # 軽  <- the anchor used to find the table
    1376: 0xE8F2,  # 頸
}


def read_code_table(disc_root) -> list[int]:
    """Read and fully validate the disc's SJIS -> glyph-index table.

    `disc_root` is the directory containing the unpacked disc files (normally
    `unpacked/japan`).  Validation covers size, strict monotonicity, known
    anchor words and CP932 decodability of every single entry.
    """
    import struct

    path = Path(disc_root) / CODE_TABLE_FILE
    data = path.read_bytes()
    end = CODE_TABLE_OFFSET + CODE_TABLE_COUNT * 2
    if len(data) < end:
        raise ValueError(f"{CODE_TABLE_FILE} too short for the code table "
                         f"(need {end} bytes, got {len(data)})")
    words = [struct.unpack_from(">H", data, CODE_TABLE_OFFSET + 2 * i)[0]
             for i in range(CODE_TABLE_COUNT)]
    if not all(words[i] < words[i + 1] for i in range(CODE_TABLE_COUNT - 1)):
        raise ValueError("font code table is not strictly ascending")
    if words[0] != CODE_TABLE_FIRST or words[-1] != CODE_TABLE_LAST:
        raise ValueError(f"code table range unexpected: "
                         f"{words[0]:04X}..{words[-1]:04X}")
    for index, expected in CODE_TABLE_ANCHORS.items():
        if words[index] != expected:
            raise ValueError(f"code table anchor {index} = {words[index]:04X}, "
                             f"expected {expected:04X}")
    for word in words:
        try:
            code_to_char(word)
        except UnicodeDecodeError as exc:
            raise ValueError(f"code table word {word:04X} is not CP932: {exc}") from exc
    return words


def code_to_char(word: int) -> str:
    """Decode one big-endian Shift-JIS code word to its Unicode text.

    Normally one character.  idx 1372 (0xB8D8) deliberately decodes to the
    two half-width kana `ｸﾘ`: the font slot holds a single 16x14 ligature
    drawn as two narrow kana side by side.  This is expected, not a bad code.
    """
    return bytes((word >> 8, word & 0xFF)).decode("cp932")


def glyph_class(char: str) -> str:
    """Broad character class, used to reason about reusable code slots."""
    def one(c: str) -> str:
        o = ord(c)
        if 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF:
            return "kanji"
        if 0x3040 <= o <= 0x309F:
            return "hiragana"
        if 0x30A0 <= o <= 0x30FF or 0xFF66 <= o <= 0xFF9F:
            return "katakana"
        if 0xFF10 <= o <= 0xFF19 or 0x30 <= o <= 0x39:
            return "digit"
        if (0xFF21 <= o <= 0xFF3A or 0xFF41 <= o <= 0xFF5A
                or 0x41 <= o <= 0x5A or 0x61 <= o <= 0x7A):
            return "latin"
        return "punct-symbol"

    if not char:
        return "unknown"
    kinds = {one(c) for c in char}
    return kinds.pop() if len(kinds) == 1 else "mixed:" + "+".join(sorted(kinds))


def code_table_meta(words: list[int]) -> dict:
    """Metadata fragment describing the resolved mapping."""
    classes = Counter(glyph_class(code_to_char(w)) for w in words)
    return {
        "code_mapping": (
            "RESOLVED - plain disc data, not code logic. Word N of "
            "SEN.BIN@0x630E8 is the Shift-JIS code drawn by glyph slot N of "
            "font-16x14.bin. See code_table. Verified against contact sheets "
            "and the text catalogue. The earlier PENDING note (MS Gothic pixel "
            "matching / renderer disassembly / manual labelling) is obsolete."
        ),
        "code_table": {
            "file": f"unpacked/japan/{CODE_TABLE_FILE}",
            "offset": f"0x{CODE_TABLE_OFFSET:X}",
            "entry_size": 2,
            "byte_order": "big-endian",
            "encoding": "cp932 (Shift-JIS)",
            "count": len(words),
            "first": f"0x{words[0]:04X}",
            "last": f"0x{words[-1]:04X}",
            "strictly_ascending": True,
            "definition": "tools/font_codec.py:read_code_table",
            "generated_by": ("font_codec.apply_code_map(), called by both "
                             "tools/build-font-map.py and tools/extract-font.py"),
            "verification": (
                "idx 512-527 decode to 軽頚劇撃欠決結血月件健券剣嫌建拳, "
                "matching font-sheet-002.png; idx 0-31 punctuation, 32-40 "
                "full-width digits, 41-92 full-width Latin, 93+ kana. "
                "982 of 1038 distinct text codes are in the table; the other "
                "56 come only from SEN_DATA literal segments and are graphics "
                "noise, not structured dialogue."
            ),
            "class_counts": dict(sorted(classes.items())),
            "special_entries": {
                "1372": ("0xB8D8 decodes to the two half-width kana 'ｸﾘ'; "
                         "this slot holds one 16x14 ligature drawn as two "
                         "narrow kana, so a 2-character mapping is correct.")
            },
            "supersedes": (
                "font-meta.json code_mapping='PENDING - custom glyph index "
                "order ... confirm via renderer disassembly' and the matching "
                "claims in docs/rom-structure.md, docs/extraction-workflow.md, "
                "docs/reverse-engineering-workflow.md and README.md."
            ),
        },
        "ascii_region": (
            "idx 0-31 full-width punctuation/symbols (ends with ０), "
            "32-40 １-９, 41-66 Ａ-Ｚ, 67-92 ａ-ｚ, 93-175 hiragana plus "
            "ァアィ, 176-255 katakana plus ⅡⅢ, 256 Ⅳ, 257+ kanji. "
            "Derived from the code table, not from visual guessing; the old "
            "note saying 'half-width 1-9 / A-Z' was imprecise."
        ),
    }


def apply_code_map(disc_root, font_dir) -> tuple[dict, dict]:
    """Backfill both font CSVs from the disc table.

    Returns (metadata fragment for font-meta.json, statistics).  Idempotent.
    Called by both `tools/extract-font.py` and `tools/build-font-map.py`, so
    re-running extraction can never revert the mapping to blank/PENDING.
    """
    disc_root, font_dir = Path(disc_root), Path(font_dir)
    words = read_code_table(disc_root)

    map_path = font_dir / "font-map.csv"
    with map_path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"empty {map_path}; run tools/extract-font.py first")
    fields = list(rows[0].keys())
    if "char" not in fields or "note" not in fields:
        raise ValueError(f"{map_path} lacks char/note columns")

    filled = 0
    for row in rows:
        index = int(row["index"])
        if index < len(words):
            row["char"] = code_to_char(words[index])
            row["note"] = f"sjis=0x{words[index]:04X}"
            filled += 1
        else:
            # --full-bank probing rows beyond the real 1377-slot bank.
            row["char"] = ""
            row["note"] = "no code table entry (probe row beyond 1377)"
    with map_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    template_path = font_dir / "font-code-template.csv"
    with template_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["index", "char", "sjis", "note"])
        for row in rows:
            index = int(row["index"])
            if index < len(words):
                char = code_to_char(words[index])
                writer.writerow([index, char, f"0x{words[index]:04X}",
                                 glyph_class(char)])
            else:
                writer.writerow([index, "", "", "no code table entry"])

    stats = {
        "table_entries": len(words),
        "map_rows": len(rows),
        "filled": filled,
        "beyond_table": len(rows) - filled,
        "class_counts": dict(sorted(Counter(
            glyph_class(code_to_char(w)) for w in words).items())),
    }
    return code_table_meta(words), stats
