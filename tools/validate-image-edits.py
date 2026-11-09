"""Pre-flight check for edited pictures, before anything is written back.

Run this after editing PNGs under ``work/imageedit/`` and before
``tools/import-images.py``.  It answers one question per file: can this PNG be
turned into exactly one picture slot without guessing?

Checks, in order:

* ``mapping``  the edited PNG mirrors a ``work/imageori`` path that exists
* ``manifest`` that path is listed in ``image-manifest.csv``
* ``size``     width/height match the manifest entry
* ``palette``  every pixel colour exists in the palette, or is close enough to
               one (a large snap distance means the artwork will shift colour)

Exit code is 1 when any issue is found, so it can gate a build.

Usage::

    python tools/validate-image-edits.py
    python tools/validate-image-edits.py --json analysis/image-edit-validation.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image

# A snapped colour above this Manhattan distance (max 765) is visible.
SNAP_TOLERANCE = 45


def load_manifest(path: Path) -> dict[Path, dict]:
    out: dict[Path, dict] = {}
    if not path.is_file():
        return out
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("Png"):
                out[Path(row["Png"])] = row
            if row.get("IndexedPng"):
                out[Path(row["IndexedPng"])] = dict(row, IndexedInput=True)
    return out


def palette_from_csv(path: Path) -> list[tuple[int, int, int]]:
    palette: list[tuple[int, int, int]] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            palette.append((int(row["r"]), int(row["g"]), int(row["b"])))
    return palette


def main() -> int:
    ap = argparse.ArgumentParser(description="Check edited PNGs against the export spec.")
    ap.add_argument("--imageori", type=Path, default=Path("work/imageori"))
    ap.add_argument("--imageedit", type=Path, default=Path("work/imageedit"))
    ap.add_argument("--manifest", type=Path,
                    default=Path("work/imageori/manifests/image-manifest.csv"))
    ap.add_argument("--json", type=Path)
    ap.add_argument("--tolerance", type=int, default=SNAP_TOLERANCE)
    args = ap.parse_args()

    manifest = load_manifest(args.manifest)
    supplemental = args.manifest.with_name('supplemental-image-manifest.csv')
    if supplemental.exists():
        with supplemental.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                relative = Path(row['indexed']).relative_to(Path('work/imageori'))
                manifest[args.imageori / relative] = dict(Width=row['width'], Height=row['height'],
                                                          BitsPerPixel=row['bpp'], Supplemental=True)
    issues: list[dict] = []
    checked = 0
    edited_root = args.imageedit
    edited_files = sorted(edited_root.rglob("*.png")) if edited_root.is_dir() else []

    for edited in edited_files:
        checked += 1
        relative = edited.relative_to(edited_root)
        original = args.imageori / relative
        if not original.is_file():
            issues.append({"phase": "mapping", "path": str(edited),
                           "reason": "no imageori counterpart at %s" % original})
            continue
        row = manifest.get(original)
        if row is None:
            issues.append({"phase": "manifest", "path": str(edited),
                           "reason": "imageori file is not listed in the manifest"})
            continue
        width, height = int(row["Width"]), int(row["Height"])
        image = Image.open(edited)
        if image.size != (width, height):
            issues.append({"phase": "size", "path": str(edited),
                           "reason": "edited %dx%d, manifest %dx%d"
                                     % (image.size[0], image.size[1], width, height)})
            continue
        if row.get('Supplemental') or row.get('IndexedInput'):
            with Image.open(original) as source_image:
                if image.mode != 'P' or image.getpalette() != source_image.getpalette():
                    issues.append(dict(phase='palette',path=str(edited),reason='indexed image must retain P mode and its original palette'))
                elif int(row['BitsPerPixel']) == 4 and max(image.tobytes(),default=0) > 15:
                    issues.append(dict(phase='palette',path=str(edited),reason='4bpp index exceeds 15'))
            continue
        if image.mode not in ("P", "L", "RGB", "RGBA"):
            issues.append({"phase": "mode", "path": str(edited),
                           "reason": "unsupported mode %s (use P, L, RGB or RGBA)" % image.mode})
            continue

        palette_path = Path(row.get("PaletteCsv") or "")
        if not palette_path.is_file():
            issues.append({"phase": "palette", "path": str(edited),
                           "reason": "palette csv missing: %s" % palette_path})
            continue
        palette = palette_from_csv(palette_path)
        known = set(palette)
        data = image.convert("RGBA").tobytes()
        worst = 0
        snapped = 0
        for offset in range(0, len(data), 4):
            r, g, b, a = data[offset], data[offset + 1], data[offset + 2], data[offset + 3]
            colour = (0, 0, 0) if a == 0 else (r, g, b)
            if colour in known:
                continue
            snapped += 1
            distance = min(sum(abs(x - y) for x, y in zip(colour, entry)) for entry in palette)
            worst = max(worst, distance)
        if snapped and worst > args.tolerance:
            issues.append({"phase": "palette", "path": str(edited),
                           "reason": "%d pixels snap to palette with max distance %d (> %d)"
                                     % (snapped, worst, args.tolerance)})
        elif snapped:
            issues.append({"phase": "palette-note", "path": str(edited),
                           "reason": "%d pixels use off-palette colours, max distance %d"
                                     % (snapped, worst)})

    blocking = [i for i in issues if i["phase"] != "palette-note"]
    report = {
        "checked": checked,
        "issues": len(blocking),
        "notes": len(issues) - len(blocking),
        "mapped": sum(1 for p in edited_files
                      if (args.imageori / p.relative_to(edited_root)) in manifest)
        if edited_files else 0,
        "details": issues,
    }
    print("checked %d edited PNGs; blocking issues %d; notes %d"
          % (checked, len(blocking), report["notes"]))
    for issue in issues:
        print("%-12s %s\n  %s" % ("INVALID" if issue["phase"] != "palette-note" else "NOTE",
                                  issue["path"], issue["reason"]))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                             encoding="utf-8")
        print("report ->", args.json)
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
