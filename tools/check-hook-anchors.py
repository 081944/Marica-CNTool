"""Verify the static anchors the subtitle hook depends on.

Read-only. Every check maps to a claim in docs/subtitle-hook.md.  If any
anchor drifts, the hook design must be re-calibrated before patching.

    python tools/check-hook-anchors.py
"""
from __future__ import annotations

import csv
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEN = ROOT / "unpacked" / "japan" / "SEN.BIN"
BOOT = ROOT / "unpacked" / "japan" / "BOOT.BIN"
MANIFEST = ROOT / "analysis" / "file-manifest.csv"

SEN_BASE = 0x06002000
BOOT_BASE = 0x060F0000  # Dynamically verified; the former 0x06004000 base was wrong.

SEN_SIZE = 0x7A894
BOOT_ENTRY = 0xB08E            # bsr 0x06004120
BOOT_CAVE = (0x70AC, 0x8F7E)   # file offsets, all zero, unreferenced
VOICE_BUILDER = 0x1BEC         # file offset: mov.l "PCM0000.AIF",r3
PCM_TEMPLATE = 0x33BCF
CODE_TABLE = 0x630E8
CODE_COUNT = 0x0561
FONT_OFFSET = 0xE000
FONT_BASE = 0x060CE000

# --- 第一版字幕补丁依赖的锚点（见 docs/subtitle-hook.md §9）--------------
VOICE_OP1D = 0xDB5C            # file offset of 0x0600FB5C
HOOK_ORIGINAL = bytes.fromhex("2FE62FD62FC62FB62FA64F22")
RENDER_FN = 0x2ECA             # file offset of 0x06004ECA
RENDER_PROLOGUE = bytes.fromhex("6053D32E2FE62FD62FC62FB62FA62F966A632F864F22")
VDP1_SLOT_TABLE = 0x63D60      # file offset of 0x06065D60
CAVE_OFF = 0x79F68             # file offset of 0x0607BF68
CAVE_SIZE = 1182


def u32(data: bytes, off: int) -> int:
    return struct.unpack_from(">I", data, off)[0]


def u16(data: bytes, off: int) -> int:
    return struct.unpack_from(">H", data, off)[0]


def main() -> int:
    failures: list[str] = []
    notes: list[str] = []

    sen = SEN.read_bytes()
    boot = BOOT.read_bytes()

    def check(name: str, ok: bool, detail: str) -> None:
        print(f"[{'OK ' if ok else 'FAIL'}] {name}: {detail}")
        if not ok:
            failures.append(name)

    check("SEN.BIN 大小", len(sen) == SEN_SIZE, f"{len(sen)} (期望 {SEN_SIZE})")
    check("BOOT.BIN 首指令", u16(boot, 0) == BOOT_ENTRY, f"{u16(boot, 0):04X}")

    # 1) SEN.BIN 基址证据：语音文件名模板必须被 0x06003BEC 以字面量引用
    template_addr = SEN_BASE + PCM_TEMPLATE
    check("PCM 模板字符串",
          sen[PCM_TEMPLATE:PCM_TEMPLATE + 11] == b"PCM0000.AIF",
          sen[PCM_TEMPLATE:PCM_TEMPLATE + 11].decode("ascii", "replace"))
    literal_hits = []
    for off in range(0, len(sen) - 3, 2):
        if u32(sen, off) == template_addr:
            literal_hits.append(off)
    check("模板字面量唯一", len(literal_hits) == 1,
          f"{[hex(x) for x in literal_hits]}")
    if literal_hits:
        check("模板字面量位置", literal_hits[0] == 0x1D0C,
              f"0x{literal_hits[0]:X}")
        check("引用点仍是代码", u16(sen, VOICE_BUILDER) == 0xD347,
              f"0x{VOICE_BUILDER:X} = {u16(sen, VOICE_BUILDER):04X}")

    # 2) 字库 / 码表 / 计数：各只有一处字面量，才能整体重定向
    for name, lit_off, expect in (
        ("字库基址", 0x2AE4, FONT_BASE),
        ("码表基址", 0x2AE0, SEN_BASE + CODE_TABLE),
        ("索引表基址", 0x2ADC, SEN_BASE + CODE_TABLE + CODE_COUNT * 2),
        ("码表计数", 0x2AD2, CODE_COUNT),
    ):
        actual = u16(sen, lit_off) if name == "码表计数" else u32(sen, lit_off)
        check(name, actual == expect, f"0x{lit_off:X} -> 0x{actual:X}")

    check("字库窗口落点",
          sen[CODE_TABLE + CODE_COUNT * 2:CODE_TABLE + CODE_COUNT * 2 + 2]
          == b"\x00\x00",
          "码表第 1378 项应为 0x0000")

    # 2b) Historical hook: this is a FACE resource loader, NOT a voice handler.
    hook_off = VOICE_OP1D
    check("旧 FACE 入口前导", sen[hook_off:hook_off + 12] == HOOK_ORIGINAL,
          sen[hook_off:hook_off + 12].hex())
    check("旧 FACE 入口后继", u16(sen, hook_off + 12) == 0xD32B,
          f"0x{hook_off + 12:X} = {u16(sen, hook_off + 12):04X}（应为 d32b）")
    face_ptr = u32(sen, 0xDC18)
    check("旧 hook 确为 PCM 路径", False,
          f"0x0600FC18 -> 0x{face_ptr:08X} = {sen[face_ptr - SEN_BASE:face_ptr - SEN_BASE + 11]!r}，不是 PCM")

    # 2c) 文本渲染入口 0x06004ECA
    check("渲染入口序言", sen[RENDER_FN:RENDER_FN + len(RENDER_PROLOGUE)]
          == RENDER_PROLOGUE, sen[RENDER_FN:RENDER_FN + len(RENDER_PROLOGUE)].hex())
    check("渲染入口结果符", u16(sen, 0x2F78) == 0x881B,
          "0x06004F78 应是 cmp/eq #27（00 1B 结束）")

    # 2d) 12 个 VDP1 文本纹理槽
    slots = [u32(sen, VDP1_SLOT_TABLE + i * 4) for i in range(12)]
    check("纹理槽全在 VDP1 VRAM", all(0x25C00000 <= s < 0x25C80000 for s in slots),
          f"{[hex(s) for s in slots[:3]]}...")
    check("槽 0 起点", slots[0] == 0x25C152C0, f"0x{slots[0]:08X}")

    # 2e) 代码洞：全零且无字面量指向
    lo2 = CAVE_OFF
    hi2 = CAVE_OFF + CAVE_SIZE
    check("SEN 代码洞全零", sen[lo2:hi2] == bytes(CAVE_SIZE), f"0x{lo2:X}+{CAVE_SIZE}")
    # The old check tested pool LOCATIONS, not the pointer VALUES loaded from
    # those pools; it also omitted SH-2 PC alignment. Both hid real BSS users.
    hit = []
    for off in range(0, len(sen) - 1, 2):
        if (u16(sen, off) & 0xF000) != 0xD000:
            continue
        pool = ((SEN_BASE + off + 4) & ~3) - SEN_BASE + (u16(sen, off) & 255) * 4
        if pool + 4 > len(sen):
            continue
        pointer = u32(sen, pool)
        if SEN_BASE + lo2 <= pointer < SEN_BASE + hi2:
            hit.append((hex(SEN_BASE + off), hex(pointer)))
    check("SEN 代码洞无字面量引用", not hit, f"{hit[:8]} (共 {len(hit)} 处)")
    check("SEN 代码洞运行时未占用", False,
          "已证实 0x0606A8F2 写入 0x0607BF68；此区为游戏状态，禁止放补丁")

    # 3) Historical BOOT cave: zero-filled active state, never inject here.
    lo, hi = BOOT_CAVE
    check("洞大小", hi - lo >= 4096, f"{hi - lo} B")
    check("洞内容全零", boot[lo:hi] == bytes(hi - lo), "未通过则不可用")
    refs = []
    for off in range(0, len(boot) - 3, 2):
        value = u32(boot, off)
        if BOOT_BASE + lo <= value < BOOT_BASE + hi:
            refs.append(hex(off))
    check("洞无引用", not refs, f"{refs[:4]}")

    # 4) 数据轨尾部空闲扇区（载荷落点）
    total = 273384
    end = 0
    for row in csv.DictReader(MANIFEST.open(encoding="utf-8-sig")):
        try:
            lba = int(row["lba"])
            sectors = int(row["sectors"])
        except (KeyError, ValueError):
            continue
        if lba >= total:
            continue
        end = max(end, lba + sectors)
    free = total - end
    check("尾部空闲扇区", free >= 64,
          f"LBA {end}..{total - 1}，{free} 扇区 / {free * 2} KiB")
    notes.append(f"载荷起始 LBA = {end}（FAD {end + 150}）")

    print()
    for note in notes:
        print("note:", note)
    if failures:
        print(f"\n{len(failures)} 项锚点漂移：{', '.join(failures)}")
        return 1
    print("\n全部锚点与 docs/subtitle-hook.md 一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
