#!/usr/bin/env python3
"""Offline 1:1 layout preview using the actual disc/shared glyph banks.

Renders the same 16x14 cells the game draws, so padding, indentation and
column width are visible without starting an emulator.  Three modes:

* fixed UI  - draws the original slot box; tool-added tail padding is shown
              as orange placeholder cells (the usual cause of menu drift);
* dialogue  - one sentence group as stacked original/Chinese line pairs;
* subtitle  - 320 px centred pages using the runtime advance table.

Examples::

  python tools/preview-layout.py --id 003717 --id 004176
  python tools/preview-layout.py --unit U0002 --limit 3
  python tools/preview-layout.py --voice FLD_M0B_PCM2557
  python tools/preview-layout.py --sample 5
  python tools/preview-layout.py --text "　　装　备　　"

Only PNG/CSV files under ``work/build/proofread/preview`` are written.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

CATALOG = ROOT / "work/text/catalog/text-catalog.csv"
TRANSLATIONS = ROOT / "work/build/translations.csv"
WRITEBACK = ROOT / "work/build/text-writeback.csv"
GROUPS = ROOT / "analysis/translation-sentence-groups.csv"
VOICE_JSON = ROOT / "work/build/voice-subtitles.json"
PROOFREAD = ROOT / "work/build/proofread"
CN_BANK = ROOT / "work/fonts/chinese/font-16x14-cn.bin"
JP_BANK = ROOT / "work/fonts/original/font-16x14.bin"
PLAN = ROOT / "work/fonts/chinese/charset-plan.csv"
ORIGINAL_MAP = ROOT / "work/fonts/original/font-map.csv"
ADVANCES = ROOT / "work/build/voice-subtitle-assets/shared-advances.bin"

GLYPH_W, GLYPH_H, GLYPH_BYTES = 16, 14, 28
CELL_W = 16
CTRL = re.compile(r"#[0-9]")
MAX_WIDTH = 300

INK = (26, 26, 26)
GRID = (232, 232, 232)
BLANK = (246, 246, 246)
PAD_FILL = (253, 232, 208)
PAD_EDGE = (224, 158, 88)
MARK = (192, 80, 80)
LABEL = (90, 90, 90)
BG = (255, 255, 255)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def font(size: int = 12):
    for name in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class Bank:
    def __init__(self, path: Path, plan_rows: list[dict], original_rows: list[dict]):
        self.data = path.read_bytes()
        self.slots: dict[str, int] = {}
        for row in plan_rows:
            if row.get("char"):
                self.slots[row["char"]] = int(row["slot_index"])
        for row in original_rows:
            if row.get("char") and row["char"] not in self.slots:
                self.slots[row["char"]] = int(row["index"])
        if " " not in self.slots and "　" in self.slots:
            self.slots[" "] = self.slots["　"]
        self.advances = ADVANCES.read_bytes()

    def slot(self, ch: str) -> int | None:
        return self.slots.get(ch)

    def glyph(self, slot: int) -> Image.Image:
        block = self.data[slot * GLYPH_BYTES:(slot + 1) * GLYPH_BYTES]
        if len(block) < GLYPH_BYTES:
            return Image.new("L", (GLYPH_W, GLYPH_H), 255)
        img = Image.new("L", (GLYPH_W, GLYPH_H), 255)
        px = img.load()
        for r in range(GLYPH_H):
            row = int.from_bytes(block[r * 2:r * 2 + 2], "big")
            for c in range(GLYPH_W):
                if row & (1 << (GLYPH_W - 1 - c)):
                    px[c, r] = 0
        return img

    def advance(self, ch: str) -> int:
        slot = self.slot(ch)
        if slot is None or slot >= len(self.advances):
            return 16
        return max(1, self.advances[slot])

    def draw_cell(self, canvas: Image.Image, ch: str, x: int, y: int,
                  blank: bool = False, padded: bool = False) -> int:
        d = ImageDraw.Draw(canvas)
        if blank or ch in "　 ":
            d.rectangle([x, y, x + CELL_W - 1, y + GLYPH_H - 1],
                        fill=PAD_FILL if padded else BLANK,
                        outline=PAD_EDGE if padded else GRID)
            return CELL_W
        slot = self.slot(ch)
        if slot is None:
            d.rectangle([x, y, x + CELL_W - 1, y + GLYPH_H - 1],
                        fill=(255, 235, 235), outline=MARK)
            d.text((x + 3, y + 1), "?", fill=MARK, font=font(10))
            return CELL_W
        canvas.paste(self.glyph(slot).convert("RGB"), (x, y))
        return CELL_W

    def draw_line(self, canvas: Image.Image, text: str, x: int, y: int,
                  padded_chars: int = 0, variable: bool = False) -> int:
        """Draw one engine line; return its width in pixels."""
        d = ImageDraw.Draw(canvas)
        cx = x
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == "#" and i + 1 < len(text) and text[i + 1].isdigit():
                d.rectangle([max(x, cx - 1), y + 2, max(x, cx - 1) + 1,
                             y + GLYPH_H - 2], fill=MARK)
                i += 2
                continue
            if ord(ch) < 0x80 and ch != "　":
                w = 8
                d.rectangle([cx, y, cx + w - 1, y + GLYPH_H - 1],
                            fill=BLANK, outline=GRID)
                if ch.strip():
                    d.text((cx, y), ch, fill=INK, font=font(11))
            else:
                if variable:
                    slot = self.slot(ch)
                    w = self.advance(ch)
                    if ch in "　 ":
                        d.rectangle([cx, y, cx + w - 1, y + GLYPH_H - 1],
                                    fill=BLANK, outline=GRID)
                    elif slot is None:
                        d.rectangle([cx, y, cx + w - 1, y + GLYPH_H - 1],
                                    fill=(255, 235, 235), outline=MARK)
                    else:
                        glyph = self.glyph(slot).convert("RGB")
                        canvas.paste(glyph.crop((0, 0, min(w, GLYPH_W), GLYPH_H)), (cx, y))
                else:
                    w = self.draw_cell(canvas, ch, cx, y, blank=(ch in "　 "))
            cx += w
            i += 1
        for _ in range(padded_chars):
            self.draw_cell(canvas, "　", cx, y, blank=True, padded=True)
            cx += CELL_W
        return cx - x

    def width(self, text: str) -> int:
        return sum(self.advance(c) for c in text if not CTRL.fullmatch(c))


def label(draw: ImageDraw.ImageDraw, x: int, y: int, text: str) -> None:
    draw.text((x, y), text, fill=LABEL, font=font(11))


def new_canvas(w: int, h: int) -> Image.Image:
    img = Image.new("RGB", (max(w, 200), max(h, 40)), BG)
    return img


def render_pair(cn: Bank, jp: Bank, original: str, translation: str,
                caption: str, padded_chars: int, slot_chars: int,
                out: Path) -> str:
    x0 = 30
    width = max(slot_chars, len(original) + padded_chars + 2) * CELL_W + x0 + 24
    img = new_canvas(width, 96)
    d = ImageDraw.Draw(img)
    label(d, 8, 4, caption)
    for gy in (18, 54):
        for gx in range(x0, x0 + slot_chars * CELL_W + 1, CELL_W):
            d.line([(gx, gy), (gx, gy + GLYPH_H)], fill=GRID)
    label(d, 6, 20, "JP")
    label(d, 6, 56, "CN")
    jp.draw_line(img, original, x0, 18)
    cn.draw_line(img, translation, x0, 54, padded_chars=padded_chars)
    d = ImageDraw.Draw(img)
    d.rectangle([x0, 18, x0 + slot_chars * CELL_W, 18 + GLYPH_H], outline=MARK)
    d.rectangle([x0, 54, x0 + slot_chars * CELL_W, 54 + GLYPH_H], outline=MARK)
    label(d, x0, 78, "浅灰=译文自带的空格  橙色=工具补的尾部空格  红框=原槽位宽度")
    img.save(out)
    return out.name


def render_unit(cn: Bank, jp: Bank, ids: list[str], catalog: dict,
                trans: dict, unit: str, out: Path) -> str:
    line_h = 40
    img = new_canvas(680, 30 + line_h * len(ids))
    d = ImageDraw.Draw(img)
    label(d, 8, 6, f"{unit}  |  {len(ids)} display lines  |  JP above / CN below")
    for n, key in enumerate(ids):
        y = 26 + n * line_h
        label(d, 8, y, key)
        jp.draw_line(img, catalog.get(key, {}).get("original", ""), 70, y)
        cn.draw_line(img, trans.get(key, ""), 70, y + 18)
        d = ImageDraw.Draw(img)
        d.line([(8, y + line_h - 3), (672, y + line_h - 3)], fill=GRID)
    img.save(out)
    return out.name


def split_pages(text: str, cn: Bank) -> list[str]:
    def width(value: str) -> int:
        return sum(cn.advance(c) for c in value)

    pages, current = [], ""
    for word in text.replace("　", " ").split(" "):
        candidate = word if not current else current + " " + word
        if current and width(candidate) > MAX_WIDTH:
            pages.append(current)
            current, candidate = "", word
        while candidate and width(candidate) > MAX_WIDTH:
            cut = len(candidate)
            while cut > 1 and width(candidate[:cut]) > MAX_WIDTH:
                cut -= 1
            pages.append(candidate[:cut])
            candidate = candidate[cut:]
        current = candidate
    if current:
        pages.append(current)
    return pages


def render_voice(cn: Bank, audio_id: str, voice: dict, out: Path) -> str:
    lines = []
    for cue in voice.get("cues", []):
        pages = split_pages(cue["text"], cn)
        total = max(1, sum(len(p) for p in pages))
        start = float(cue["start"])
        for page in pages:
            nxt = start + (float(cue["end"]) - float(cue["start"])) * len(page) / total
            lines.append((page, start, nxt))
            start = nxt
    height = 30 + 30 * len(lines)
    img = new_canvas(430, height)
    d = ImageDraw.Draw(img)
    label(d, 8, 6, f"{audio_id}  |  runtime 320px centred pages")
    for n, (page, a, b) in enumerate(lines):
        y = 26 + n * 30
        d.rectangle([8, y, 8 + 320, y + 20], outline=GRID)
        w = sum(cn.advance(c) for c in page)
        x = 8 + max(0, (320 - w) // 2)
        cn.draw_line(img, page, x, y + 3, variable=True)
        label(d, 332, y + 4, f"{a:.1f}-{b:.1f}s")
    img.save(out)
    return out.name


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--id", action="append", default=[], help="catalog id (repeatable)")
    ap.add_argument("--unit", action="append", default=[], help="sentence group id")
    ap.add_argument("--source", help="render the first N rows of a resource")
    ap.add_argument("--voice", action="append", default=[], help="audio id (repeatable)")
    ap.add_argument("--text", help="render an arbitrary CN string")
    ap.add_argument("--sample", type=int, default=0,
                    help="auto-render N high-severity items per scope")
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--out-dir", type=Path, default=PROOFREAD / "preview")
    args = ap.parse_args()

    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cn = Bank(CN_BANK, read_csv(PLAN), read_csv(ORIGINAL_MAP))
    jp = Bank(JP_BANK, [], read_csv(ORIGINAL_MAP))
    catalog = {r["id"]: r for r in read_csv(CATALOG)}
    trans = {r["id"]: r["translation"] for r in read_csv(TRANSLATIONS)}
    wb = {r["id"]: r for r in read_csv(WRITEBACK)}
    groups = {r["unit_id"]: r for r in read_csv(GROUPS)}
    index: list[dict] = []

    def record(scope: str, key: str, name: str, note: str) -> None:
        index.append(dict(scope=scope, key=key, png=name, note=note))

    if args.text:
        p = out / "free-text.png"
        img = new_canvas(680, 60)
        cn.draw_line(img, args.text, 12, 20)
        ImageDraw.Draw(img).text((12, 4), "--text  |  16px cells", fill=LABEL, font=font(11))
        img.save(p)
        record("free", "text", p.name, args.text)

    ids = list(args.id)
    units = list(args.unit)
    if args.source:
        ids += [r["id"] for r in catalog.values()
                if r["source"] == args.source][:args.limit]
    if args.sample:
        for scope, name in (("menu", "menu-layout.csv"),
                            ("dialogue", "dialogue-layout.csv"),
                            ("subtitle", "subtitle-layout.csv")):
            path = PROOFREAD / name
            if not path.exists():
                continue
            rows = [r for r in read_csv(path) if r["severity"] == "high"][:args.sample]
            for r in rows:
                key = r["key"]
                if scope == "menu":
                    ids.append(key)
                elif scope == "dialogue":
                    if "|" in key:
                        units.append(next((u for u, g in groups.items()
                                           if g["ids"] == key), ""))
                    else:
                        units.append(next((u for u, g in groups.items()
                                           if key in g["ids"].split("|")), ""))
                elif scope == "subtitle":
                    args.voice.append(key.split(":")[0])

    for key in dict.fromkeys(ids):
        if key not in catalog:
            continue
        row = catalog[key]
        padded = int(wb.get(key, {}).get("padded_bytes") or 0) // 2
        slot_chars = int(row["length"]) // 2
        p = out / f"menu-{key}.png"
        name = render_pair(cn, jp, row["original"], trans.get(key, ""),
                           f"{key}  {row['source']}  {row['kind']}  slot={row['length']}B  pad={padded*2}B",
                           padded, slot_chars, p)
        record("menu", key, name, f"slot {row['length']}B, tail padding {padded*2}B")

    for unit in dict.fromkeys(u for u in units if u):
        if unit not in groups:
            continue
        keys = groups[unit]["ids"].split("|")
        p = out / f"dialogue-{unit}.png"
        name = render_unit(cn, jp, keys, catalog, trans, unit, p)
        record("dialogue", unit, name, f"{len(keys)} lines: {'|'.join(keys)}")

    if args.voice:
        data = json.loads(VOICE_JSON.read_text(encoding="utf-8"))
        for audio_id in dict.fromkeys(args.voice):
            if audio_id not in data["voices"]:
                continue
            p = out / f"subtitle-{audio_id}.png"
            name = render_voice(cn, audio_id, data["voices"][audio_id], p)
            record("subtitle", audio_id, name, "runtime page split, 320px centred")

    with (out / "preview-index.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["scope", "key", "png", "note"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(index)
    print(json.dumps(dict(previews=len(index), out_dir=str(out),
                          by_scope=dict((s, sum(1 for r in index if r["scope"] == s))
                                        for s in ("menu", "dialogue", "subtitle", "free"))),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
