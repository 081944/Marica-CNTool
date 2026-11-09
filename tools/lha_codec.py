"""LHA (LZH/LArc) resource container reader/writer for Marica.

Marica embeds LHA level-0 file headers inside its on-disc program/data
modules.  A header is::

    0   1   header size (excludes the size/checksum bytes)
    1   1   header checksum = sum(header[2:size]) & 0xFF
    2   5   method id, e.g. ``-lz5-``
    7   4   compressed size   (LE32)
    11  4   uncompressed size (LE32)
    15  4   unix timestamp    (LE32)
    19  1   attribute
    20  1   header level
    21  1   filename length
    22  n   filename
    ..      optional extension headers / padding

The complete level-0 header is header_size_byte + 2 bytes. Its final CRC16
belongs to the header; there is no two-byte prefix in the compressed stream.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from tools.larc_lz5 import decode as lz5_decode, encode as lz5_encode

SUPPORTED_METHODS = {"-lz5-", "-lh0-", "-lhd-", "-lz4-"}


@dataclass(frozen=True)
class LhaEntry:
    offset: int
    header_size: int
    method: str
    compressed_size: int
    uncompressed_size: int
    name: str
    checksum_ok: bool = False

    @property
    def payload_offset(self) -> int:
        return self.offset + self.header_size

    @property
    def end_offset(self) -> int:
        return self.payload_offset + self.compressed_size


def parse_entries(blob: bytes, strict: bool = True) -> list[LhaEntry]:
    """Find LHA level-0 headers in ``blob``.

    With ``strict=True`` the entry must be structurally sound: supported
    method, printable DOS-style name, plausible sizes, and a payload that
    fits in ``blob``. Record the level-0 checksum, accepting historical
    patched headers as inputs even if their checksum was not refreshed.
    """
    out: list[LhaEntry] = []
    pos = 0
    n = len(blob)
    while True:
        s = blob.find(b"-l", pos)
        if s < 2 or s + 7 > n:
            break
        pos = s + 2
        start = s - 2
        hlen = blob[start] + 2
        if not (24 <= hlen <= 255) or start + hlen > n:
            continue
        method = blob[s:s + 5]
        if len(method) < 5 or method[0:2] != b"-l" or method[4:5] != b"-":
            continue
        method_str = method.decode("ascii", "replace")
        if strict and method_str not in SUPPORTED_METHODS:
            continue
        header = blob[start:start + hlen]
        checksum_ok = (sum(header[2:]) & 0xFF) == header[1]
        csize, usize = struct.unpack_from("<II", header, 7)
        nlen = header[21]
        if nlen == 0 or 24 + nlen > hlen:
            continue
        name_bytes = header[22:22 + nlen]
        if not all(chr(c) in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in name_bytes):
            continue
        if strict and (csize == 0 or usize == 0 or csize > usize * 2
                       or start + hlen + csize > n):
            continue
        out.append(LhaEntry(start, hlen, method_str, csize, usize,
                            name_bytes.decode("ascii"), checksum_ok))
    return out


def read_payload(blob: bytes, entry: LhaEntry) -> bytes:
    return blob[entry.payload_offset:entry.end_offset]


def decompress(blob: bytes, entry: LhaEntry) -> bytes:
    payload = read_payload(blob, entry)
    if entry.method == "-lz5-":
        return lz5_decode(payload, entry.uncompressed_size)
    if entry.method in ("-lh0-", "-lz4-"):
        return payload.ljust(entry.uncompressed_size, b"\x00")[:entry.uncompressed_size]
    raise ValueError("unsupported method %s" % entry.method)


def rebuild(blob: bytes, entry: LhaEntry, new_raw: bytes) -> bytes:
    """Return a copy of ``blob`` with ``entry`` re-compressed in place.

    Keep the slot size and every downstream offset, updating CRC/checksum.
    Shorter streams are padded with zeros inside the existing slot.
    """
    patched, _ = rebuild_with_size(blob, entry, new_raw)
    return patched


def rebuild_with_size(blob: bytes, entry: LhaEntry, new_raw: bytes) -> tuple[bytes, int]:
    """Same as :func:`rebuild`, also returning the real packed payload length."""
    if entry.method != "-lz5-":
        raise ValueError("only -lz5- entries can be rebuilt")
    if len(new_raw) != entry.uncompressed_size:
        raise ValueError('Rebuilt resource must retain its uncompressed size')
    packed = lz5_encode(new_raw, lazy=True)
    used = len(packed)
    new_payload = packed.ljust(entry.compressed_size, b"\x00")
    if len(new_payload) != entry.compressed_size:
        raise ValueError(
            "repacked stream is %d bytes but the slot holds %d"
            % (used, entry.compressed_size))
    result = bytearray(blob)
    crc_pos = entry.offset + 22 + blob[entry.offset + 21]
    struct.pack_into('<H', result, crc_pos, crc16(new_raw))
    result[entry.offset+1] = sum(result[entry.offset+2:entry.payload_offset]) & 255
    result[entry.payload_offset:entry.end_offset] = new_payload
    return bytes(result), used


def crc16(data: bytes) -> int:
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8): crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def unchanged_outside_entry(before: bytes, after: bytes, entry: LhaEntry) -> bool:
    """Allow only compressed payload and its CRC/checksum to change."""
    if len(before) != len(after): return False
    if before[:entry.offset] != after[:entry.offset] or before[entry.end_offset:] != after[entry.end_offset:]: return False
    old = bytearray(before[entry.offset:entry.payload_offset])
    new = bytearray(after[entry.offset:entry.payload_offset])
    crc_at = 22 + old[21]
    for pos in (1, crc_at, crc_at+1): old[pos] = new[pos] = 0
    return old == new


def find_entry(blob: bytes, name: str, offset: int | None = None) -> LhaEntry:
    entries = parse_entries(blob, strict=True)
    for e in entries:
        if e.name == name and (offset is None or e.offset == offset):
            return e
    raise KeyError("entry %s @ %s not found (have %s)" %
                   (name, offset, [(x.name, hex(x.offset)) for x in entries[:8]]))


def bgr555_palette(raw: bytes, count: int = 256) -> list[tuple[int, int, int]]:
    """Decode Saturn CRAM words (``0BBBBBGGGGGRRRRR``) into 8-bit RGB triples."""
    pal = []
    for i in range(count):
        j = 2 * i
        word = (raw[j] << 8) | raw[j + 1] if j + 1 < len(raw) else 0
        pal.append(((word & 31) * 8,
                    ((word >> 5) & 31) * 8,
                    ((word >> 10) & 31) * 8))
    return pal


def scan_file(path: Path, strict: bool = True) -> list[LhaEntry]:
    return parse_entries(path.read_bytes(), strict=strict)
