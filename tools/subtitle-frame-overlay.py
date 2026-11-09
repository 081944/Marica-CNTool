"""Debugger prototype: append a native text sprite after SEN's VDP1 upload.

Uses the current scene's checked-unused 0x77000 VRAM page and existing CRAM
colors. These are scene-specific prototype choices, not a global allocation.
"""
import importlib.util
from pathlib import Path
import struct

spec = importlib.util.spec_from_file_location("render_probe", Path(__file__).with_name("subtitle-render-probe.py"))
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)

BASE = 0x22403000
HOOK_SLOT = 0x06003420
ORIGINAL = 0x06020816
COPY = 0x06020FB0
COUNT = 0x06061490
COMMAND = BASE + 0x300
CLUT = BASE + 0x340
COUNTER = BASE + 0x400
ENABLED = BASE + 0x404
REMAINING = BASE + 0x408
TEXTURE = 0x25C77000
LUT_VRAM = TEXTURE + 896


def build():
    b = render.Builder(BASE)
    b.word(0x4F22)  # retain the caller's PR across the original upload
    b.literal(3, ORIGINAL)
    b.word(0x430B)
    b.word(0x0009)
    for r in range(8):
        b.word(0x2F06 | r << 4)
    for word in (0x4F12, 0x4F02, 0x4F03):
        b.word(word)
    branches = []
    def skip_if_true():
        branches.append(len(b.data))
        b.word(0x8900)
    b.literal(0, ENABLED)
    b.word(0x6102)
    b.word(0x2118)  # tst r1,r1
    skip_if_true()
    b.literal(0, REMAINING)
    b.word(0x6102)
    b.word(0x2118)
    skip_if_true()
    b.word(0x71FF)  # one tick per original command upload, not per debugger poll
    b.word(0x2012)
    b.literal(0, COUNT)
    b.word(0x6101)
    b.word(0x611D)
    b.word(0x2118)
    skip_if_true()
    b.literal(2, 512)
    b.word(0x3122)  # cmp/hs r2,r1
    skip_if_true()
    def copy(dst, src, size):
        b.literal(4, dst)
        b.literal(5, src)
        b.literal(6, size)
        b.literal(1, COPY)
        b.word(0x410B)
        b.word(0x0009)
    copy(TEXTURE, render.OUTPUT, render.OUTPUT_SIZE)
    copy(LUT_VRAM, CLUT, 32)
    b.literal(0, COUNT)
    b.word(0x6001)
    b.word(0x600D)
    b.word(0x70FF)
    for word in (0x4008, 0x4008, 0x4000):
        b.word(word)
    b.literal(4, 0x25C00000)
    b.word(0x340C)
    b.word(0x6041)  # final command must be an end marker
    b.word(0x4011)  # cmp/pz r0 (mov.w sign-extended bit 15)
    skip_if_true()
    b.literal(5, COMMAND)
    b.word(0xE640)
    b.literal(1, COPY)
    b.word(0x410B)
    b.word(0x0009)
    b.literal(0, COUNTER)
    for word in (0x6102, 0x7101, 0x2012):
        b.word(word)
    finish = len(b.data)
    for off in branches:
        disp = (finish - (off + 4)) // 2
        if not -128 <= disp <= 127:
            raise ValueError("conditional branch out of range")
        struct.pack_into(">H", b.data, off, 0x8900 | disp & 255)
    for word in (0x4F07, 0x4F06, 0x4F16):
        b.word(word)
    for r in reversed(range(8)):
        b.word(0x60F6 | r << 8)
    for word in (0x4F26, 0x000B, 0x0009):
        b.word(word)
    blob = bytearray(b.finish())
    if len(blob) > 0x300:
        raise ValueError("code overlaps sprite template")
    blob += bytes(0x300 - len(blob))
    sprite = [0, 0, 0x0088, (LUT_VRAM - 0x25C00000) // 8,
              (TEXTURE - 0x25C00000) // 8, 0x0E10, 132, 212] + [0] * 8
    blob += struct.pack(">16H", *sprite)
    blob += struct.pack(">16H", 0x8000, *([0] * 15))
    # SPTYPE=3, CRAM sprite offset=0x300, priority selector 3 maps to priority 7.
    # Existing CRAM 0x301 is white and 0x309 is black in the checked scene.
    clut = [0] * 16
    clut[2], clut[15] = 0x6001, 0x6009
    blob += struct.pack(">16H", *clut)
    blob += bytes(0x400 - len(blob))
    blob += struct.pack(">III", 0, 1, render.HOLD_FRAMES)
    return bytes(blob)
