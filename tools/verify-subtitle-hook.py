#!/usr/bin/env python3
"""Static verification of the SEN.BIN subtitle hook.

Checks the patched file against the invariants the hand-written SH-2 relies on.
Run it after tools/patch-subtitle-hook.py and before packing the image.

    python tools/verify-subtitle-hook.py
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = 0x06002000
SEN = ROOT / "work" / "build" / "japan" / "SEN.BIN"
SEN_SRC = ROOT / "unpacked" / "japan" / "SEN.BIN"
REPORT = ROOT / "work" / "build" / "reports" / "subtitle-hook.json"

HOOK_ADDR = 0x0600FB5C
RESUME_ADDR = 0x0600FB68
HOOK_ORIGINAL = bytes.fromhex("2FE62FD62FC62FB62FA64F22")
RESUME_ORIGINAL = bytes.fromhex("D32B")   # mov.l 0x600fc18,r3
RENDER_FN = 0x06004ECA
RENDER_PROLOGUE = bytes.fromhex("6053D32E2FE62FD62FC62FB62FA62F966A632F864F22")
SEN_SIZE = 0x7A894
POOL_OFF = 0x58
TEXT_OFF = 0x6C

problems: list[str] = []
notes: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        problems.append(msg)


def execution_errors(tramp: bytes, cave_addr: int, layout: int, scale: int,
                     vdp1: int) -> list[str]:
    """Execute our SH-2 subset with a hostile ABI-compliant renderer.

    This is a stack/register check, not a Saturn graphics emulator. The stub
    uses r0 as its jump scratch; r0 is also the scratch for the resume jump.
    All other incoming registers and the original prologue stack must survive.
    """
    regs = [0x11000000 + i for i in range(16)]
    regs[0] = cave_addr
    regs[15] = 0x06100000
    initial = regs.copy()
    pr = original_pr = 0x06012346
    memory: dict[int, int] = {cave_addr + 0x480: 0}
    pc = cave_addr
    calls = 0
    errors: list[str] = []
    for _ in range(100):
        off = pc - cave_addr
        if not 0 <= off < POOL_OFF:
            return errors + [f"execution left code at 0x{pc:08X}"]
        word = struct.unpack_from(">H", tramp, off)[0]
        reg = (word >> 8) & 15
        next_pc = pc + 2
        if (word & 0xFF0F) == 0x2F06:
            regs[15] -= 4
            memory[regs[15]] = regs[(word >> 4) & 15]
        elif word == 0x4F22:
            regs[15] -= 4
            memory[regs[15]] = pr
        elif word == 0x4F26:
            pr = memory[regs[15]]
            regs[15] += 4
        elif (word & 0xF0FF) == 0x60F6:
            regs[reg] = memory[regs[15]]
            regs[15] += 4
        elif (word & 0xF000) == 0xD000:
            target = ((pc + 4) & ~3) + (word & 255) * 4
            regs[reg] = struct.unpack_from(">I", tramp, target - cave_addr)[0]
        elif (word & 0xF000) == 0xE000:
            value = word & 255
            regs[reg] = value if value < 128 else value - 256
        elif word == 0x6102:
            regs[1] = memory[regs[0]]
        elif word == 0x7101:
            regs[1] = (regs[1] + 1) & 0xFFFFFFFF
        elif word == 0x2012:
            memory[regs[0]] = regs[1]
        elif (word & 0xF0FF) in (0x400B, 0x402B):
            target = regs[reg]
            if tramp[off + 2:off + 4] != b"\x00\x09":
                return errors + ["non-NOP jump/call delay slot"]
            if (word & 255) == 0x0B:
                calls += 1
                if target != RENDER_FN or regs[4:8] != [layout, scale, cave_addr + TEXT_OFF, vdp1]:
                    errors.append("renderer target/arguments differ from report")
                # A callee may overwrite r0-r7 and PR. Give each a distinct value.
                regs[:8] = [0xBAD00000 + i for i in range(8)]
                pr = pc + 4
                next_pc = pc + 4
            else:
                if target != RESUME_ADDR:
                    errors.append("jump does not resume the original voice handler")
                if regs[1:15] != initial[1:15]:
                    errors.append("incoming r1-r14 were not restored")
                if pr != original_pr:
                    errors.append("incoming PR was not restored")
                if regs[15] != initial[15] - 24:
                    errors.append("original prologue stack depth was not preserved")
                expected_stack = [initial[i] for i in (14, 13, 12, 11, 10)] + [original_pr]
                actual_stack = [memory.get(initial[15] - 4 * (i + 1)) for i in range(6)]
                if actual_stack != expected_stack:
                    errors.append("original prologue stack values were corrupted")
                if calls != 1 or memory[cave_addr + 0x480] != 1:
                    errors.append("expected one render call and one counter increment")
                return errors
        elif word != 0x0009:
            return errors + [f"unsupported instruction {word:04X} at 0x{pc:08X}"]
        pc = next_pc
    return errors + ["trampoline did not resume within instruction budget"]


def main() -> int:
    if not SEN.is_file():
        print(f"missing {SEN}; run tools/patch-subtitle-hook.py first")
        return 1
    if not REPORT.is_file():
        print(f"missing {REPORT}; run tools/patch-subtitle-hook.py first")
        return 1

    data = SEN.read_bytes()
    src = SEN_SRC.read_bytes()
    rep = json.loads(REPORT.read_text(encoding="utf-8"))

    check(False, "runtime-rejected design: FACE resource hook and live game-state cave; see subtitle-hook.md section 11")

    check(len(data) == SEN_SIZE, f"SEN.BIN size {len(data):#x} != {SEN_SIZE:#x}")

    hook_off = HOOK_ADDR - BASE
    cave_addr = int(rep["cave"]["addr"], 16)
    cave_off = cave_addr - BASE
    used = rep["cave"]["used"]
    text = bytes.fromhex(rep["encoded"])
    vdp1 = int(rep["render"]["vdp1_addr"], 16)

    # --- 1. hook stub -------------------------------------------------------
    hook = data[hook_off:hook_off + 12]
    check(hook[:6] == bytes.fromhex("D001402B0009"),
          f"hook opcodes are {hook[:6].hex()}, expected d001 402b 0009")
    check(struct.unpack_from(">I", hook, 8)[0] == cave_addr,
          "hook literal does not point at the trampoline")
    check(src[hook_off:hook_off + 12] == HOOK_ORIGINAL,
          "hook source bytes differ from the replay list")

    # --- 2. resume point untouched -----------------------------------------
    resume_off = RESUME_ADDR - BASE
    check(data[resume_off:resume_off + 2] == RESUME_ORIGINAL,
          "resume instruction changed; the trampoline would re-enter wrong code")

    # --- 3. trampoline shape ------------------------------------------------
    tramp = data[cave_off:cave_off + used]
    check(tramp[:12] == HOOK_ORIGINAL,
          "trampoline does not replay the six overwritten instructions")

    # pushes must mirror pops exactly
    words = [struct.unpack_from(">H", tramp, i)[0] for i in range(0, POOL_OFF, 2)]
    pushes = [(w >> 4) & 0xF for w in words if (w & 0xFF06) == 0x2F06]
    pops = [(w >> 8) & 0xF for w in words if (w & 0xF0FF) == 0x60F6]
    # The first five pushes belong to the replayed original prologue; the
    # original voice handler's epilogue pops those. Our eight must be undone.
    check(pushes[:5] == [14, 13, 12, 11, 10],
          f"replayed prologue should save r14..r10, got {pushes[:5]}")
    check(pushes[5:] == list(reversed(pops)),
          f"stack imbalance: extra saves {pushes[5:]} vs pops {pops}")
    check(len(pops) == 8, f"expected 8 restores (r7..r0), got {len(pops)}")
    for error in execution_errors(tramp, cave_addr, rep["render"]["layout"],
                                  rep["render"]["scale"], vdp1):
        check(False, error)

    # literal pool
    pool = struct.unpack_from(">IIIII", tramp, POOL_OFF)
    check(pool[0] == cave_addr + TEXT_OFF, "text pointer is not cave+TEXT_OFF")
    check(pool[1] == vdp1, "vdp1 literal mismatch")
    check(pool[2] == RENDER_FN, "render literal mismatch")
    check(pool[3] == RESUME_ADDR, "resume literal mismatch")
    check(pool[4] == cave_addr + 0x480, "counter literal mismatch")

    # --- 4. text block ------------------------------------------------------
    check(used <= 0x480, "trampoline/text overlaps counter")
    text_off = cave_off + TEXT_OFF
    check(data[text_off:text_off + len(text)] == text, "text block mismatch")
    check(text.endswith(b"\x00\x1b"),
          "text must end with 00 1B; the renderer only stops on that pair")

    # --- 5. renderer still intact ------------------------------------------
    rnd = data[RENDER_FN - BASE:RENDER_FN - BASE + len(RENDER_PROLOGUE)]
    check(rnd == RENDER_PROLOGUE, "0x06004ECA prologue changed")

    # --- 6. everything else outside the patch is untouched ------------------
    diff = [i for i in range(len(src)) if src[i] != data[i]]
    outside = [i for i in diff
               if not (hook_off <= i < hook_off + 12)
               and not (cave_off <= i < cave_off + used)]
    check(not outside,
          f"{len(outside)} unexpected byte changes, first at 0x{outside[0]:X}" if outside else "")
    notes.append(f"changed bytes: {len(diff)} "
                 f"(hook 12 + trampoline {used})")

    # --- 7. counter slot starts at zero ------------------------------------
    ctr = data[cave_off + 0x480:cave_off + 0x484]
    check(ctr == b"\x00\x00\x00\x00", f"counter slot not zero at build time: {ctr.hex()}")

    print(f"SEN.BIN      : {SEN.name}  {len(data)} B")
    print(f"hook         : 0x{HOOK_ADDR:08X}  {hook.hex()}")
    print(f"trampoline   : 0x{cave_addr:08X}  {used} B of {rep['cave']['capacity']}")
    print(f"render call  : 0x{RENDER_FN:08X}(r4={rep['render']['layout']}, "
          f"r5={rep['render']['scale']}, r6=text, r7=0x{vdp1:08X})")
    print(f"subtitle     : {rep['text']!r}  {text.hex()}")
    print(f"counter      : 0x{pool[4]:08X}")
    for n in notes:
        print(f"note         : {n}")

    if problems:
        print("\nFAILED")
        for p in problems:
            if p:
                print("  - " + p)
        return 1
    print("\nOK — subtitle hook verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
