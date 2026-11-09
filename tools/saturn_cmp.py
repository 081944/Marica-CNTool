#!/usr/bin/env python3
"""Official Sega Saturn CMP (run-length) codec + BGCon delta/Huffman header probe.

Why this module exists
----------------------
`docs/file-signatures.md` asks whether Marica's graphics use one of the
*documented* Sega SDK formats.  These are the two candidates, both with
first-party specifications and open-source implementations:

* CMP run-length (SBL `CMP_DecRunlen` / `CMP_DecRunlenByte`)
  - Sega Saturn Developer's Manual, c07:
    https://docs.exodusemulator.com/Archives/SSDDV1R1E/c/c07/hon/p101.htm
    https://docs.exodusemulator.com/Archives/SSDDV1R1E/c/c07/hon/p102.htm
  - `sega_cmp` (studio-lucia), `create_header()` and `compress_rtns.c`:
    https://docs.rs/sega_cmp  /  https://github.com/studio-lucia/sega_cmp
* BGCon 1.5+ delta/Huffman (`DEHUFF.S`, `DEHUFF.H`, object `DEHUFF.O`)
  - Sega DTS BGCon 1.6 package: https://antime.kapsi.fi/sega/files/BGCON.zip
  - Format summary: https://www.retroreversing.com/sega-saturn-sdk

Measured result: **Marica uses neither.**  Over 2,507 unpacked files, 1,101
CMP header candidates and 4,188 container sub-blocks, zero decode with an
exact output size and full input consumption; zero valid DEHUFF headers.
The decoders stay here so that negative result is reproducible and the code
can be reused if a sibling title does use CMP.

CMP layout (big endian)
-----------------------
    header  4 bytes  : 00 <unit_code> <decompressed_size:BE16>   (size <= 65535)
    header  8 bytes  : 00 <unit_code> 00 00 <decompressed_size:BE32> (size > 65535)
    unit_code        : 0x00 -> 1 byte, 0x04 -> 2 bytes, 0x0C -> 4 bytes
    stream           : signed command of `unit` bytes
                       cmd <  0 : copy -cmd literal units
                       cmd >= 0 : repeat the following unit (cmd + 2) times

The command field is `unit` bytes wide, not always one byte
(`swap16(&runLength); memcpy(..., unitSizeBytes)` in compress_rtns.c).

DEHUFF layout (from DEHUFF.S comments)
-------------------------------------
    byte 0      : 0xF0 none / 0xF1 byte / 0xF2 word / 0xF3 longword delta
    bytes 1-3   : uncompressed size, MSB first
    bytes 4-515 : 256 (value, code_length) pairs describing a canonical tree
    bytes 516+  : Huffman bitstream
"""
from __future__ import annotations

import math
from collections import Counter

UNIT_BYTES = {0x00: 1, 0x04: 2, 0x0C: 4}
SIZE_CODE = {v: k for k, v in UNIT_BYTES.items()}
DEHUFF_ALGOS = {0xF0: "no delta", 0xF1: "delta byte",
                0xF2: "delta word", 0xF3: "delta longword"}


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    n = len(data)
    return -sum((v / n) * math.log2(v / n) for v in counts.values())


def create_header(decompressed_size: int, unit: int) -> bytes:
    """Byte-for-byte identical to sega_cmp::create_header()."""
    if unit not in SIZE_CODE:
        raise ValueError(f"invalid unit {unit}")
    code = SIZE_CODE[unit]
    if decompressed_size > 65535:
        return bytes([0, code, 0, 0]) + decompressed_size.to_bytes(4, "big")
    return bytes([0, code]) + decompressed_size.to_bytes(2, "big")


def parse_header(data: bytes, off: int = 0) -> dict | None:
    """Return a CMP header description, or None when the bytes cannot be one."""
    if off < 0 or off + 8 > len(data) or data[off] != 0:
        return None
    code = data[off + 1]
    if code not in UNIT_BYTES:
        return None
    unit = UNIT_BYTES[code]
    if data[off + 2] == 0 and data[off + 3] == 0:
        size = int.from_bytes(data[off + 4:off + 8], "big")
        header_size = 8
        if size <= 65535:  # 8-byte form is only used for large payloads
            return None
    else:
        size = int.from_bytes(data[off + 2:off + 4], "big")
        header_size = 4
    if size <= 0 or size > 8_000_000 or size % unit:
        return None
    return {"offset": off, "unit": unit, "size_code": code,
            "decompressed_size": size, "header_size": header_size}


def decode_stream(body: bytes, unit: int, *, expected_bytes: int | None = None,
                  strict: bool = True) -> bytes:
    """Decode a CMP stream (header excluded).

    `strict` requires the whole input to be consumed.  Without it, a random
    byte string can accidentally reach `expected_bytes` and look like a hit.
    """
    if unit not in SIZE_CODE:
        raise ValueError(f"invalid unit {unit}")
    out = bytearray()
    i, n = 0, len(body)
    max_run = (1 << (8 * unit - 1)) - 1
    while i < n:
        if i + unit > n:
            raise ValueError("truncated CMP command")
        cmd = int.from_bytes(body[i:i + unit], "big", signed=True)
        i += unit
        if cmd < 0:
            need = -cmd * unit
            if i + need > n:
                raise ValueError("truncated literal run")
            out.extend(body[i:i + need])
            i += need
        else:
            if cmd > max_run + 2 or i + unit > n:
                raise ValueError("invalid pattern command")
            out.extend(body[i:i + unit] * (cmd + 2))
            i += unit
    if strict and i != n:
        raise ValueError("CMP input not fully consumed")
    if expected_bytes is not None and len(out) != expected_bytes:
        raise ValueError(f"CMP size mismatch: {len(out)} != {expected_bytes}")
    return bytes(out)


def encode_stream(data: bytes, unit: int) -> bytes:
    """Minimal CMP encoder, used only to prove decode_stream is reversible."""
    if unit not in SIZE_CODE or len(data) % unit:
        raise ValueError("data length must be a multiple of the unit")
    count = len(data) // unit
    chunks = [data[i * unit:(i + 1) * unit] for i in range(count)]
    max_run = (1 << (8 * unit - 1)) - 1
    body = bytearray()
    literals: list[bytes] = []

    def flush() -> None:
        if literals:
            body.extend((-len(literals)).to_bytes(unit, "big", signed=True))
            body.extend(b"".join(literals))
            literals.clear()

    i = 0
    while i < count:
        j = i
        while j < count and chunks[j] == chunks[i]:
            j += 1
        run = j - i
        if run >= 2:
            flush()
            left = run - 2
            while left > max_run:
                body.extend(max_run.to_bytes(unit, "big", signed=True))
                body.extend(chunks[i])
                i += max_run + 2
                left -= max_run + 2
            body.extend(left.to_bytes(unit, "big", signed=True))
            body.extend(chunks[i])
            i = j
        else:
            literals.append(chunks[i])
            i += 1
            if len(literals) == 127:
                flush()
    flush()
    return bytes(body)


def decode(data: bytes, off: int = 0, end: int | None = None,
           *, strict: bool = True) -> dict | None:
    """Try to decode one CMP member occupying [off, end); None on any doubt."""
    header = parse_header(data, off)
    if header is None:
        return None
    stop = len(data) if end is None else end
    if stop > len(data) or stop <= off + header["header_size"]:
        return None
    try:
        raw = decode_stream(data[off + header["header_size"]:stop],
                            header["unit"],
                            expected_bytes=header["decompressed_size"],
                            strict=strict)
    except ValueError:
        return None
    return {"header": header, "data": raw, "entropy": entropy(raw),
            "consumed": stop - off}


def probe_dehuff(data: bytes, off: int = 0) -> dict | None:
    """Validate a BGCon delta/Huffman header, including the Kraft equality.

    DEHUFF.S stores 256 (value, code_length) pairs in depth-first order.  A
    genuine canonical tree must satisfy sum(2^-len) == 1; this rejects the
    overwhelming majority of random 0xF0..0xF3 bytes.
    """
    if off < 0 or off + 516 > len(data) or data[off] not in DEHUFF_ALGOS:
        return None
    size = int.from_bytes(data[off + 1:off + 4], "big")
    if not 512 <= size <= 8_000_000:
        return None
    lens = data[off + 5:off + 517:2]
    if len(lens) != 256 or any(L > 32 for L in lens):
        return None
    kraft = sum(2.0 ** -L for L in lens if L > 0)
    if abs(kraft - 1.0) > 0.02:
        return None
    return {"offset": off, "algorithm": DEHUFF_ALGOS[data[off]],
            "decompressed_size": size, "kraft": round(kraft, 5),
            "nonzero_lengths": sum(1 for L in lens if L > 0)}


def self_test() -> dict:
    """Positive round-trips for all 3 unit widths + negative cases that must fail."""
    results: dict = {}
    for unit in (1, 2, 4):
        payload = (b"\x11\x22\x33\x44" * 9 + b"\xaa" * 40 +
                   bytes(range(64)) + b"\x55\x55\x55\x55" * 5)
        payload = payload[:len(payload) - len(payload) % unit]
        body = encode_stream(payload, unit)
        header = create_header(len(payload), unit)
        got = decode(header + body, strict=True)
        assert got is not None and got["data"] == payload, f"unit {unit} round trip"
        results[f"unit{unit}_roundtrip"] = True
        assert parse_header(header + body)["unit"] == unit
        # Negative: truncated stream must be rejected, not silently accepted.
        assert decode(header + body[:-1], strict=True) is None
        results[f"unit{unit}_truncated_rejected"] = True

    # Negative: wrong declared size, bad unit code, bad magic.
    payload = b"ABC" * 20
    body = encode_stream(payload, 1)
    bad_size = bytes([0, 0]) + (len(payload) + 1).to_bytes(2, "big")
    assert decode(bad_size + body) is None
    assert decode(bytes([0, 0x08]) + len(payload).to_bytes(2, "big") + body) is None
    assert decode(bytes([0x01, 0x00]) + len(payload).to_bytes(2, "big") + body) is None
    results["negative_header_rejected"] = True

    # DEHUFF: a synthetic valid tree (256 symbols, all length 8) and rejects.
    tree = bytearray()
    for v in range(256):
        tree += bytes([v, 8])
    good = bytes([0xF0]) + (4096).to_bytes(3, "big") + bytes(tree) + b"\0" * 32
    assert probe_dehuff(good) is not None
    bad_kraft = bytes([0xF0]) + (4096).to_bytes(3, "big") + bytes(
        b"".join(bytes([v, 7]) for v in range(256))) + b"\0" * 32
    assert probe_dehuff(bad_kraft) is None
    assert probe_dehuff(b"\x00" * 600) is None
    results["dehuff_kraft_check"] = True
    return results


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("path", nargs="?", help="file to probe for a CMP member")
    args = ap.parse_args()
    if args.self_test:
        print(json.dumps(self_test(), indent=2))
    elif args.path:
        from pathlib import Path
        raw = Path(args.path).read_bytes()
        print(json.dumps({"cmp": bool(decode(raw)),
                          "dehuff": probe_dehuff(raw)}, indent=2))
    else:
        ap.print_help()
