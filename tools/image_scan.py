"""Scan helpers for Marica's on-disc LHA/LZ5 resources.

Everything here works on bytes already extracted into ``unpacked/japan``: no
emulator, no VRAM dump.  The job of this module is to answer three questions
with evidence instead of guesses:

1. Is a decompressed resource shaped like an indexed picture?
2. How wide is it (row stride), and therefore how tall?
3. Which 512-byte BGR555 palette block in the same container serves it?

The layout that makes question 3 answerable was measured on
``SEN/MRCTAIKI.DAT`` and ``SEN/B01/*.DAT``::

    [file/block header][512B palette]*N [LHA entry][LHA entry]...

so palettes are the 512-byte units that sit before the first entry, plus any
512-byte unit directly in front of an entry that follows a payload.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

# Saturn viewports this game actually uses.  A decompressed size equal to one
# of these (width * height) is strong evidence for a full 8bpp picture.
VIEWPORTS: tuple[tuple[int, int], ...] = (
    (320, 240), (320, 224), (320, 208), (320, 192),
    (256, 256), (256, 224), (256, 192), (256, 128),
    (512, 256), (512, 224), (640, 240), (640, 224),
    (384, 224), (352, 240), (288, 224),
)
VIEWPORT_BY_SIZE: dict[int, list[tuple[int, int]]] = {}
for _w, _h in VIEWPORTS:
    VIEWPORT_BY_SIZE.setdefault(_w * _h, []).append((_w, _h))

PALETTE_BYTES = 512
PALETTE_ENTRIES = 256


def bgr555_words(block: bytes) -> tuple[int, ...]:
    return struct.unpack_from(">%dH" % PALETTE_ENTRIES, block, 0)


def word_to_rgb(word: int) -> tuple[int, int, int]:
    """Saturn CRAM word is ``0BBBBBGGGGGRRRRR``: red in the *low* five bits.

    Getting this backwards swaps red and blue, which turns the gold title
    lettering red and the daylight sky grey.  Verified against a title-screen
    capture (``Press Start Button`` screen) before changing.
    """
    return ((word & 31) * 255 // 31,
            ((word >> 5) & 31) * 255 // 31,
            ((word >> 10) & 31) * 255 // 31)


@dataclass(frozen=True)
class PaletteGuess:
    offset: int
    distinct: int
    smoothness: float
    black: int

    @property
    def non_black(self) -> int:
        return PALETTE_ENTRIES - self.black


def measure_palette(block: bytes) -> PaletteGuess:
    words = bgr555_words(block)
    step = 0
    for i in range(1, PALETTE_ENTRIES):
        a, b = words[i - 1], words[i]
        step += (abs(((a >> 10) & 31) - ((b >> 10) & 31))
                 + abs(((a >> 5) & 31) - ((b >> 5) & 31))
                 + abs((a & 31) - (b & 31)))
    black = sum(1 for word in words if word & 0x7FFF == 0)
    return PaletteGuess(0, len(set(words)), round(step / (PALETTE_ENTRIES - 1), 3), black)


def looks_like_palette(block: bytes) -> bool:
    """Reject zero fill, uniform ramps and code data.

    Real palettes in this game have 48+ distinct colours and neighbouring
    entries that stay close (measured range 3.5-22.5).  Random code windows
    score 245+ distinct with smoothness above 25, so the two thresholds
    separate cleanly on the samples we can name.
    """
    if len(block) < PALETTE_BYTES:
        return False
    guess = measure_palette(block)
    if guess.distinct < 40 or guess.black == PALETTE_ENTRIES:
        return False
    return guess.smoothness <= 24.0


def palette_candidates(data: bytes, entry_offsets: list[int], first_entry: int,
                       limit_before_entry: int = 0x10000) -> list[PaletteGuess]:
    """Collect 512-byte palette candidates that precede an entry.

    Two positions are considered: 512-byte units inside the container header
    (everything before the first entry) and the block immediately in front of
    each entry.  Offsets are absolute file offsets.  ``TITLE.BIN`` stores its
    title palette 0xA00 bytes before the resource, so the header window has to
    be generous; false positives are removed later by :func:`score_palette`.
    """
    offsets: list[int] = []
    header_end = min(first_entry, limit_before_entry + PALETTE_BYTES)
    for offset in range(0, max(0, header_end - PALETTE_BYTES) + 1, PALETTE_BYTES):
        offsets.append(offset)
    for entry in entry_offsets:
        if entry >= PALETTE_BYTES:
            offsets.append(entry - PALETTE_BYTES)
    seen: set[int] = set()
    out: list[PaletteGuess] = []
    for offset in offsets:
        if offset in seen or offset < 0 or offset + PALETTE_BYTES > len(data):
            continue
        seen.add(offset)
        block = data[offset:offset + PALETTE_BYTES]
        if not looks_like_palette(block):
            continue
        guess = measure_palette(block)
        out.append(PaletteGuess(offset, guess.distinct, guess.smoothness, guess.black))
    out.sort(key=lambda guess: guess.offset)
    return out


def score_palette(block: bytes, index_histogram: dict[int, int], max_index: int) -> float:
    """How well a palette block matches an index image.

    A picture that only uses indices ``0..max_index`` is normally paired with a
    palette whose entries beyond that range are unused (black).  The score is
    "coverage of the used range" minus "colour in the unused range", so a
    palette sized for a different picture loses.
    """
    words = bgr555_words(block)
    needed = max_index + 1
    if needed <= 0:
        return -1.0
    used_span = sum(1 for i in range(needed) if words[i] & 0x7FFF)
    used_weight = sum(index_histogram.get(i, 0) for i in range(needed))
    if used_weight == 0:
        return -1.0
    # Weight coverage by how often each index actually appears.
    weighted = sum(index_histogram[i] for i in range(needed) if words[i] & 0x7FFF) / used_weight
    tail = PALETTE_ENTRIES - needed
    tail_colour = (sum(1 for i in range(needed, PALETTE_ENTRIES) if words[i] & 0x7FFF) / tail
                   if tail else 0.0)
    return round(weighted - 0.5 * tail_colour, 4)


def neighbour_pairs(pixels: bytes, width: int, height: int, step: int = 2) -> dict:
    """Histogram of horizontally/vertically adjacent index pairs.

    Sampling every ``step`` pixels keeps this cheap; the pair histogram is all
    :func:`smoothness_from_pairs` needs to score any number of palettes.
    """
    pairs: dict[tuple[int, int], int] = {}
    for y in range(0, height, step):
        row = y * width
        for x in range(0, width - 1, step):
            a, b = pixels[row + x], pixels[row + x + 1]
            pairs[(a, b)] = pairs.get((a, b), 0) + 1
    for y in range(0, height - 1, step):
        row = y * width
        for x in range(0, width, step):
            a, b = pixels[row + x], pixels[row + width + x]
            pairs[(a, b)] = pairs.get((a, b), 0) + 1
    return pairs


def smoothness_from_pairs(pairs: dict, palette: list[tuple[int, int, int]]) -> float:
    """Mean colour distance between neighbouring pixels under a palette.

    The correct palette is the one that makes a picture locally coherent; the
    wrong block from a different picture produces the rainbow-shift artifact
    visible in the previews.  Measured on ``BBG043.CS``: 1.97 with the right
    palette, 18.86 with the neighbouring one.
    """
    total = 0
    count = 0
    for (a, b), hits in pairs.items():
        ca, cb = palette[a], palette[b]
        total += hits * (abs(ca[0] - cb[0]) + abs(ca[1] - cb[1]) + abs(ca[2] - cb[2]))
        count += hits
    return total / count if count else 999.0


def row_step_delta(data: bytes, width: int, rows: int = 96) -> float:
    """Mean absolute difference between neighbouring rows at a given stride."""
    total = len(data) // width
    if total < 3:
        return 999.0
    limit = min(total - 1, rows)
    acc = 0
    for row in range(limit):
        a = data[row * width:(row + 1) * width]
        b = data[(row + 1) * width:(row + 2) * width]
        acc += sum(abs(x - y) for x, y in zip(a, b))
    return acc / (limit * width)


def infer_width(data: bytes, expected: int) -> tuple[int, int, float, bool]:
    """Return ``(width, height, row_delta, confirmed)`` for a pixel array.

    ``confirmed`` is True only when the stride test favours the width by a
    clear margin over every other candidate that divides the payload.
    """
    candidates = [w for w, h in VIEWPORTS if w * h == len(data)]
    if expected:
        candidates.insert(0, expected)
    candidates = sorted(set(c for c in candidates if c and len(data) % c == 0 and len(data) // c >= 8))
    if not candidates:
        return 0, 0, 999.0, False
    scored = sorted((row_step_delta(data, width), width) for width in candidates)
    best_delta, best_width = scored[0]
    runner = scored[1][0] if len(scored) > 1 else 999.0
    confirmed = best_delta <= 0.85 * runner
    return best_width, len(data) // best_width, best_delta, confirmed


def stats(data: bytes) -> dict[str, float | int]:
    distinct = len(set(data))
    histogram: dict[int, int] = {}
    for value in data:
        histogram[value] = histogram.get(value, 0) + 1
    top = max(histogram.values()) / len(data) if data else 0.0
    return {"distinct": distinct, "max_index": max(data) if data else 0,
            "zero_ratio": round(histogram.get(0, 0) / len(data), 4) if data else 0.0,
            "top_value_ratio": round(top, 4), "histogram": histogram}


def read_entry_bytes(disc_root: Path, rel: str) -> bytes:
    return (disc_root / rel).read_bytes()
