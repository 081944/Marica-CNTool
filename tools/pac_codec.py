#!/usr/bin/env python3
"""Codec for Marica's PAC containers (big-endian 16-bit offset table).

Disc evidence (see docs/image-export.md):

    FLD/SPAC/FLD001.PAC  00 30 00 42 00 56 00 60 00 64 01 68 ...
                         ^^^^ table size = 48 = 24 entries x 2 bytes
                              ^^^^ first entry starts at 48

Every one of the 34 PAC files on the disc satisfies this layout.  The first
table word doubles as both the table byte count and the first entry offset,
which is the same invariant Wachenroeder's 32-bit PAC uses.

Entries are *not* decompressed here.  Their payloads are high-entropy custom
compressed streams; this module only splits/rebuilds the container so that a
future decoder can replace one entry without touching the others.
"""
from __future__ import annotations

import struct

MAX_ENTRIES = 0x7FFF  # 16-bit offsets; last entry extends to EOF


def split_pac(data: bytes) -> list[bytes]:
    """Split a PAC into entries; raises ValueError on any structural doubt."""
    if len(data) < 4:
        raise ValueError("PAC is too short")
    table = struct.unpack_from(">H", data, 0)[0]
    if table < 4 or table % 2 or table > len(data):
        raise ValueError(f"invalid PAC table size: {table}")
    count = table // 2
    if count > MAX_ENTRIES:
        raise ValueError("PAC entry count out of range")
    offsets = [struct.unpack_from(">H", data, i * 2)[0] for i in range(count)]
    if offsets[0] != table:
        raise ValueError(f"first offset {offsets[0]} != table size {table}")
    if any(offsets[i + 1] < offsets[i] for i in range(count - 1)):
        raise ValueError("PAC offsets are not monotonic")
    if any(o < table or o >= len(data) for o in offsets):
        raise ValueError("PAC offset outside file")
    return [data[s:offsets[i + 1] if i + 1 < count else len(data)]
            for i, s in enumerate(offsets)]


def build_pac(entries: list[bytes]) -> bytes:
    """Rebuild a PAC from entries, preserving the original table invariant."""
    if not entries:
        raise ValueError("PAC needs at least one entry")
    table = len(entries) * 2
    if table > 0xFFFF:
        raise ValueError("PAC table does not fit in 16 bits")
    out = bytearray(table)
    pos = table
    for i, entry in enumerate(entries):
        if pos > 0xFFFF:
            raise ValueError("PAC entry offset does not fit in 16 bits")
        struct.pack_into(">H", out, i * 2, pos)
        out.extend(entry)
        pos += len(entry)
    return bytes(out)


def verify_round_trip(data: bytes) -> dict:
    """Split -> rebuild must reproduce the source bytes exactly."""
    entries = split_pac(data)
    rebuilt = build_pac(entries)
    return {
        "entries": len(entries),
        "table_bytes": len(entries) * 2,
        "entry_sizes": [len(e) for e in entries],
        "byte_exact": rebuilt == data,
        "source_size": len(data),
    }


def describe(data: bytes) -> dict:
    """Non-throwing probe used by analysis/probe-images.py."""
    try:
        info = verify_round_trip(data)
        info["valid"] = info["byte_exact"]
        return info
    except ValueError as exc:
        return {"valid": False, "error": str(exc)}


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path, help="PAC file or a directory of PAC files")
    args = ap.parse_args()
    paths = sorted(args.path.rglob("*.PAC")) if args.path.is_dir() else [args.path]
    ok = 0
    for p in paths:
        info = describe(p.read_bytes())
        print(f"{p.name:16s} {info}")
        ok += bool(info.get("valid"))
    print(f"\n{ok}/{len(paths)} containers split and rebuilt byte-exactly")
