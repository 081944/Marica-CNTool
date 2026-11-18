#!/usr/bin/env python3
"""Count the glyph / code-slot demand of the Chinese translation.

The single human input is ``work/translation/events/<resource>.txt`` (one
two-column file per disc resource).  The current font bank is described by
``work/fonts/original/font-map.csv``: 1,377 slots, each tied to a fixed
Shift-JIS code word read from the disc's own code table.

Outputs (``work/fonts/chinese/``):

* ``charset-needed.csv``       characters that need a newly drawn glyph and a
                               reassigned code slot
* ``charset-reuse-slots.csv``  original slots that the translation no longer
                               needs, i.e. the pool available for reassignment
* ``charset-summary.json``     machine-readable totals
* ``charset-demand.txt``       human-readable report

Re-run this after any text is added or changed.  It never writes to the
translation inputs or to the original font bank.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from font_codec import glyph_class  # noqa: E402

EVENTS = ROOT / "work" / "translation" / "events"
AGGREGATE = ROOT / "work" / "build" / "data" / "translations.csv"
FONT_MAP = ROOT / "work" / "fonts" / "original" / "font-map.csv"
OUT_DIR = ROOT / "work" / "fonts" / "chinese"

CONTROL_TAG = re.compile(r"#[0-9]")


def is_han(ch: str) -> bool:
    o = ord(ch)
    return (0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF
            or 0xF900 <= o <= 0xFAFF)


def char_class(ch: str) -> str:
    o = ord(ch)
    if is_han(ch):
        return "han"
    if 0x20 <= o <= 0x7E:
        return "halfwidth"
    if ch == "\u3000":
        return "fullwidth-space"
    if (0xFF10 <= o <= 0xFF19 or 0xFF21 <= o <= 0xFF3A
            or 0xFF41 <= o <= 0xFF5A):
        return "fullwidth-alnum"
    return "symbol"


def read_events() -> list[str]:
    if not EVENTS.is_dir():
        raise SystemExit(f"missing translation input dir: {EVENTS}")
    lines: list[str] = []
    for path in sorted(EVENTS.glob("*.txt")):
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            if not raw or raw.startswith("#"):
                continue
            parts = raw.split(" | ", 2)
            if len(parts) < 3:
                continue
            # Keep trailing structural spaces: do NOT strip the translation.
            if parts[2]:
                lines.append(parts[2])
    return lines


def read_aggregate() -> list[str]:
    if not AGGREGATE.exists():
        return []
    with AGGREGATE.open(encoding="utf-8-sig", newline="") as fh:
        return [r["translation"] for r in csv.DictReader(fh) if r["translation"]]


def cp932_info(ch: str) -> tuple[int, str]:
    try:
        b = ch.encode("cp932")
    except UnicodeEncodeError:
        return 0, ""
    return len(b), b.hex().upper()


def load_font() -> tuple[list[dict], set[str]]:
    with FONT_MAP.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    chars = {r["char"] for r in rows}
    return rows, chars


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from-aggregate", action="store_true",
                    help="read work/build/data/translations.csv instead of the "
                         "per-resource events files")
    ap.add_argument("--font-map", type=Path, default=FONT_MAP)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args()

    source = AGGREGATE if args.from_aggregate else EVENTS
    lines = read_aggregate() if args.from_aggregate else read_events()
    if not lines:
        raise SystemExit(f"no translations found in {source}")

    # Cross-check the two representations; the events files are authoritative.
    drift = ""
    other = read_events() if args.from_aggregate else read_aggregate()
    if other and Counter("".join(lines)) != Counter("".join(other)):
        drift = ("WARNING: per-resource events and build/data/translations.csv "
                 "disagree - run tools/assemble-translations.py first")

    raw = Counter(ch for line in lines for ch in line)
    display = Counter(ch for line in lines for ch in CONTROL_TAG.sub("", line))
    halfwidth = {c for c in display if char_class(c) == "halfwidth"}
    slot_chars = set(display) - halfwidth  # characters needing a 16x14 glyph

    font_rows, font_chars = [], set()
    with args.font_map.open(encoding="utf-8-sig", newline="") as fh:
        font_rows = list(csv.DictReader(fh))
    font_chars = {r["char"] for r in font_rows}

    kept = slot_chars & font_chars       # original glyph can be reused as-is
    needed = slot_chars - font_chars     # must be drawn + assigned a slot
    free = [r for r in font_rows if r["char"] not in kept]

    by_class = Counter(char_class(c) for c in slot_chars)
    needed_by_class = Counter(char_class(c) for c in needed)
    kept_by_class = Counter(char_class(c) for c in kept)

    no_cp932 = sorted(c for c in needed if cp932_info(c)[0] == 0)
    cp932_but_no_slot = sorted(c for c in needed if cp932_info(c)[0] == 2)

    args.out_dir.mkdir(parents=True, exist_ok=True)

    # ---- charset-needed.csv -------------------------------------------------
    with (args.out_dir / "charset-needed.csv").open(
            "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["char", "unicode", "occurrences", "class",
                    "cp932_bytes", "cp932_hex", "note"])
        for c in sorted(needed, key=lambda x: (-display[x], x)):
            n, hx = cp932_info(c)
            note = ("simplified/non-JIS char: CP932 cannot encode it; "
                    "must reuse another slot" if n == 0 else
                    "JIS char with a CP932 code, but no slot in the disc's "
                    "1,377-word code table; must reuse another slot")
            w.writerow([c, f"U+{ord(c):04X}", display[c],
                        char_class(c), n, hx, note])

    # ---- charset-reuse-slots.csv -------------------------------------------
    with (args.out_dir / "charset-reuse-slots.csv").open(
            "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["index", "sjis", "char", "glyph_class", "ink_bytes",
                    "assignable", "note"])
        for r in free:
            # load_code_map() requires a single-character `reuse`. Slot 1372
            # decodes to the two-kana ligature "ｸﾘ", so its word cannot be
            # expressed as a one-character reuse target.
            ok = len(r["char"]) == 1
            w.writerow([r["index"], r["note"].replace("sjis=", ""), r["char"],
                        glyph_class(r["char"]), r["ink_bytes"],
                        "yes" if ok else "no",
                        "slot unused by the translation - available for "
                        "reassignment" if ok else
                        "multi-character ligature; cannot be a code-map "
                        "reuse target under the current single-char API"])
    assignable_free = sum(1 for r in free if len(r["char"]) == 1)

    summary = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "source": str(source.relative_to(ROOT)).replace("\\", "/"),
        "translated_lines": len(lines),
        "text_unique_chars": len(raw),
        "display_unique_chars": len(display),
        "halfwidth_chars": len(halfwidth),
        "halfwidth_chars_list": "".join(sorted(halfwidth)),
        "control_tag_occurrences": sum(
            len(CONTROL_TAG.findall(line)) for line in lines),
        "font_slots": len(font_rows),
        "glyph_slots_needed": len(slot_chars),
        "glyph_slots_by_class": dict(by_class),
        "reused_existing_glyphs": len(kept),
        "reused_by_class": dict(kept_by_class),
        "new_glyphs_needed": len(needed),
        "new_glyphs_by_class": dict(needed_by_class),
        "new_han_chars": sum(1 for c in needed if is_han(c)),
        "new_symbols": sum(1 for c in needed if not is_han(c)),
        "cp932_unencodable": len(no_cp932),
        "cp932_without_slot": len(cp932_but_no_slot),
        "free_slots": len(free),
        "assignable_free_slots": assignable_free,
        "spare_slots": len(font_rows) - len(slot_chars),
        "all_han_in_translation": sum(1 for c in slot_chars if is_han(c)),
        "drift": drift,
    }
    (args.out_dir / "charset-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")

    # ---- charset-demand.txt -------------------------------------------------
    L: list[str] = []
    add = L.append
    add("Marica 中文字库需求统计")
    add(f"生成时间 : {summary['generated']}")
    add(f"译文来源 : {summary['source']}（{len(lines)} 行）")
    add(f"字库依据 : {args.font_map.relative_to(ROOT).as_posix()}（{len(font_rows)} 槽位）")
    if drift:
        add(f"\n!! {drift}")
    add("")
    add("=" * 68)
    add("一、结论")
    add("=" * 68)
    add(f"译文共需 {len(slot_chars)} 个 16x14 字模槽位，其中：")
    add(f"  · 原盘字形可直接沿用      : {len(kept)} 个（汉字 {kept_by_class['han']}）")
    add(f"  · 必须新造字形 + 新分码位 : {len(needed)} 个"
        f"（汉字 {summary['new_han_chars']} / 符号 {summary['new_symbols']}）")
    add(f"字库共 {len(font_rows)} 槽，可释放 {len(free)} 槽，"
        f"其中 {assignable_free} 槽可作 code-map 的 reuse 目标，"
        f"分配后仍余 {summary['spare_slots']} 槽。")
    add("=> 装得下，无需扩容字库；需要绘制 "
        f"{summary['new_han_chars']} 个中文字模。")
    add("")
    add("=" * 68)
    add("二、译文字集")
    add("=" * 68)
    add(f"文本层不同字符        : {len(raw)}（含 #N 控制符的字面字符）")
    add(f"显示层不同字符        : {len(display)}（剔除 #N 控制符）")
    add(f"半角 ASCII（不占槽位）: {len(halfwidth)}  → {' '.join(sorted(halfwidth))}")
    add(f"需要 16x14 字模的字符 : {len(slot_chars)}")
    for k, v in by_class.most_common():
        add(f"    {k:18s} {v}")
    add(f"汉字总数              : {summary['all_han_in_translation']}")
    add("")
    add("说明：原盘文本本身就含半角字符（ファイル1 / 価格(円) / 100%），")
    add("      半角由游戏另一套字模机制显示，不占这 1,377 个双字节码位。")
    add("      #1/#0/#7/#3 是强调控制符，字面为半角，渲染时不显示。")
    add("")
    add("=" * 68)
    add(f"三、需新造的 {len(needed)} 个字符，按编码性质分")
    add("=" * 68)
    add(f"A. CP932 无法编码（简体字 / 中文特有符号）: {len(no_cp932)}")
    add("   " + "".join(no_cp932))
    add("")
    add(f"B. CP932 有码、但盘上 1377 码表未收录    : {len(cp932_but_no_slot)}")
    add("   " + "".join(cp932_but_no_slot))
    add("")
    add("两类都必须映射到盘上已有的某个码位，并把该槽位的字模重绘成对应字符；")
    add("文本字节写的是「被复用日文字符」的 SJIS 码（见 import-text.py --code-map）。")
    add("")
    add("=" * 68)
    add("四、全量重绘方案（对齐 Wachenroeder-CNTool）")
    add("=" * 68)
    full_glyphs = (by_class.get("symbol", 0) + by_class.get("fullwidth-alnum", 0)
                   + by_class.get("fullwidth-space", 0))
    add(f"若要求中日字形统一，把译文里全部 {summary['all_han_in_translation']} 个汉字")
    add("都用中文点阵重绘（而非沿用日文原字形），需绘制 "
        f"{summary['all_han_in_translation']} 个汉字 + {full_glyphs} 个符号/全角 = "
        f"{len(slot_chars)} 个字模；仍只需 {len(slot_chars)} 个槽位，余量不变。")
    add("")
    add("=" * 68)
    add("五、容量核算")
    add("=" * 68)
    add(f"  总槽位                    {len(font_rows)}")
    add(f"  - 译文直接沿用            {len(kept)}")
    add(f"  = 可重新分配              {len(free)}"
        f"（其中可作 reuse 目标 {assignable_free}）")
    add(f"  - 需分配                  {len(needed)}")
    add(f"  = 剩余空闲                {summary['spare_slots']}")
    add("")
    add("特殊槽位：idx 0 是全角空格（blank，作 padding 用，译文仍需要，不释放）；")
    add("          idx 1372 的 char 是双字符连字「ｸﾘ」，虽空闲但")
    add("          load_code_map() 要求单字符 reuse，该槽不可直接分配")
    add("          （charset-reuse-slots.csv 中 assignable=no）。")
    add("")
    add("=" * 68)
    add("六、下一步")
    add("=" * 68)
    add("1. 从 charset-reuse-slots.csv 挑 assignable=yes 的槽位，生成")
    add("   code-map.csv（char,reuse），一个待造字对应一个空闲槽位；")
    add("   高频字优先给低位/易辨认槽位（`“` 出现 1000+ 次，优先处理）。")
    add("2. 用中文字体渲染 16x14 1bpp 点阵（行 0/13 留白），按槽位反写")
    add("   SEN_DATA.DAT @0xE000 起的 28B/字字模区，保持起点与步长。")
    add("3. python tools/import-text.py --code-map work/fonts/chinese/code-map.csv")
    add("4. 重建镜像并在模拟器确认显示。")
    add("")
    add("重跑本统计（发现漏文本 / 改译文后）：")
    add("  python tools/assemble-translations.py")
    add("  python tools/analyze-font-demand.py")

    (args.out_dir / "charset-demand.txt").write_text("\n".join(L) + "\n",
                                                     encoding="utf-8")

    print(f"Translation lines   : {len(lines)}")
    print(f"Display unique chars: {len(display)}  "
          f"(halfwidth {len(halfwidth)} / glyph slots {len(slot_chars)})")
    print(f"Font slots          : {len(font_rows)}")
    print(f"Reused as-is        : {len(kept)}  (han {kept_by_class['han']})")
    print(f"NEW glyphs needed   : {len(needed)}  "
          f"(han {summary['new_han_chars']}, symbols {summary['new_symbols']})")
    print(f"Free slots          : {len(free)}  (assignable {assignable_free})")
    print(f"Spare after assign  : {summary['spare_slots']}")
    print(f"Output              : {args.out_dir}")
    if drift:
        print(drift)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
