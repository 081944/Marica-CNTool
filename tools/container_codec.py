#!/usr/bin/env python3
"""Parser for Marica's 944 uniform B-containers (`SEN/Bxx/B####.DAT`).

Measured on all 944 files (see docs/file-signatures.md).  Layout is big endian:

    0x00  BE32  header length L (104 / 116 / 120 / 108 / 124 / ... )
    0x04  BE32  64                 (constant in all 944 files)
    0x08  BE32  small value       (84 / 96 / 108)
    0x0C  BE32  small value       (76 / 88 / 100)
    0x10  BE32  small value       (88 / 100 / 104)
    0x14  BE32  small value       (96 / 108 / 112)
    0x18  ..    variable id / flags
    0x1C  ..    variable small value
    0x20  ..    32 bytes of 0xFF = eight BE32 -1 sentinels
    0x40  BE32  offset table: 3 / 6 / 9 monotonically increasing entries,
                first entry 512 or 1024 (sector-aligned), last <= file size
    L     ..    header tail / padding
    offs[0] ..  compressed image blocks, split by the offsets above

The offsets are *not* a 32-byte-stride PAC table (that is pac_codec.py).
This module splits the payload so a future decompressor can target one
image block at a time, and verifies that the split is lossless.
"""
from __future__ import annotations

import hashlib
import math
import struct
from collections import Counter

FF32 = b"\xff" * 32
TABLE_AT = 0x40
MAX_ENTRIES = 16


def entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    n = len(data)
    return -sum((v / n) * math.log2(v / n) for v in counts.values())


def is_b_container(data: bytes) -> bool:
    if len(data) < TABLE_AT + 16 or data[0x20:0x40] != FF32:
        return False
    length = struct.unpack_from(">I", data, 0)[0]
    return 64 <= length <= 256 and length % 4 == 0


def parse(data: bytes) -> dict:
    """Split one B-container; raises ValueError on any structural doubt."""
    if not is_b_container(data):
        raise ValueError("not a Marica B-container")
    header_len = struct.unpack_from(">I", data, 0)[0]
    fields = [struct.unpack_from(">I", data, i)[0] for i in range(0, 0x20, 4)]
    offsets: list[int] = []
    for i in range(MAX_ENTRIES):
        value = struct.unpack_from(">I", data, TABLE_AT + 4 * i)[0]
        if value > len(data) or (offsets and value < offsets[-1]):
            break
        offsets.append(value)
    if len(offsets) < 2:
        raise ValueError("offset table too short")
    if offsets[0] < 512 or offsets[0] % 512:
        raise ValueError(f"first offset {offsets[0]} is not sector aligned")
    if offsets[-1] > len(data):
        raise ValueError("last offset beyond EOF")
    bounds = offsets + [len(data)]
    blocks = []
    for i, start in enumerate(offsets):
        size = bounds[i + 1] - start
        if size < 0:
            raise ValueError("non-monotonic offsets")
        blocks.append({
            "index": i,
            "offset": start,
            "size": size,
            "entropy": round(entropy(data[start:start + size]), 3),
            "sha256": hashlib.sha256(data[start:start + size]).hexdigest().upper(),
        })
    return {
        "header_len": header_len,
        "fields": fields,
        "sentinel_ok": data[0x20:0x40] == FF32,
        "offsets": offsets,
        "block_count": len(blocks),
        "blocks": blocks,
        "size": len(data),
    }


def verify(data: bytes) -> dict:
    """Re-split and prove no byte is lost or duplicated."""
    info = parse(data)
    rebuilt = (data[:info["offsets"][0]] +
               b"".join(data[b["offset"]:b["offset"] + b["size"]]
                        for b in info["blocks"]))
    return {
        "block_count": info["block_count"],
        "offsets": info["offsets"],
        "header_len": info["header_len"],
        "byte_exact": rebuilt == data,
        "all_blocks_high_entropy": all(b["entropy"] > 5.0 for b in info["blocks"]),
    }


def describe(data: bytes) -> dict:
    """Non-throwing variant used by the scanner."""
    try:
        info = verify(data)
        info["valid"] = info["byte_exact"]
        return info
    except ValueError as exc:
        return {"valid": False, "error": str(exc)}


def self_test() -> dict:
    """Synthetic container: round-trip + two negative cases."""
    size = 4096
    data = bytearray(b"\x5a" * size)
    struct.pack_into(">I", data, 0, 104)
    for i in range(1, 5):
        struct.pack_into(">I", data, 4 * i, 64 + i * 8)
    data[0x20:0x40] = FF32
    offsets = [512, 1024, 2048]
    for i, off in enumerate(offsets):
        struct.pack_into(">I", data, TABLE_AT + 4 * i, off)
    info = verify(bytes(data))
    assert info["byte_exact"] and info["block_count"] == 3
    negative = bytearray(data)
    struct.pack_into(">I", negative, TABLE_AT + 4, 256)  # breaks monotonicity
    assert describe(bytes(negative))["valid"] is False
    negative2 = bytearray(data)
    negative2[0x20] = 0x00  # breaks the sentinel
    assert describe(bytes(negative2))["valid"] is False
    return {"roundtrip": True, "negative_bad_offsets_rejected": True,
            "negative_missing_sentinel_rejected": True}


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("path", nargs="?", help="B-container file or directory")
    args = ap.parse_args()
    if args.self_test:
        print(json.dumps(self_test(), indent=2))
    elif args.path:
        p = Path(args.path)
        paths = sorted(p.rglob("*.DAT")) if p.is_dir() else [p]
        ok = 0
        for f in paths:
            info = describe(f.read_bytes())
            print(f"{f.name:16s} {info}")
            ok += bool(info.get("valid"))
        print(f"\n{ok}/{len(paths)} B-containers split losslessly")
    else:
        ap.print_help()
