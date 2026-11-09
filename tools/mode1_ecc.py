#!/usr/bin/env python3
"""Mode 1 / 2352 sector integrity: verify and rewrite EDC + ECC.

Patching user data inside a Mode1 track invalidates the two error-detection
layers that the Saturn BIOS and every CD emulator check:

    0x000..0x00B  sync          00 FF x10 00
    0x00C..0x00F  header        minute/second/frame (BCD) + mode 0x01
    0x010..0x80F  user data     2048 bytes
    0x810..0x813  EDC          CRC-32 over 0x000..0x80F, little endian
    0x814..0x81B  reserved     8 zero bytes
    0x81C..0x8C7  ECC P        172 bytes
    0x8C8..0x92F  ECC Q        104 bytes

This is the same computation cdrtools/ecm use. ``rewrite-ecc`` is the Python
equivalent of the reference project's ``chd-disc-tool rewrite-ecc``: after the
translated payload is copied in, the sector is made structurally valid again.

    python tools/mode1_ecc.py verify-raw  "rom/Marica ... (Track 1).bin"
    python tools/mode1_ecc.py rewrite-ecc temp/track01-patched.bin
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

SECTOR_RAW = 2352
USER_OFFSET = 16
USER_SIZE = 2048
EDC_OFFSET = 0x810
ECC_P_OFFSET = 0x81C
ECC_Q_OFFSET = 0x8C8
SYNC = bytes([0x00] + [0xFF] * 10 + [0x00])
MODES = {1: 0x01, 2: 0x02}


def _build_edc_lut() -> list[int]:
    table = []
    for i in range(256):
        edc = i
        for _ in range(8):
            edc = (edc >> 1) ^ (0xD8018001 if edc & 1 else 0)
        table.append(edc)
    return table


EDC_LUT = _build_edc_lut()
_ECC_F = [(i << 1) ^ (0x11D if i & 0x80 else 0) for i in range(256)]
_ECC_B = [0] * 256
for _i in range(256):
    # The syndromes are applied as B[F[a] ^ b], so the inverse table is keyed
    # by i ^ F[i] rather than F[i] alone.
    _ECC_B[_i ^ _ECC_F[_i]] = _i


def edc_compute(data: bytes, init: int = 0) -> int:
    edc = init
    for byte in data:
        edc = (edc >> 8) ^ EDC_LUT[(edc ^ byte) & 0xFF]
    return edc & 0xFFFFFFFF


def _ecc_block(sector: bytearray, major_count: int, minor_count: int,
               major_mult: int, minor_inc: int, dest_off: int) -> None:
    """One P/Q pass.

    The codeword starts at the header address (offset 12), so the 2064 bytes
    protected by P are 0x00C..0x81B -- address, user data, EDC and the eight
    zero bytes.  The address is used as recorded, not zeroed; Q continues over
    the same window extended by the 172 P bytes already written.
    """
    size = major_count * minor_count
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        ecc_a = ecc_b = 0
        for _ in range(minor_count):
            value = sector[12 + index]
            index = (index + minor_inc) % size
            ecc_a = _ECC_F[ecc_a ^ value]
            ecc_b ^= value
        ecc_a = _ECC_B[_ECC_F[ecc_a] ^ ecc_b]
        sector[dest_off + major] = ecc_a
        sector[dest_off + major + major_count] = ecc_a ^ ecc_b


def expected_edc(sector: bytes) -> int:
    return edc_compute(sector[:EDC_OFFSET])


def expected_ecc(sector: bytes) -> bytes:
    work = bytearray(sector)
    _ecc_block(work, 86, 24, 2, 86, ECC_P_OFFSET)
    _ecc_block(work, 52, 43, 86, 88, ECC_Q_OFFSET)
    return bytes(work[ECC_P_OFFSET:ECC_Q_OFFSET + 104])


def sector_header(lba: int) -> bytes:
    frame = lba + 150
    minute, rest = divmod(frame, 60 * 75)
    second, frac = divmod(rest, 75)
    return SYNC + bytes([(minute // 10 << 4) | minute % 10,
                         (second // 10 << 4) | second % 10,
                         (frac // 10 << 4) | frac % 10, 0x01])


def rewrite_sector(buf: bytearray, offset: int, lba: int) -> None:
    """Fix header address, EDC and ECC of one sector in a mutable buffer."""
    buf[offset:offset + 12] = SYNC
    buf[offset + 0x0C:offset + 0x10] = sector_header(lba)[12:]
    sector = bytes(buf[offset:offset + SECTOR_RAW])
    edc = expected_edc(sector)
    buf[offset + EDC_OFFSET:offset + EDC_OFFSET + 4] = edc.to_bytes(4, "little")
    buf[offset + 0x814:offset + ECC_P_OFFSET] = b"\0" * 8
    sector = bytes(buf[offset:offset + SECTOR_RAW])
    buf[offset + ECC_P_OFFSET:offset + ECC_Q_OFFSET + 104] = expected_ecc(sector)


def check_sector(sector: bytes, lba: int) -> dict:
    ok_sync = sector[:12] == SYNC
    ok_header = ok_sync and sector[0x0C:0x10] == sector_header(lba)[12:]
    ok_edc = sector[EDC_OFFSET:EDC_OFFSET + 4] == expected_edc(sector).to_bytes(4, "little")
    ok_pad = sector[0x814:ECC_P_OFFSET] == b"\0" * 8
    ok_ecc = sector[ECC_P_OFFSET:ECC_Q_OFFSET + 104] == expected_ecc(sector)
    return {"sync": ok_sync, "header": ok_header, "edc": ok_edc,
            "pad": ok_pad, "ecc": ok_ecc,
            "ok": ok_sync and ok_header and ok_edc and ok_pad and ok_ecc}


def verify_track(path: Path, step: int = 1, limit: int | None = None) -> dict:
    data = path.read_bytes()
    if len(data) % SECTOR_RAW:
        raise ValueError(f"{path.name} is not a whole number of 2352-byte sectors")
    total = len(data) // SECTOR_RAW
    bad: list[int] = []
    checked = 0
    for lba in range(0, total, step):
        if limit is not None and checked >= limit:
            break
        report = check_sector(data[lba * SECTOR_RAW:(lba + 1) * SECTOR_RAW], lba)
        checked += 1
        if not report["ok"]:
            bad.append((lba, report))
    return {"file": str(path), "sectors": total, "checked": checked,
            "bad": len(bad), "first_bad": bad[:8]}


def rewrite_track(path: Path, only: set[int] | None = None) -> dict:
    data = bytearray(path.read_bytes())
    if len(data) % SECTOR_RAW:
        raise ValueError(f"{path.name} is not a whole number of 2352-byte sectors")
    total = len(data) // SECTOR_RAW
    targets = range(total) if only is None else sorted(only)
    for lba in targets:
        rewrite_sector(data, lba * SECTOR_RAW, lba)
    path.write_bytes(bytes(data))
    return {"file": str(path), "sectors": total, "rewritten": len(list(targets))}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify-raw", help="check sync/header/EDC/ECC of every sector")
    v.add_argument("path", type=Path)
    v.add_argument("--step", type=int, default=1)
    v.add_argument("--limit", type=int)
    r = sub.add_parser("rewrite-ecc", help="recompute header/EDC/ECC in place")
    r.add_argument("path", type=Path)
    a = ap.parse_args()
    if a.cmd == "verify-raw":
        report = verify_track(a.path, a.step, a.limit)
        print(f"{a.path.name}: {report['sectors']} sectors, checked {report['checked']}, "
              f"bad {report['bad']}")
        for lba, detail in report["first_bad"]:
            print(f"  LBA {lba}: {detail}")
        return 0 if report["bad"] == 0 else 1
    report = rewrite_track(a.path)
    print(f"{a.path.name}: rewrote {report['rewritten']}/{report['sectors']} sectors")
    return 0


if __name__ == "__main__":
    sys.exit(main())
