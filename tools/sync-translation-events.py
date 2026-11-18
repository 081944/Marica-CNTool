"""Sync apply-units.py output back into the per-file translation inputs.

External sentence-group tools can write the machine aggregate
work/build/data/translations.csv. This tool writes those
translations back into work/translation/events/*.txt, touching ONLY the
last column. Rows that a human filled directly in events are preserved
(the aggregate is allowed to be a subset).

Usage:
    python tools/sync-translation-events.py [--check]
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "work" / "text" / "catalog" / "japan"
EVENTS = ROOT / "work" / "translation" / "events"
AGGREGATE = ROOT / "work" / "build" / "data" / "translations.csv"

_spec = importlib.util.spec_from_file_location(
    "catalog_builder", Path(__file__).with_name("build-translation-catalog.py"))
cb = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(cb)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    with AGGREGATE.open(encoding="utf-8-sig", newline="") as fh:
        aggregate = {r["id"]: r["translation"] for r in csv.DictReader(fh)
                     if r.get("translation")}

    changed = kept = 0
    for meta_path in sorted(SRC_DIR.glob("*.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        recs = {r["local_id"]: r for r in meta["records"]}
        ev_path = EVENTS / (cb.flat_name(meta["source"]) + ".txt")
        if not ev_path.exists():
            raise SystemExit(f"missing {ev_path}; run build-translation-catalog.py")

        lines = ev_path.read_text(encoding="utf-8").splitlines()
        out = []
        for line in lines:
            if not line.strip() or line.startswith("#"):
                out.append(line)
                continue
            parts = line.split(" | ", 2)
            if len(parts) == 3:
                prefix, original, translation = parts
            elif len(parts) == 2 and line.endswith(" |"):
                prefix, original = parts
                translation = ""
            else:
                raise SystemExit(f"malformed line in {ev_path}: {line!r}")
            m = cb.PREFIX_RE.match(prefix)
            if not m:
                raise SystemExit(f"malformed prefix in {ev_path}: {prefix!r}")
            cid = recs[m.group("id")]["catalog_id"]
            if cid in aggregate and aggregate[cid] != translation:
                translation = aggregate[cid]
                changed += 1
            else:
                kept += 1
            out.append(f"{prefix} | {original} | {translation}")

        if not args.check:
            ev_path.write_text("\n".join(out) + "\n", encoding="utf-8")

    print(f"Translation rows refreshed : {changed}")
    print(f"Rows preserved             : {kept}")
    print(f"Human input                : {EVENTS}")
    if args.check:
        print("(--check: nothing written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
