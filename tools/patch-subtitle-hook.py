#!/usr/bin/env python3
"""Inject a subtitle hook into SEN.BIN: voice playback -> text on screen.

This is the minimal end-to-end loop requested first: reuse the engine's own
text renderer instead of writing a VDP1 renderer from scratch.

What the hook does
------------------
`0x0600FB5C` is the script-VM handler for opcode `0x1D` (play voice). Entry
`r4` holds the voice number. We redirect its first six instructions to a
trampoline in a code cave, which replays them and then calls the engine's
own "render SHIFT-JIS text into a VDP1 texture" routine:

    render_text(r4 = 40, r5 = 3, r6 = text_ptr, r7 = vdp1_dst)

`r7` is taken from the engine's own table at `0x06065D60` (12 slots, all
`0x25C1xxxx` VDP1 VRAM addresses).

Facts this script asserts (see docs/subtitle-hook.md)
-----------------------------------------------------
* SEN.BIN loads at `0x06002000` (size 0x7A894).
* `0x06004ECA` is the text renderer; `0x060049D2` is its per-glyph blitter.
* Text encoding is SHIFT-JIS, `00 1B` terminates, `00 1A` is a line break,
  `23` ('#') introduces a palette digit.
* `0x0607BF68` (file offset 0x79F68) is 1182 bytes of zero fill that no
  `mov.l @(disp,pc)` literal points into.

Usage
-----
    python tools/patch-subtitle-hook.py                      # default text
    python tools/patch-subtitle-hook.py --text "字幕测试"
    python tools/patch-subtitle-hook.py --slot 1 --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = 0x06002000

SEN_SRC = ROOT / "unpacked" / "japan" / "SEN.BIN"
SEN_OUT = ROOT / "work" / "build" / "japan" / "SEN.BIN"
CHARSET_PLAN = ROOT / "work" / "fonts" / "chinese" / "charset-plan.csv"
REPORT = ROOT / "work" / "build" / "reports" / "subtitle-hook.json"

SEN_SIZE = 0x7A894

HOOK_ADDR = 0x0600FB5C
# The six instructions we replace, and therefore must replay verbatim.
HOOK_ORIGINAL = bytes.fromhex("2FE62FD62FC62FB62FA64F22")

CAVE_ADDR = 0x0607BF68
CAVE_SIZE = 1182
COUNTER_OFF = 0x480       # inside the cave, never executed

RENDER_FN = 0x06004ECA
RESUME_ADDR = HOOK_ADDR + 0x0C
LINE_LAYOUT = 40          # r4: engine-verified value from 0x060105F8
LINE_SCALE = 3            # r5: engine-verified value from 0x060105F8

# 12 text texture slots, from the engine table at 0x060065D60.
VDP1_SLOTS = [
    0x25C152C0, 0x25C153C0, 0x25C154C0, 0x25C16FC0,
    0x25C155C0, 0x25C15900, 0x25C15C40, 0x25C15F80,
    0x25C162C0, 0x25C16600, 0x25C16940, 0x25C16C80,
]

DEFAULT_TEXT = "字幕测试"
TERMINATOR = b"\x00\x1b"


# ---------------------------------------------------------------- SH-2编码
def mov_imm(reg: int, value: int) -> bytes:
    return struct.pack(">H", 0xE000 | (reg << 8) | (value & 0xFF))


def movl_pc(reg: int, disp: int) -> bytes:
    if not 0 <= disp <= 0xFF:
        raise ValueError("disp out of range")
    return struct.pack(">H", 0xD000 | (reg << 8) | disp)


def jmp_rn(reg: int) -> bytes:
    return struct.pack(">H", 0x4000 | (reg << 8) | 0x2B)


def jsr_rn(reg: int) -> bytes:
    return struct.pack(">H", 0x4000 | (reg << 8) | 0x0B)


NOP = struct.pack(">H", 0x0009)
STS_PR = struct.pack(">H", 0x4F22)
LDS_PR = struct.pack(">H", 0x4F26)


def push_r(reg: int) -> bytes:
    """mov.l Rm,@-R15  == 0010 1111 mmmm 0110."""
    return struct.pack(">H", 0x2F00 | (reg << 4) | 0x06)


def pop_r(reg: int) -> bytes:
    """mov.l @R15+,Rm  == 0110 mmmm 1111 0110  (address nibble sits low)."""
    return struct.pack(">H", 0x6000 | (reg << 8) | 0xF6)


def pool_disp(instr_addr: int, target_addr: int) -> int:
    """Disp for `mov.l @(disp,pc),Rn`; the Sega docs round PC+4 down to 4."""
    base_pc = (instr_addr + 4) & ~3
    if (target_addr - base_pc) % 4:
        raise ValueError("literal pool must be 4-byte aligned relative to (PC+4)&~3")
    disp = (target_addr - base_pc) // 4
    if not 0 <= disp <= 0xFF:
        raise ValueError(f"literal at 0x{target_addr:08X} too far from 0x{instr_addr:08X}")
    return disp


def encode_text(text: str, table: dict[str, str]) -> bytes:
    out = bytearray()
    for ch in text:
        key = ch if ch in table else None
        if key is None:
            raise SystemExit(f"character {ch!r} (U+{ord(ch):04X}) has no glyph slot")
        out += struct.pack(">H", int(table[key], 16))
    return bytes(out) + TERMINATOR


# ---------------------------------------------------------------- 补丁构造
POOL_OFF = 0x58      # literal pool: text, vdp1, render, resume, counter
TEXT_OFF = 0x6C      # subtitle bytes


def build_trampoline(text_bytes: bytes, vdp1_addr: int, layout: int,
                     scale: int, counter_addr: int) -> bytes:
    code = bytearray()

    # 1. Replay the six instructions the hook overwrote, in the original order.
    code += HOOK_ORIGINAL[:12]

    # 2. Preserve everything the renderer may clobber (caller-saved + pr).
    for reg in range(8):
        code += push_r(reg)
    code += STS_PR

    # 3. Bump a counter so a debugger/memory dump can prove the hook fired,
    #    even when nothing shows up on screen.
    code += movl_pc(0, pool_disp(CAVE_ADDR + len(code), CAVE_ADDR + POOL_OFF + 16))
    code += struct.pack(">H", 0x6102)          # mov.l @r0,r1
    code += struct.pack(">H", 0x7101)          # add #1,r1
    code += struct.pack(">H", 0x2012)          # mov.l r1,@r0

    # 4. render_text(layout, scale, text, vdp1)
    code += mov_imm(4, layout)
    code += mov_imm(5, scale)
    for slot, (reg, addr) in enumerate(((6, CAVE_ADDR + TEXT_OFF),
                                        (7, vdp1_addr),
                                        (1, RENDER_FN))):
        code += movl_pc(reg, pool_disp(CAVE_ADDR + len(code),
                                       CAVE_ADDR + POOL_OFF + slot * 4))
    code += jsr_rn(1)
    code += NOP

    # 5. Restore, then hand control back to the original function body.
    code += LDS_PR
    for reg in reversed(range(8)):
        code += pop_r(reg)
    code += movl_pc(0, pool_disp(CAVE_ADDR + len(code), CAVE_ADDR + POOL_OFF + 12))
    code += jmp_rn(0)
    code += NOP

    # 6. Pad to the pool, then lay out pool + text.
    if len(code) > POOL_OFF:
        raise SystemExit(f"trampoline code {len(code):#x} overruns the literal pool")
    code += b"\x00\x09" * ((POOL_OFF - len(code)) // 2)
    code += struct.pack(">IIIII", CAVE_ADDR + TEXT_OFF, vdp1_addr,
                        RENDER_FN, RESUME_ADDR, counter_addr)
    if len(code) != TEXT_OFF:
        raise AssertionError(f"text not at +{TEXT_OFF:#x}: {len(code):#x}")
    code += text_bytes
    return bytes(code)


def build_hook() -> bytes:
    return movl_pc(0, pool_disp(HOOK_ADDR, HOOK_ADDR + 8)) + jmp_rn(0) + NOP + NOP \
        + struct.pack(">I", CAVE_ADDR)


def load_charset() -> dict[str, str]:
    table: dict[str, str] = {}
    with CHARSET_PLAN.open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            table[row["char"]] = row["sjis"]
    return table


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--text", default=DEFAULT_TEXT, help="subtitle text to draw")
    ap.add_argument("--slot", type=int, default=0,
                    help="VDP1 text texture slot 0-11 (default 0)")
    ap.add_argument("--layout", type=int, default=LINE_LAYOUT)
    ap.add_argument("--scale", type=int, default=LINE_SCALE)
    ap.add_argument("--dry-run", action="store_true", help="build but do not write")
    a = ap.parse_args()

    raise SystemExit(
        "Subtitle hook disabled: 0x0600FB5C loads FACE000.DAT, not voice; "
        "the cave at 0x0607BF68 and counter at 0x0607C3E8 are live game state. "
        "See docs/subtitle-hook.md section 11. Relocate code and select the "
        "actual PCM path before enabling generation again.")

    if not 0 <= a.slot < len(VDP1_SLOTS):
        raise SystemExit(f"--slot must be 0-{len(VDP1_SLOTS) - 1}")

    data = bytearray(SEN_SRC.read_bytes())
    if len(data) != SEN_SIZE:
        raise SystemExit(f"unexpected SEN.BIN size {len(data):#x}, expected {SEN_SIZE:#x}")

    hook_off = HOOK_ADDR - BASE
    if bytes(data[hook_off:hook_off + 12]) != HOOK_ORIGINAL:
        raise SystemExit(
            "hook anchor mismatch at 0x0600FB5C:\n  found "
            + data[hook_off:hook_off + 12].hex()
            + "\n  want  " + HOOK_ORIGINAL.hex())

    cave_off = CAVE_ADDR - BASE
    if any(data[cave_off:cave_off + CAVE_SIZE]):
        raise SystemExit("code cave is not zero-filled; refusing to overwrite")

    table = load_charset()
    text_bytes = encode_text(a.text, table)
    vdp1 = VDP1_SLOTS[a.slot]
    counter_addr = CAVE_ADDR + COUNTER_OFF
    tramp = build_trampoline(text_bytes, vdp1, a.layout, a.scale, counter_addr)
    hook = build_hook()
    if len(tramp) > COUNTER_OFF:
        raise SystemExit(f"trampoline/text {len(tramp)} B overlaps counter at +{COUNTER_OFF:#x}")

    data[cave_off:cave_off + len(tramp)] = tramp
    data[hook_off:hook_off + len(hook)] = hook

    report = {
        "sen_size": len(data),
        "hook": {
            "addr": f"0x{HOOK_ADDR:08X}",
            "offset": f"0x{hook_off:X}",
            "bytes": hook.hex(),
            "replayed": HOOK_ORIGINAL.hex(),
        },
        "cave": {
            "addr": f"0x{CAVE_ADDR:08X}",
            "offset": f"0x{cave_off:X}",
            "used": len(tramp),
            "capacity": CAVE_SIZE,
        },
        "render": {
            "function": f"0x{RENDER_FN:08X}",
            "layout": a.layout,
            "scale": a.scale,
            "vdp1_slot": a.slot,
            "vdp1_addr": f"0x{vdp1:08X}",
        },
        "text": a.text,
        "encoded": text_bytes.hex(),
        "counter": {"addr": f"0x{counter_addr:08X}",
                    "note": "increments once per voice play; read it to prove the hook fired"},
    }

    if a.dry_run:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    SEN_OUT.parent.mkdir(parents=True, exist_ok=True)
    SEN_OUT.write_bytes(data)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")

    print(f"subtitle hook : {a.text!r} -> VDP1 slot {a.slot} "
          f"({vdp1:#010X}), {len(text_bytes)} B")
    print(f"hook          : 0x{HOOK_ADDR:08X}  {hook.hex()}")
    print(f"trampoline    : 0x{CAVE_ADDR:08X}  {len(tramp)}/{CAVE_SIZE} B")
    print(f"written       : {SEN_OUT.relative_to(ROOT)}  ({len(data)} B)")
    print(f"report        : {REPORT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
