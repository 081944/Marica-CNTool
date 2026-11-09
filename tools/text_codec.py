"""Text codec for Marica .DAT containers.

Reusable by extraction, verification and (later) reinsertion tools. Kept in a
separate importable module so CLI scripts can use hyphenated names like the
reference project does.
"""
from __future__ import annotations

import bisect
import re
import struct

RECORD = re.compile(rb"\x00\x01\x00[\x02-\xf0]")
CHOICE_RECORD = re.compile(rb"\x00\x02\x00[\x02-\xf0]")
SJIS_RUN = re.compile(
    rb"(?:[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc]|[\x20-\x7e]|[\xa1-\xdf]){6,}"
)
LITERAL_RUN = re.compile(
    rb"(?:[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc]|[\x20-\x7e]|[\xa1-\xdf]){4,}"
)
# Two/three-character records (place names, status labels, battle-template
# subjects) are real text.  The {4,} floor silently dropped 34 of them; see
# work/text/catalog/export-audit.txt.  Enabled for the in-region scan only.
SHORT_LITERAL_RUN = re.compile(
    rb"(?:[\x81-\x9f\xe0-\xfc][\x40-\x7e\x80-\xfc]|[\x20-\x7e]|[\xa1-\xdf]){2,}"
)
KANA = re.compile(r"[\u3040-\u30ff]")
JP_PUNCT = "　、。！？・ー「」『』：；〜"

# SEN_DATA.DAT plain-text region, measured on the disc (see check-assets.py):
#   * the last real literal ends at 0x9944, closed by a `00 1b 01` delimiter;
#   * 0x9947-0xA006 is a 1,728-byte zero pad;
#   * 0xA007 onward is a 32-bit big-endian offset table, then packed graphics.
# The original 0xC000 upper bound reached into that graphics data and produced
# 74 fake "text" rows (compressed bytes that happen to decode as CP932).
# Never widen SEN_LITERAL_HI without re-checking the padding and the offset
# table. SEN_LITERAL_SCAN_HI is only used to archive the excluded noise.
SEN_LITERAL_LO = 0x4000
SEN_LITERAL_HI = 0x9947
SEN_LITERAL_SCAN_HI = 0xC000

# A graphics island *inside* the plain-text region (export-audit.txt):
#   0x45DD-0x47FF  547-byte zero pad after the last sound-option ui_label
#   0x4800-0x4AFF  tile/index bytes (0x80 is not a legal CP932 lead byte)
#   0x4B00         "代々木" - the 0x14-stride location table starts here
# The old scan paired those bytes as double-byte kanji and produced four bogus
# catalog rows. parse_literal_runs() skips the island by default.
SEN_GRAPHIC_ISLAND_LO = 0x45DD
SEN_GRAPHIC_ISLAND_HI = 0x4B00


def japanese_score(text: str) -> int:
    """Count characters that look like real Japanese text (vs. graphic noise)."""
    return sum(1 for c in text
               if "\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff"
               or c in JP_PUNCT or "\uff01" <= c <= "\uff5e")


def decode_sjis(body: bytes) -> tuple[bool, str, int, int]:
    """Decode a text body; non-text bytes become <XX> tags.

    Returns (ok, text, japanese_char_count, tag_count).
    """
    out: list[str] = []
    jp = tags = 0
    i = 0
    while i < len(body):
        b = body[i]
        if 0x20 <= b <= 0x7E:
            out.append(chr(b))
            i += 1
        elif 0xA1 <= b <= 0xDF:
            out.append(bytes([b]).decode("cp932"))
            jp += 1
            i += 1
        elif (0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC) and i + 1 < len(body):
            t = body[i + 1]
            if 0x40 <= t <= 0x7E or 0x80 <= t <= 0xFC:
                ch = bytes([b, t]).decode("cp932", errors="replace")
                out.append(ch)
                if KANA.match(ch) or "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f":
                    jp += 1
                i += 2
            else:
                out.append(f"<{b:02X}>")
                tags += 1
                i += 1
        else:
            out.append(f"<{b:02X}>")
            tags += 1
            i += 1
    return True, "".join(out), jp, tags


def is_command(nxt: bytes) -> bool:
    return (len(nxt) >= 4 and nxt[0] == 0 and nxt[2] == 0
            and nxt[1] <= 0x0A)


def is_terminator(nxt: bytes) -> bool:
    """`00 FF 00 00 ...` closes the final record of a script block."""
    return len(nxt) >= 4 and nxt[0] == 0 and nxt[1] == 0xFF


def parse_records(data: bytes) -> list[dict]:
    """Return every validated `00 01 00 LL` dialogue record in a .DAT container.

    The record after the text is normally another command.  The last record of
    a block instead ends with `00 FF 00 00`; accept that only for long, clean
    runs (no control tags), otherwise compressed graphics produce false hits.
    """
    records: list[dict] = []
    consumed = -1
    for m in RECORD.finditer(data):
        pos = m.start()
        if pos < consumed:
            continue
        length = struct.unpack_from(">H", data, pos + 2)[0]
        if not (2 <= length <= 240) or pos + 4 + length > len(data):
            continue
        body = data[pos + 4:pos + 4 + length]
        _, text, jp, tags = decode_sjis(body)
        if jp == 0 or tags > max(1, len(body) * 0.12):
            continue
        nxt = data[pos + 4 + length:pos + 8 + length]
        if not is_command(nxt) and not (is_terminator(nxt) and tags == 0
                                        and len(body) >= 12 and jp >= 6):
            continue
        records.append({"offset": pos, "length": length, "original": text,
                        "command": data[pos:pos + 4].hex(" ")})
        consumed = pos + 4 + length
    return records


def parse_choices(data: bytes) -> list[dict]:
    """`00 02 00 LL` multiple-choice labels in FLD/Mxx/MACxxx.DAT.

    A choice group is a run of `00 02` records closed by `00 03 00 06 ...`.
    LL counts the Shift-JIS bytes, exactly like `00 01` dialogue.  The first
    extraction pass recognised only `00 01` and missed this entire class.
    """
    rows: list[dict] = []
    consumed = -1
    for m in CHOICE_RECORD.finditer(data):
        pos = m.start()
        if pos < consumed:
            continue
        length = struct.unpack_from(">H", data, pos + 2)[0]
        if not (4 <= length <= 240) or pos + 4 + length > len(data):
            continue
        body = data[pos + 4:pos + 4 + length]
        try:
            text = body.decode("cp932")
        except UnicodeDecodeError:
            continue
        if japanese_score(text) < 3 or any(ord(c) < 0x20 for c in text):
            continue
        rows.append({"offset": pos, "length": length, "original": text,
                     "command": data[pos:pos + 4].hex(" ")})
        consumed = pos + 4 + length
    return rows


def text_quality(text: str) -> str:
    """Flag literal runs that look like compressed-graphics false positives.

    Pure-kanji runs are ambiguous: the game has real place names written that
    way, so they are marked for review rather than discarded.  Nothing is
    filtered out - the caller decides what to translate.
    """
    if KANA.search(text) or any(c in JP_PUNCT or c.isdigit() for c in text):
        return "readable"
    if re.fullmatch(r"[\u4e00-\u9fff\uff21-\uff3a\uff41-\uff5a\s]+", text):
        return "review"
    return "suspect"


def clean_sjis_strings(data: bytes, record_intervals: list[tuple[int, int]]) -> list[dict]:
    """Audit list of all SJIS-looking strings (includes graphics false positives)."""
    intervals = sorted(record_intervals)
    starts = [iv[0] for iv in intervals]
    rows = []
    for m in SJIS_RUN.finditer(data):
        raw = m.group()
        if len(raw) < 10:
            continue
        try:
            text = raw.decode("cp932")
        except UnicodeDecodeError:
            continue
        jp = japanese_score(text)
        ratio = jp / max(len(text), 1)
        ascii_only = (jp == 0 and re.fullmatch(r"[ -~]{10,}", text)
                      and re.search(r"[A-Za-z]{6,}", text))
        if not ((jp >= 6 and ratio >= 0.7) or ascii_only):
            continue
        k = bisect.bisect_right(starts, m.start()) - 1
        in_record = "yes" if k >= 0 and m.start() < intervals[k][1] else "no"
        rows.append({
            "offset": m.start(), "length": len(raw), "text": text,
            "jp_score": jp, "in_record": in_record,
        })
    return rows


def parse_ui_index(data: bytes) -> list[dict]:
    """First 0x400 bytes of SEN_DATA.DAT: 256 BE pointers to 16-bit word runs.

    Semantics are NOT yet decoded.  They were initially assumed to be glyph
    indices, but the runs contain values up to 0x1201 / 4609, far beyond the
    1377-glyph 16x14 font bank, so that assumption is wrong.  The small values
    look like sprite/tile coordinates and dimensions (a VDP1-style display
    list).  Kept as raw words for later disassembly.
    """
    rows = []
    for i in range(256):
        off = struct.unpack_from(">I", data, i * 4)[0]
        if off == 0xFFFFFFFF or off >= len(data):
            rows.append({"ptr": i, "target": f"0x{off:08x}", "indices": "", "note": "unused"})
            continue
        seq = []
        p = off
        while p + 2 <= len(data) and p < off + 64:
            v = struct.unpack_from(">H", data, p)[0]
            if v == 0xFFFF or (v > 0x1FFF and p != off):
                break
            seq.append(v)
            p += 2
        rows.append({
            "ptr": i, "target": f"0x{off:05x}",
            "indices": " ".join(str(v) for v in seq[:32]),
            "note": "16-bit display-list words - NOT glyph indices (values exceed 1377-font bank); semantics TBD",
        })
    return rows


def parse_ui_labels(data: bytes, lo: int = 0x4000, hi: int = 0xc000) -> list[dict]:
    """`00 1b LL` menu labels in SEN_DATA.DAT.

    LL counts the 2-byte command tail plus the text, so the text is LL-2 bytes.
    These are the only SEN_DATA strings with an explicit length field and are
    therefore the safest ones to reinsert in place.
    """
    rows: list[dict] = []
    for m in re.finditer(rb"\x00\x1b[\x04-\x40]", data[lo:hi]):
        pos = lo + m.start()
        length = data[pos + 2] - 2
        if length < 2 or pos + 3 + length > len(data):
            continue
        body = data[pos + 3:pos + 3 + length]
        try:
            text = body.decode("cp932")
        except UnicodeDecodeError:
            continue
        if japanese_score(text) < 1 or any(ord(c) < 0x20 for c in text):
            continue
        rows.append({"offset": pos, "length": length, "original": text,
                     "command": data[pos:pos + 3].hex(" ")})
    return rows


def parse_literal_runs(data: bytes, lo: int = SEN_LITERAL_LO,
                       hi: int = SEN_LITERAL_HI,
                       exclude: list[tuple[int, int]] | None = None,
                       include_short: bool = False,
                       skip_island: bool = True) -> list[dict]:
    """Plain Shift-JIS runs in SEN_DATA.DAT (mission hints, item names, ...).

    These have no length field: control bytes such as `00 1a 00 1b` delimit
    them. Reinsertion must keep the exact byte length and the delimiter bytes.

    `hi` defaults to the *measured end of the plain-text region*. Scanning past
    it hits packed graphics whose bytes occasionally decode as CP932; pass
    `lo=SEN_LITERAL_HI, hi=SEN_LITERAL_SCAN_HI` to reproduce those rows for
    auditing, but never feed them into the translation catalog.

    `include_short` lowers the token floor from 4 to 2 so that two- and
    three-character records survive. `skip_island` excludes the in-region
    graphics island; pass False (with lo/hi set to the island) to reproduce
    the four archived false positives. Both are off for the out-of-region
    audit scan, keeping the 74-row excluded-noise.csv baseline stable.
    """
    exclude = exclude or []
    pattern = SHORT_LITERAL_RUN if include_short else LITERAL_RUN
    rows: list[dict] = []
    segment = data[lo:hi]
    for m in pattern.finditer(segment):
        pos = lo + m.start()
        if (skip_island
                and SEN_GRAPHIC_ISLAND_LO <= pos < SEN_GRAPHIC_ISLAND_HI):
            continue
        if any(a <= pos < b for a, b in exclude):
            continue
        raw = m.group()
        if len(raw) < 4:
            continue
        try:
            text = raw.decode("cp932")
        except UnicodeDecodeError:
            continue
        if japanese_score(text) < 2:
            continue
        rows.append({"offset": pos, "length": len(raw), "original": text,
                     "command": data[max(0, pos - 6):pos].hex(" "),
                     "after": data[pos + len(raw):pos + len(raw) + 4].hex(" ")})
    return rows


# ---------------------------------------------------------------------------
# Fixed-slot writeback
# ---------------------------------------------------------------------------
# The script stream is compact (0-12 command bytes between records) and several
# MAC files carry absolute BE32 pointers into the text area (e.g. MAC004.DAT
# 0x74-0x88 -> 0x10838..0x1200C).  Changing a record's total slot length would
# shift every downstream offset and silently break those pointers, so writeback
# NEVER touches a length field: each translation is encoded and then padded to
# exactly its original byte slot.  See docs/text-writeback.md.

FULLWIDTH_SPACE = b"\x81\x40"  # U+3000, the game's own blank glyph
HALFWIDTH_SPACE = b"\x20"      # only needed for the odd-length ui_label slots
CONTROL_TAGS = re.compile(r"#[0-9]")


def encode_translation(text: str, code_map: dict[str, str] | None = None) -> bytes:
    """Encode a translation into the bytes actually written to the disc.

    `code_map` maps a Chinese character to the *reused* Japanese character
    whose Shift-JIS code is written in its place (the glyph in that slot is
    later redrawn as the Chinese character).  Without it, the text must be
    directly CP932-encodable - useful for the Japanese/ASCII round-trip test,
    but simplified Chinese will need a code map.
    """
    substituted = "".join(code_map.get(c, c) for c in text) if code_map else text
    try:
        return substituted.encode("cp932")
    except UnicodeEncodeError as exc:
        bad = substituted[exc.start:exc.end]
        raise ValueError(
            f"cannot encode {bad!r} as CP932; simplified Chinese needs a "
            f"--code-map (char -> reused SJIS character)") from exc


def fit_to_slot(payload: bytes, slot: int) -> bytes | None:
    """Pad a translation to exactly `slot` bytes, or None if it is too long.

    Both shorter and longer translations are handled here, as long as they fit
    the original slot.  Padding uses the game's own fullwidth space; a single
    ASCII space covers the rare odd-length ui_label slot.
    """
    if len(payload) > slot:
        return None
    rest = slot - len(payload)
    out = bytearray(payload)
    out += FULLWIDTH_SPACE * (rest // 2)
    if rest % 2:
        out += HALFWIDTH_SPACE
    return bytes(out)


def control_tags(text: str) -> set[str]:
    """Inline emphasis markers such as `#1` / `#0` that a translation must keep."""
    return set(CONTROL_TAGS.findall(text))
