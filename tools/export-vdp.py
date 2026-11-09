#!/usr/bin/env python3
"""Export PNGs from an emulator VDP1/VDP2 memory dump.

The ISO files are custom-compressed (see analysis/image-probe.json), so the
only currently reliable way to get real game images is to capture the
*decompressed* pixels at runtime:

  1. Ymir  -> Debug -> Dump all memory  =>  dumps/vdp1-vram.bin,
             vdp2-cram.bin, vdp2-vram.bin
  2. Ymir  -> Debug -> Open memory viewer -> VDP2 registers -> Dump
  3. Yabause -> View -> Layer / Debug -> VDP1  =>  note each Scaled Sprite's
             Texture address, width, height, Color mode and Color bank
  4. Put those numbers in work/imageori/sprites.csv, then run this tool.

Typical usage:

    python tools/export-vdp.py --vram dumps/vdp1-vram.bin \
        --cram dumps/vdp2-cram.bin --overview --palette-preview
    python tools/export-vdp.py --vram dumps/vdp1-vram.bin \
        --cram dumps/vdp2-cram.bin --sprites work/imageori/sprites.csv

Outputs land in work/imageori/vdp1/ (editable PNG), work/extracted/japan/vdp1/
(raw byte slices, kept for writeback) and a manifest CSV with source offsets.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from image_codec import (  # noqa: E402
    bgr555_palette, encode_indexed, grayscale_palette, render_16bpp,
    render_indexed, self_test as codec_self_test,
)

IMAGE_ROOT = ROOT / "work" / "imageori" / "vdp1"
RAW_ROOT = ROOT / "work" / "extracted" / "japan" / "vdp1"
MANIFEST = ROOT / "work" / "imageori" / "manifests" / "vdp1-image-manifest.csv"
TEMPLATE = ROOT / "work" / "imageori" / "sprites-template.csv"

SPRITE_FIELDS = ["name", "offset", "width", "height", "bpp", "color_bank",
                 "palette_offset", "transparent_index"]
TEMPLATE_ROW = {
    "name": "dialog_bg_left",
    "offset": "0x10B40",
    "width": "320",
    "height": "64",
    "bpp": "8",
    "color_bank": "0",
    "palette_offset": "0",
    "transparent_index": "0",
}


def parse_int(value: str) -> int:
    return int(str(value).strip(), 0) if str(value).strip().lower().startswith("0x") else int(value)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def write_template() -> Path:
    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    if not TEMPLATE.exists():
        with TEMPLATE.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=SPRITE_FIELDS)
            writer.writeheader()
            writer.writerow(TEMPLATE_ROW)
    return TEMPLATE


def load_palette(cram: bytes | None, offset: int, word_order: str,
                 channel_order: str, force_gray: bool) -> tuple[list[tuple[int, int, int]], str]:
    if cram is None or force_gray:
        return grayscale_palette(256), "grayscale (no CRAM supplied)"
    if offset + 512 > len(cram):
        raise ValueError(f"palette offset 0x{offset:x} + 512 exceeds CRAM size {len(cram)}")
    return bgr555_palette(cram, offset=offset, count=256,
                          word_order=word_order, channel_order=channel_order), f"CRAM+0x{offset:x}"


def palette_preview(palette: list[tuple[int, int, int]], path: Path) -> None:
    """A colour chip sheet so the user can verify byte/channel order visually."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (16 * 24, 16 * 24))
    px = im.load()
    for i, rgb in enumerate(palette[:256]):
        x, y = (i % 16) * 24, (i // 16) * 24
        for yy in range(24):
            for xx in range(24):
                px[x + xx, y + yy] = rgb
    im.save(path)


def export_overview(vram: bytes, palette: list[tuple[int, int, int]],
                    image_root: Path = IMAGE_ROOT) -> dict:
    """Render the whole VDP1 VRAM as one 512-pixel-wide 8bpp sheet."""
    width = 512
    height = max(1, len(vram) // width)
    padded = vram.ljust(width * height, b"\0")
    image_root.mkdir(parents=True, exist_ok=True)
    path = image_root / "vram-overview-8bpp-512w.png"
    render_indexed(padded, width, height, 8, palette,
                   transparent_index=None).save(path)
    return {"png": path.relative_to(ROOT).as_posix(),
            "width": width, "height": height, "source_bytes": len(vram)}


def export_sprites(vram: bytes, cram: bytes | None, sprite_csv: Path, *,
                   word_order: str, channel_order: str,
                   image_root: Path = IMAGE_ROOT,
                   raw_root: Path = RAW_ROOT) -> list[dict]:
    with sprite_csv.open(encoding="utf-8-sig", newline="") as fh:
        sprites = list(csv.DictReader(fh))
    records = []
    for row in sprites:
        name = row["name"].strip()
        off = parse_int(row["offset"])
        w, h, bpp = parse_int(row["width"]), parse_int(row["height"]), parse_int(row["bpp"])
        bank = parse_int(row.get("color_bank") or "0")
        pal_off = parse_int(row.get("palette_offset") or "0")
        transparent = row.get("transparent_index", "").strip()
        tindex = None if transparent == "" else int(transparent)
        palette, pal_desc = load_palette(cram, pal_off, word_order, channel_order,
                                         force_gray=(cram is None))

        if bpp == 16:
            size = w * h * 2
            raw = vram[off:off + size]
            if len(raw) != size:
                raise ValueError(f"{name}: 16bpp slice short by {size - len(raw)} bytes")
            im = render_16bpp(raw, w, h, word_order=word_order,
                              channel_order=channel_order)
            index_mask = index_or = 0
        elif bpp == 8:
            # VDP1 "8 BPP (128 color bank)" uses the low 7 bits plus a bank bit.
            index_mask, index_or = (0x7F, bank * 0x80) if bank else (0xFF, 0)
            size = w * h
            raw = vram[off:off + size]
            if len(raw) != size:
                raise ValueError(f"{name}: 8bpp slice short by {size - len(raw)} bytes")
            im = render_indexed(raw, w, h, 8, palette, index_mask=index_mask,
                                index_or=index_or, transparent_index=tindex)
        elif bpp == 4:
            index_mask, index_or = 0x0F, bank
            size = (w * h + 1) // 2
            raw = vram[off:off + size]
            if len(raw) != size:
                raise ValueError(f"{name}: 4bpp slice short by {size - len(raw)} bytes")
            im = render_indexed(raw, w, h, 4, palette, index_mask=index_mask,
                                index_or=index_or, transparent_index=tindex)
        else:
            raise ValueError(f"{name}: unsupported bpp {bpp}")

        png = image_root / f"{name}.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        im.save(png)
        raw_path = raw_root / f"{name}.bin"
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_bytes(raw)

        # Byte-exact writeback check: re-encoding the freshly written PNG must
        # reproduce the exact slice.  This catches palette/bpp/bank mistakes.
        roundtrip = True
        if bpp in (4, 8):
            try:
                rebuilt = encode_indexed(png, w, h, bpp, palette,
                                         index_mask=index_mask, index_or=index_or,
                                         base_raw=raw)
                roundtrip = rebuilt == raw
            except ValueError:
                roundtrip = False
        if not roundtrip:
            raise ValueError(f"{name}: PNG -> raw round-trip failed; check bpp, "
                             "color bank and CRAM byte order")

        records.append({
            "name": name,
            "source": "vdp1-vram.bin",
            "offset": f"0x{off:X}",
            "width": w, "height": h, "bits_per_pixel": bpp,
            "color_bank": f"0x{bank:X}",
            "palette": pal_desc,
            "byte_count": len(raw),
            "png": png.relative_to(ROOT).as_posix(),
            "raw": raw_path.relative_to(ROOT).as_posix(),
            "sha256": sha256(raw),
            "roundtrip_ok": "yes",
        })
    return records


def write_manifest(records: list[dict]) -> Path:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    return MANIFEST


def synthetic_self_test() -> dict:
    """Run the whole pipeline on known bytes and verify a byte-exact result.

    Self-test outputs stay under temp/ so they cannot be mistaken for (or
    overwrite) real exported assets under work/.
    """
    codec = codec_self_test(ROOT / "temp" / "image-codec")
    vram = bytearray(b"\0" * 0x20000)
    raw = bytes((i * 37 + 11) & 0xFF for i in range(320 * 64))
    vram[0x10B40:0x10B40 + len(raw)] = raw
    cram = b"".join(int.to_bytes((i * 257) & 0x7FFF, 2, "big") for i in range(1024))
    tmp = ROOT / "temp" / "vdp-selftest"
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "vram.bin").write_bytes(vram)
    (tmp / "cram.bin").write_bytes(cram)
    spec = tmp / "sprites.csv"
    with spec.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SPRITE_FIELDS)
        writer.writeheader()
        writer.writerow({**TEMPLATE_ROW, "name": "selftest-sprite",
                         "transparent_index": ""})
    image_root, raw_root = tmp / "png", tmp / "raw"
    records = export_sprites(bytes(vram), cram, spec, word_order="big",
                             channel_order="bgr",
                             image_root=image_root, raw_root=raw_root)
    assert len(records) == 1 and records[0]["roundtrip_ok"] == "yes"
    assert (raw_root / "selftest-sprite.bin").read_bytes() == raw
    return {"codec": codec, "pipeline": records[0]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vram", type=Path, help="Ymir dumps/vdp1-vram.bin")
    ap.add_argument("--cram", type=Path, help="Ymir dumps/vdp2-cram.bin (palette)")
    ap.add_argument("--sprites", type=Path, help="CSV of Yabause sprite parameters")
    ap.add_argument("--overview", action="store_true", help="render whole VRAM as one 8bpp sheet")
    ap.add_argument("--palette-preview", action="store_true")
    ap.add_argument("--palette-offset", default="0", help="CRAM byte offset (0x... allowed)")
    ap.add_argument("--word-order", choices=("big", "little"), default="big")
    ap.add_argument("--channel-order", choices=("bgr", "rgb"), default="bgr")
    ap.add_argument("--self-test", action="store_true", help="verify codec + pipeline on synthetic data")
    args = ap.parse_args()

    if args.self_test:
        print(json.dumps(synthetic_self_test(), ensure_ascii=False, indent=2))
        return 0

    template = write_template()
    cram = args.cram.read_bytes() if args.cram else None
    palette, pal_desc = load_palette(
        cram, parse_int(args.palette_offset), args.word_order,
        args.channel_order, force_gray=(cram is None))
    print(f"Palette: {pal_desc}, word_order={args.word_order}, channel_order={args.channel_order}")
    print(f"Sprite template: {template.relative_to(ROOT)}")

    if args.palette_preview:
        out = IMAGE_ROOT / "palette-preview.png"
        palette_preview(palette, out)
        print(f"Palette sheet: {out.relative_to(ROOT)}")

    if args.overview:
        if not args.vram:
            raise SystemExit("--overview requires --vram")
        info = export_overview(args.vram.read_bytes(), palette)
        print(f"VRAM overview: {info}")

    if args.sprites:
        if not args.vram:
            raise SystemExit("--sprites requires --vram")
        records = export_sprites(args.vram.read_bytes(), cram, args.sprites,
                                 word_order=args.word_order,
                                 channel_order=args.channel_order)
        manifest = write_manifest(records)
        print(f"Exported {len(records)} sprites, all PNG->raw round-trips OK")
        print(f"Manifest: {manifest.relative_to(ROOT)}")

    if not (args.overview or args.palette_preview or args.sprites):
        print("\nNothing exported. Fill in sprites.csv (see template) and pass --sprites.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
