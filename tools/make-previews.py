"""Build the contact sheets used for eyeballing exported pictures.

One sheet per page of ``COLS x ROWS`` thumbnails, per category, with the file
stem burnt under each tile so a wrong picture is obvious at a glance.

    python tools/make-previews.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

THUMB_W = 160
THUMB_H = 120
COLS, ROWS = 5, 6
PAD = 4
LABEL_H = 12
PER_SHEET = COLS * ROWS


def build(rows: list[dict], out: Path, category: str) -> None:
    for page in range((len(rows) + PER_SHEET - 1) // PER_SHEET):
        chunk = rows[page * PER_SHEET:(page + 1) * PER_SHEET]
        sheet = Image.new("RGB",
                          (PAD + COLS * (THUMB_W + PAD),
                           PAD + ROWS * (THUMB_H + LABEL_H + PAD)),
                          (24, 24, 24))
        draw = ImageDraw.Draw(sheet)
        for index, row in enumerate(chunk):
            x = PAD + (index % COLS) * (THUMB_W + PAD)
            y = PAD + (index // COLS) * (THUMB_H + LABEL_H + PAD)
            thumb = Image.open(ROOT / row["Png"]).convert("RGB")
            thumb.thumbnail((THUMB_W, THUMB_H))
            sheet.paste(thumb, (x, y))
            draw.text((x + 1, y + THUMB_H + 1), Path(row["Png"]).stem[:26], fill=(230, 230, 60))
        name = "sheet-%s.png" % category if page == 0 else "sheet-%s-%d.png" % (category, page + 1)
        sheet.save(out / name)
        print("%-28s %d pictures" % (name, len(chunk)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=ROOT / "work/imageori/manifests/image-manifest.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "work/imageori/previews")
    ap.add_argument("--clean", action="store_true",
                    help="delete existing sheets first; by default same-named sheets "
                         "are simply overwritten, which avoids bulk deletion")
    args = ap.parse_args()

    with args.manifest.open(encoding="utf-8-sig", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r.get("Png")]

    args.out.mkdir(parents=True, exist_ok=True)
    if args.clean:
        for name in args.out.glob("sheet-*.png"):
            name.unlink()
    for category in sorted({r["Category"] for r in rows}):
        build([r for r in rows if r["Category"] == category], args.out, category)
    print("previews ->", args.out)


if __name__ == "__main__":
    main()
