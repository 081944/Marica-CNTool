"""Map the engine-relevant entry points in every overlay program.

Marica loads seven separate executables at 0x06002000, one per screen
(BOOT / OPEN / TITLE / SEN / FIELD / LAST / DEBUG). A patch applied to one of
them does nothing in the others, so every hook address has to be located per
program.

This tool finds, for each overlay:
  * the load base, derived from the "PCM0000.AIF" string literal
  * the voice filename builder (the function containing that reference)
  * the SHIFT-JIS text renderer, by matching the SEN.BIN byte signature

    python tools/analyze-programs.py
    python tools/analyze-programs.py --json work/build/data/program-map.json
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JAPAN = ROOT / "unpacked" / "japan"
PROGRAMS = ["BOOT.BIN", "OPEN.BIN", "TITLE.BIN", "SEN.BIN", "LAST.BIN", "DEBUG.BIN"]

# Byte signature of the text renderer prologue found in SEN.BIN at 0x06004ECA.
RENDER_SIG = bytes.fromhex("6053D32E2FE62FD62FC62FB62FA62F966A632F864F22")

VOICE_STR = b"PCM0000.AIF"


def find_base(data: bytes, str_off: int) -> int | None:
    """Recover the load address from a PC-relative literal pointing at str_off."""
    n = len(data)
    for off in range(0, n - 1, 2):
        w = struct.unpack_from(">H", data, off)[0]
        if (w & 0xF000) != 0xD000:
            continue
        tgt = off + 4 + (w & 0xFF) * 4
        if tgt + 4 > n:
            continue
        value = struct.unpack_from(">I", data, tgt)[0]
        base = value - str_off
        if base % 0x1000 == 0 and 0x06000000 <= base <= 0x06100000:
            return base
    return None


def function_start(data: bytes, ref_off: int, window: int = 0x400) -> int | None:
    """Walk backwards from a reference to the entry of the enclosing function.

    Every function in these overlays opens with a push chain that ends in
    `sts.l pr,@-r15` (0x4F22). Find that terminator, then keep walking back over
    the adjacent `mov.l Rm,@-R15` (0x2Fxx) pushes so the returned address is the
    real entry, not the prologue's last instruction.
    """
    for off in range(ref_off - 2, max(-1, ref_off - window), -2):
        if struct.unpack_from(">H", data, off)[0] != 0x4F22:
            continue
        entry = off
        while entry >= 2 and (struct.unpack_from(">H", data, entry - 2)[0] & 0xFF06) == 0x2F06:
            entry -= 2
        if entry != off:
            return entry
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", help="write the map here")
    a = ap.parse_args()

    report = {}
    for name in PROGRAMS:
        path = JAPAN / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        entry = {"size": len(data), "voice_str": None, "base": None,
                 "voice_ctor": None, "voice_ctor_file_off": None,
                 "renderer": None, "renderer_file_off": None}

        s = data.find(VOICE_STR)
        if s >= 0:
            entry["voice_str"] = f"0x{s:X}"
            base = find_base(data, s)
            entry["base"] = base
            if base is not None:
                # The referencing instruction is inside the builder.
                for off in range(0, len(data) - 1, 2):
                    w = struct.unpack_from(">H", data, off)[0]
                    if (w & 0xF000) != 0xD000:
                        continue
                    tgt = off + 4 + (w & 0xFF) * 4
                    if tgt + 4 > len(data):
                        continue
                    if struct.unpack_from(">I", data, tgt)[0] == base + s:
                        start = function_start(data, off)
                        entry["voice_ctor_file_off"] = f"0x{off:X}"
                        if start is not None:
                            entry["voice_ctor"] = f"0x{base + start:08X}"
                        break

        r = data.find(RENDER_SIG)
        if r >= 0:
            entry["renderer_file_off"] = f"0x{r:X}"
            if entry["base"] is not None:
                entry["renderer"] = f"0x{entry['base'] + r:08X}"

        report[name] = entry
        print(f'{name:12s} size={len(data):7d} base={entry["base"] and hex(entry["base"])} '
              f'voice_ctor={entry["voice_ctor"]} renderer={entry["renderer"]}')

    if a.json:
        out = ROOT / a.json
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print("written:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
