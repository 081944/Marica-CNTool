"""Assemble the per-resource translation inputs into build artifacts.

Wachenroeder-style workflow: work/translation/events/*.txt is the only
hand-edited input. This tool validates every line against the per-file JSON
catalog and emits the machine-facing aggregates under work/build/, which the
validator and the ROM writer consume. Re-extraction never touches events/.

Usage:
    python tools/assemble-translations.py
    python tools/assemble-translations.py --check
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from translation_workspace import excluded_record, sentence_groups

SRC_DIR = ROOT / "work" / "text" / "catalog" / "japan"
EVENTS = ROOT / "work" / "translation" / "events"
UNPACKED = ROOT / "unpacked" / "japan"
BUILD = ROOT / "work" / "build"
BUILD_DATA = BUILD / "data"
OUT_TRANSLATIONS = BUILD_DATA / "translations.csv"
OUT_UNITS = BUILD_DATA / "translation-units.txt"

_spec = importlib.util.spec_from_file_location(
    "catalog_builder", Path(__file__).with_name("build-translation-catalog.py"))
cb = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(cb)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--require-complete", action="store_true")
    args = ap.parse_args()

    metas = sorted(SRC_DIR.glob("*.json"))
    if not metas:
        raise SystemExit("no per-file catalog; run build-translation-catalog.py")

    errors: list[str] = []
    collected: list[dict] = []
    total_records = translated = empty = 0
    excluded = 0
    by_catalog_id = {}

    for meta_path in metas:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        source = meta["source"]
        disc = UNPACKED / source
        if not disc.exists():
            errors.append(f"{source}: original module missing")
            continue
        if hashlib.sha256(disc.read_bytes()).hexdigest().upper() != meta["source_sha256"]:
            errors.append(f"{source}: disc module changed since catalog build; "
                          "re-run extract-text.py --preserve-ids")

        ev_path = EVENTS / (cb.flat_name(source) + ".txt")
        if not ev_path.exists():
            errors.append(f"{source}: missing {ev_path}")
            continue
        parsed = cb.parse_events(ev_path)
        recs = {r["local_id"]: r for r in meta["records"] if not excluded_record(source, r)}
        excluded += len(meta["records"]) - len(recs)
        extra = sorted(set(parsed) - set(recs))
        absent = sorted(set(recs) - set(parsed))
        if extra:
            errors.append(f"{source}: {len(extra)} unknown local ids {extra[:5]}")
        if absent:
            errors.append(f"{source}: {len(absent)} missing local ids {absent[:5]}")
        total_records += len(recs)

        for lid, (off, ln, kind, original, translation) in parsed.items():
            if lid not in recs:
                continue
            rec = recs[lid]
            by_catalog_id[rec['catalog_id']] = (rec, translation)
            if (off != rec["offset"] or original != rec["original"]
                    or int(ln) != rec["length"] or kind != rec["kind"]):
                errors.append(f"{source} [{lid}]: offset/length/kind/original "
                              "mismatch with catalog - manual merge required")
            if translation:
                translated += 1
                collected.append({"id": rec["catalog_id"],
                                  "original": rec["original"],
                                  "translation": translation})
            else:
                empty += 1

    # Compatibility aggregate: derive Chinese from events, never keep a second
    # hand-edited copy. Only the grouping metadata is retained separately.
    unit_rows: list[dict] = []
    for group in sentence_groups():
        ids = group['ids'].split('|')
        if any(cid not in by_catalog_id for cid in ids):
            errors.append(f"{group['unit_id']}: unknown or excluded sentence-group record")
            continue
        records = [by_catalog_id[cid] for cid in ids]
        unit_rows.append(dict(group,
            original='\\n'.join(r['original'] for r, tr in records),
            translation='\\n'.join(tr for r, tr in records),
            status='done' if all(tr for r, tr in records) else 'todo'))
    unit_rows.sort(key=lambda u: int(u["unit_id"][1:]))
    unit_fields = list(unit_rows[0].keys()) if unit_rows else []

    if args.require_complete and empty:
        errors.append(f"{empty} untranslated rows remain")
    if errors:
        for e in errors[:25]:
            print("ERROR:", e)
        raise SystemExit(f"{len(errors)} catalog/translation mismatches; "
                         "nothing assembled")

    if not args.check:
        BUILD_DATA.mkdir(parents=True, exist_ok=True)
        collected.sort(key=lambda r: int(r["id"]))
        with OUT_TRANSLATIONS.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["id", "original", "translation"],
                               lineterminator="\n")
            w.writeheader()
            w.writerows(collected)
        with OUT_UNITS.open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=unit_fields, lineterminator="\n")
            w.writeheader()
            w.writerows(unit_rows)

    print(f"Resources           : {len(metas)}")
    print(f"Catalog records     : {total_records}")
    print(f"Excluded noise      : {excluded} (metadata only)")
    print(f"Translated rows     : {translated}")
    print(f"Empty rows          : {empty}  (untranslated)")
    print(f"Derived sentence groups: {len(unit_rows)}")
    print(f"Translations        : {OUT_TRANSLATIONS}")
    print(f"Units aggregate     : {OUT_UNITS}")
    if args.check:
        print("(--check: nothing written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
