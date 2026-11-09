"""LArc ``-lz5-`` codec used by the LHA resource entries in Marica.

Reference implementation: Lhasa ``lib/lz5_decoder.c`` (ISC, Simon Howard),
vendored by OpenMPT.  The algorithm is a byte-oriented LZSS:

* 4096-byte ring buffer seeded with the fixed "LArc image";
* cursor starts at ``4096 - 18``;
* commands are grouped in runs of eight, prefixed by a bitmap byte read
  least-significant-bit first;
* set bit  -> one literal byte;
* clear bit -> two bytes ``lo, hi``:
  ``start = ((hi & 0xF0) << 4) | lo`` (12-bit absolute ring index),
  ``length = (hi & 0x0F) + 3`` (3..18).

Copies read the ring *live*: a copy whose source window overlaps the write
cursor reproduces bytes written by that same copy (the classic LZ run-length
idiom).  The encoder simulates this exactly so that re-packing is byte-safe.
"""

from __future__ import annotations

RING_SIZE = 4096
START_OFFSET = 18
THRESHOLD = 3
MAX_MATCH = 15 + THRESHOLD


def initial_ring() -> bytearray:
    ring = bytearray()
    for value in range(256):
        ring.extend(bytes((value,)) * 13)
    ring.extend(range(256))
    ring.extend(255 - i for i in range(256))
    ring.extend(bytes(128))
    ring.extend(b" " * 110)
    ring.extend(bytes(START_OFFSET))
    assert len(ring) == RING_SIZE
    return ring


def decode(data: bytes, expected_size: int) -> bytes:
    """Decompress one ``-lz5-`` payload to exactly ``expected_size`` bytes.

    Reject truncated streams instead of silently synthesizing tail pixels.
    """
    ring = initial_ring()
    pos = RING_SIZE - START_OFFSET
    out = bytearray()
    src = 0
    n = len(data)

    def emit(value: int) -> None:
        nonlocal pos
        out.append(value)
        ring[pos] = value
        pos = (pos + 1) % RING_SIZE

    while src < n and len(out) < expected_size:
        bitmap = data[src]
        src += 1
        for bit in range(8):
            if bitmap & (1 << bit):
                if src >= n:
                    break
                emit(data[src])
                src += 1
            else:
                if src + 1 >= n:
                    break
                lo, hi = data[src], data[src + 1]
                src += 2
                start = ((hi & 0xF0) << 4) | lo
                length = (hi & 0x0F) + THRESHOLD
                for k in range(length):
                    emit(ring[(start + k) % RING_SIZE])
            if len(out) >= expected_size:
                break

    if len(out) < expected_size:
        raise ValueError(f'Truncated LZ5 stream: decoded {len(out)} of {expected_size} bytes')
    return bytes(out[:expected_size])


def encode(raw: bytes, lazy: bool = True) -> bytes:
    """Greedy ``-lz5-`` encoder; ``decode(encode(x), len(x)) == x`` by design."""
    ring = initial_ring()
    pos = RING_SIZE - START_OFFSET
    index: list[set[int]] = [set() for _ in range(256)]
    # The game's initial ring differs from LArc's. Only refer to bytes that
    # this stream has already written, including live overlapping copies.
    written = bytearray(RING_SIZE)
    n = len(raw)
    out = bytearray()
    i = 0

    def emit(value: int) -> None:
        nonlocal pos
        if written[pos]: index[ring[pos]].discard(pos)
        ring[pos] = value
        written[pos] = 1
        index[value].add(pos)
        pos = (pos + 1) % RING_SIZE

    def match_len(start: int, at: int, maxlen: int) -> int:
        # Ring intervals [start, start+maxlen) (read) and [pos, pos+maxlen)
        # (write) are disjoint only when the gap is at least maxlen in both
        # directions.  Otherwise the decoder sees bytes written by this very
        # copy, so we must simulate it.
        gap = (start - pos) % RING_SIZE
        if maxlen <= gap <= RING_SIZE - maxlen:
            length = 0
            while (length < maxlen and written[(start + length) % RING_SIZE]
                   and ring[(start + length) % RING_SIZE] == raw[at + length]):
                length += 1
            return length
        # Simulate output_block() writes into a small overlay.
        overlay: dict[int, int] = {}
        cursor = pos
        length = 0
        for k in range(maxlen):
            idx = (start + k) % RING_SIZE
            if idx not in overlay and not written[idx]: break
            value = overlay.get(idx, ring[idx])
            if value != raw[at + k]:
                break
            overlay[cursor] = value
            cursor = (cursor + 1) % RING_SIZE
            length += 1
        return length

    def find(at: int) -> tuple[int, int]:
        maxlen = min(MAX_MATCH, n - at)
        if maxlen < THRESHOLD:
            return 0, 0
        best_start, best_len = 0, 0
        for start in index[raw[at]]:
            length = match_len(start, at, maxlen)
            if length > best_len:
                best_start, best_len = start, length
                if length == maxlen:
                    break
        return best_start, best_len

    while i < n:
        bitmap = 0
        commands = bytearray()
        for bit in range(8):
            if i >= n:
                # End the final run early.  Lhasa stops as soon as the input
                # is exhausted, so no padding commands are needed.
                break
            start, length = find(i)
            if lazy and THRESHOLD <= length < MAX_MATCH and i + 1 < n:
                # A literal now may unlock a strictly longer match next.
                saved_value, saved_pos, saved_written = ring[pos], pos, written[pos]
                emit(raw[i])
                _, next_len = find(i + 1)
                index[raw[i]].discard(saved_pos)
                ring[saved_pos] = saved_value
                written[saved_pos] = saved_written
                if saved_written: index[saved_value].add(saved_pos)
                pos = saved_pos
                if next_len > length + 1:
                    start, length = 0, 0
            if length >= THRESHOLD:
                bitmap &= ~(1 << bit)
                lo = start & 0xFF
                hi = ((start >> 4) & 0xF0) | (length - THRESHOLD)
                commands.extend((lo, hi))
                for k in range(length):
                    emit(ring[(start + k) % RING_SIZE])
                i += length
            else:
                bitmap |= 1 << bit
                commands.append(raw[i])
                emit(raw[i])
                i += 1
        out.append(bitmap)
        out.extend(commands)
    return bytes(out)


def self_test() -> dict:
    samples = [
        b"",
        b"A",
        b"ABABABABABABABABABAB",
        bytes(range(256)) * 3,
        b"\x00" * 4096,
        bytes((i * 37 + 11) & 0xFF for i in range(10000)),
        bytes((i // 7) & 0xFF for i in range(20000)),
    ]
    results = []
    for s in samples:
        packed = encode(s)
        unpacked = decode(packed, len(s))
        results.append({"size": len(s), "packed": len(packed), "roundtrip": unpacked == s})
    return {"ok": all(r["roundtrip"] for r in results), "cases": results}
