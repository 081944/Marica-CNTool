"""Cut the title-wordmark plate out of the exported logo layer.

The logo layer is exported like any other picture (manifest row
``TITLE.BIN:TITL_WK.DT @0x37000``).  For redrawing the game name you want two
derived files instead of the full 320x256 plate:

* ``-alpha.png``  the whole layer, key colour and black plate transparent;
* ``-title.png``  just the wordmark block, transparent, ready to draw Chinese on.

The row bands were measured from the disc payload, not eyedropped:

===========  ===========  ==================================================
rows         columns      content
===========  ===========  ==================================================
1-64         37-283       マリカ (metallic katakana) + ``marica`` wordmark
66-89        66-262       ～真実の世界～
203-247      26-295       Victor logo + "HIS MASTER'S VOICE"
===========  ===========  ==================================================

    python tools/crop-title-logo.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

KEY_INDEX = 0
BLACK_PLATE = 255
TITLE_BOX = (37, 0, 284, 91)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=ROOT / "work/imageori/manifests/image-manifest.csv")
    ap.add_argument("--file", default="TITLE.BIN")
    ap.add_argument("--pixel-offset", default="0x37000")
    args = ap.parse_args()

    with args.manifest.open(encoding="utf-8-sig", newline="") as handle:
        rows = [r for r in csv.DictReader(handle)
                if r["File"] == args.file and r["PixelOffset"].upper() == args.pixel_offset.upper()]
    if not rows:
        raise SystemExit("no manifest row for %s %s" % (args.file, args.pixel_offset))
    row = rows[0]

    indexed = Image.open(ROOT / row["IndexedPng"])
    indexed.load()
    width, height = indexed.size
    indices = indexed.tobytes()

    rgba = indexed.convert("RGBA")
    pixels = rgba.load()
    for y in range(height):
        base = y * width
        for x in range(width):
            if indices[base + x] in (KEY_INDEX, BLACK_PLATE):
                pixels[x, y] = (0, 0, 0, 0)

    out = (ROOT / row["IndexedPng"]).parent
    stem = Path(row["IndexedPng"]).name.replace("-indexed.png", "")
    rgba.save(out / (stem + "-alpha.png"))
    rgba.crop(TITLE_BOX).save(out / (stem + "-title.png"))

    print("layer      : %s %dx%d @%s" % (row["File"], width, height, row["PixelOffset"]))
    print("palette    : %s @%s" % (row["PaletteFile"], row["PaletteOffset"]))
    print("indices    : key=%d  plate=%d  both made transparent" % (KEY_INDEX, BLACK_PLATE))
    print("title crop : %s -> %dx%d" % (TITLE_BOX, TITLE_BOX[2] - TITLE_BOX[0],
                                        TITLE_BOX[3] - TITLE_BOX[1]))
    print("   ", out / (stem + "-alpha.png"))
    print("   ", out / (stem + "-title.png"))


if __name__ == "__main__":
    main()
