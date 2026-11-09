"""Step 1c - extract every Shift-JIS text record from the unpacked disc.

Four confirmed text containers (see docs/rom-structure.md):

  dialogue  00 01 00 LL + LL bytes of Shift-JIS, in FLD/Mxx/MACxxx.DAT.
            `00 01` is the display-text command, LL is a big-endian byte count.
  choice    00 02 00 LL + LL bytes, multiple-choice labels in the same MAC
            files.  Same layout as dialogue; groups end with 00 03 00 06.
            Found by cross-checking the English fan translation's scope.
  ui_label  00 1b LL + (LL-2) bytes, the menu labels in SEN/SEN_DATA.DAT.
            Have an explicit length field, so they are the safest to reinsert.
  literal   Plain Shift-JIS runs elsewhere in SEN_DATA.DAT (mission hints,
            item/character names), delimited by control bytes like 00 1a 00 1b.
            No length field: reinsertion must keep the exact byte length.
            Graphics bytes can look like SJIS here; `text_quality` marks the
            ambiguous ones instead of filtering them out.

`offset` is the command/record start; `data_offset` is where the text bytes
actually begin. A reinsertion tool should write at `data_offset` and, for
dialogue / ui_label, also update the length field in `command`.

Outputs:
    work/text/japan/**/*.txt      per-source script dumps
    work/text/catalog/text-catalog.csv        translation-ready rows
    work/text/catalog/raw-sjis-strings.csv    clean SJIS runs for auditing
    work/text/japan/SEN/SEN_DATA.ui-index.csv UI pointer + 16-bit word table
    work/extracted/text-report.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

RESEARCH_OUTPUT = False

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from text_codec import (SEN_GRAPHIC_ISLAND_HI, SEN_GRAPHIC_ISLAND_LO,  # noqa: E402
                        SEN_LITERAL_HI, SEN_LITERAL_SCAN_HI,
                        clean_sjis_strings, parse_choices, parse_literal_runs,
                        parse_records, parse_ui_index, parse_ui_labels,
                        text_quality)

CATALOG_FIELDS = ["id", "source", "kind", "offset", "data_offset", "length",
                  "command", "original", "translation", "status",
                  "text_quality"]
DATA_SKIP = {"dialogue": 4, "choice": 4, "ui_label": 3, "literal": 0, "fixed_text": 0}


def add(catalog: list[dict], source: str, kind: str, rec: dict) -> dict:
    off = rec["offset"]
    row = {
        "id": f"{len(catalog) + 1:06d}",
        "source": source,
        "kind": kind,
        "offset": f"0x{off:06x}",
        "data_offset": f"0x{off + DATA_SKIP[kind]:06x}",
        "length": rec["length"],
        "command": rec.get("command", ""),
        "original": rec["original"],
        "translation": "",
        "status": "untranslated",
        "text_quality": (text_quality(rec["original"]) if kind == "literal"
                         else "structured"),
    }
    catalog.append(row)
    return row


def stabilize_ids(fresh: list[dict], old: list[dict]) -> tuple[list[dict], int]:
    """Rebuild without renumbering: keep every legacy row, append only new ones.

    Catalog ids are the primary key for translations.txt, translation-units.txt,
    the lexicon and context-exceptions.txt. A full regeneration would shift
    thousands of them. Legacy rows are emitted verbatim (including the four
    archived graphics-island rows, which stay untranslated), and genuinely new
    records are appended with fresh ids.
    """
    def key(r: dict) -> tuple[str, str, str]:
        return (r["source"], r["offset"], r["original"])

    old_keys = {key(r) for r in old}
    out = [dict(r) for r in old]
    max_id = max((int(r["id"]) for r in old), default=0)
    added = 0
    for r in fresh:
        if key(r) in old_keys:
            continue
        max_id += 1
        row = dict(r)
        row["id"] = f"{max_id:06d}"
        out.append(row)
        old_keys.add(key(row))
        added += 1
    return out, added


def write_dump(path: Path, source: str, rows: list[dict], header: list[str]) -> None:
    if not RESEARCH_OUTPUT:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# source   : /{source}", *header,
             "# rule     : keep ids, offsets and control tags; only edit translations",
             f"# records  : {len(rows)}", ""]
    for n, r in enumerate(rows, 1):
        lines.append(f"[{n:04d}] off={r['offset']} data={r['data_offset']} "
                     f"len={r['length']:3d} kind={r['kind']:8s} | {r['original']}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    global RESEARCH_OUTPUT
    ap = argparse.ArgumentParser(description="Extract Marica Shift-JIS text")
    ap.add_argument("--source-root", type=Path, default=ROOT / "unpacked" / "japan")
    ap.add_argument("--output", type=Path, default=ROOT / "work" / "text")
    ap.add_argument("--report", type=Path,
                    default=ROOT / "work" / "extracted" / "text-report.json")
    ap.add_argument("--preserve-ids", action="store_true",
                    help="keep legacy catalog ids stable; append only new rows "
                         "(required once translations exist)")
    ap.add_argument("--research-output", action="store_true",
                    help="also write duplicate source dumps and the raw SJIS audit")
    args = ap.parse_args()
    RESEARCH_OUTPUT = args.research_output

    root = args.source_root
    if not root.exists():
        raise SystemExit(f"missing {root} - run analysis/extract-iso.py first")
    dat_files = sorted(root.rglob("*.DAT"))
    print(f"Scanning {len(dat_files)} .DAT files under {root}")

    catalog: list[dict] = []
    raw_rows: list[dict] = []
    excluded_rows: list[dict] = []
    per_file: list[dict] = []

    for path in dat_files:
        data = path.read_bytes()
        rel = path.relative_to(root).as_posix()
        recs = parse_records(data)
        choices = parse_choices(data)
        intervals = [(r["offset"], r["offset"] + 4 + r["length"])
                     for r in recs + choices]
        local: list[dict] = []
        for r in recs:
            local.append(add(catalog, rel, "dialogue", r))
        for r in choices:
            local.append(add(catalog, rel, "choice", r))
        local.sort(key=lambda r: int(r["offset"], 16))
        for r in clean_sjis_strings(data, intervals):
            r["source"] = rel
            raw_rows.append(r)

        if recs or choices:
            out = args.output / "japan" / path.with_suffix(".txt").relative_to(root)
            write_dump(out, rel, local, [
                "# encoding : Shift-JIS (dumped as UTF-8)",
                "# format   : 00 01 / 00 02 00 LL + LL bytes; <XX> = control byte",
                "# choice   : 00 02 records are multiple-choice options",
            ])
            per_file.append({"source": rel, "kind": "dialogue+choice",
                             "records": len(recs) + len(choices),
                             "dump": out.relative_to(ROOT).as_posix() if args.research_output else ""})

        if path.name.upper() == "SEN_DATA.DAT":
            ui_dir = args.output / "japan" / "SEN"
            if args.research_output:
                ui_dir.mkdir(parents=True, exist_ok=True)
                with (ui_dir / "SEN_DATA.ui-index.csv").open("w", newline="",
                                                         encoding="utf-8-sig") as fh:
                    w = csv.DictWriter(fh, fieldnames=["ptr", "target", "indices", "note"])
                    w.writeheader()
                    w.writerows(parse_ui_index(data))

            ui_labels = parse_ui_labels(data)
            label_spans = [(r["offset"], r["offset"] + 3 + r["length"])
                           for r in ui_labels]
            # Two/three-character records are real text; the graphics island
            # inside the text region is not (see catalog/export-audit.txt).
            literals = parse_literal_runs(data, exclude=label_spans,
                                          include_short=True)
            # Everything past the measured text-region end is packed graphics,
            # not text. Keep it in a separate audit file instead of dropping it
            # silently, so the exclusion stays reproducible and reviewable.
            outside = parse_literal_runs(data, lo=SEN_LITERAL_HI,
                                         hi=SEN_LITERAL_SCAN_HI,
                                         exclude=label_spans)
            for r in outside:
                excluded_rows.append({
                    "source": rel,
                    "offset": f"0x{r['offset']:06x}",
                    "length": r["length"],
                    "original": r["original"],
                    "text_quality": text_quality(r["original"]),
                    "reason": (f"outside plain-text region "
                               f"(>= 0x{SEN_LITERAL_HI:06X}); packed graphics "
                               f"bytes that happen to decode as CP932"),
                })
            # The four in-region false positives, reproduced for the archive.
            island = parse_literal_runs(data, lo=SEN_GRAPHIC_ISLAND_LO,
                                        hi=SEN_GRAPHIC_ISLAND_HI,
                                        exclude=label_spans,
                                        skip_island=False)
            for r in island:
                excluded_rows.append({
                    "source": rel,
                    "offset": f"0x{r['offset']:06x}",
                    "length": r["length"],
                    "original": r["original"],
                    "text_quality": text_quality(r["original"]),
                    "reason": (f"inside plain-text region but in graphics "
                               f"island 0x{SEN_GRAPHIC_ISLAND_LO:04X}-"
                               f"0x{SEN_GRAPHIC_ISLAND_HI:04X}; tile/index "
                               f"bytes mispaired as CP932 kanji"),
                })
            for r in ui_labels:
                local.append(add(catalog, rel, "ui_label", r))
            for r in literals:
                local.append(add(catalog, rel, "literal", r))
            local.sort(key=lambda r: int(r["offset"], 16))
            out = ui_dir / "SEN_DATA.txt"
            write_dump(out, rel, local, [
                "# encoding : Shift-JIS (dumped as UTF-8)",
                "# ui_label : 00 1b LL + (LL-2) bytes, length field present",
                "# literal  : plain runs, delimited by control bytes; keep byte length",
                f"# region   : 0x4000-0x{SEN_LITERAL_HI:06X}; beyond that is "
                f"packed graphics, archived in catalog/excluded-noise.csv",
                f"# island   : 0x{SEN_GRAPHIC_ISLAND_LO:04X}-"
                f"0x{SEN_GRAPHIC_ISLAND_HI:04X} is graphics, not text; "
                f"short (2-3 char) records are included",
            ])
            per_file.append({"source": rel, "kind": "ui_label+literal",
                             "records": len(ui_labels) + len(literals),
                             "dump": out.relative_to(ROOT).as_posix() if args.research_output else ""})
            print(f"  SEN_DATA.DAT: {len(ui_labels)} UI labels + "
                  f"{len(literals)} literal runs")

    from supplemental_text import records as supplemental_records
    for rec in supplemental_records(root):
        row = add(catalog, rec['source'], 'fixed_text', rec)
        row['text_quality'] = 'source_verified'

    cat_dir = args.output / "catalog"
    cat_dir.mkdir(parents=True, exist_ok=True)
    added = 0
    if args.preserve_ids:
        old_path = cat_dir / "text-catalog.csv"
        if old_path.exists():
            with old_path.open(encoding="utf-8-sig", newline="") as fh:
                old_rows = list(csv.DictReader(fh))
            catalog, added = stabilize_ids(catalog, old_rows)
            print(f"Preserved {len(old_rows)} legacy catalog ids; "
                  f"appended {added} new rows")
    with (cat_dir / "text-catalog.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=CATALOG_FIELDS)
        w.writeheader()
        w.writerows(catalog)
    if args.research_output:
        with (cat_dir / "raw-sjis-strings.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=["source", "offset", "length", "text",
                                           "jp_score", "in_record"])
            w.writeheader()
            for r in raw_rows:
                w.writerow({
                "source": r["source"], "offset": f"0x{r['offset']:06x}",
                "length": r["length"], "text": r["text"],
                "jp_score": r["jp_score"], "in_record": r["in_record"],
                })

    with (cat_dir / "excluded-noise.csv").open("w", newline="",
                                               encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["source", "offset", "length",
                                           "original", "text_quality", "reason"])
        w.writeheader()
        w.writerows(excluded_rows)

    by_kind: dict[str, int] = {}
    by_group: dict[str, int] = {}
    by_quality: dict[str, int] = {}
    for row in catalog:
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
        g = row["source"].split("/")[0]
        by_group[g] = by_group.get(g, 0) + 1
        q = row["text_quality"]
        by_quality[q] = by_quality.get(q, 0) + 1
    report = {
        "dat_files": len(dat_files),
        "files_with_records": len(per_file),
        "structured_records": len(catalog),
        "by_kind": by_kind,
        "by_group": by_group,
        "by_text_quality": by_quality,
        "raw_sjis_strings": len(raw_rows),
        "raw_marked_in_record": sum(1 for r in raw_rows if r["in_record"] == "yes"),
        "excluded_noise_records": len(excluded_rows),
        "literal_region": {"lo": "0x4000", "hi": f"0x{SEN_LITERAL_HI:06X}",
                           "archive": "work/text/catalog/excluded-noise.csv"},
        "per_file": per_file,
        "notes": [
            "raw-sjis-strings.csv is an audit list; graphics bytes can still look "
            "like SJIS. Trust text-catalog.csv for translation.",
            "dialogue and choice records live only in 24 FLD/Mxx/MACxxx.DAT "
            "files; SEN/Bxx/*.DAT and FACE/MAP .DAT are graphics/audio data.",
            "00 02 choice records were added after cross-checking the English "
            "fan translation's stated scope; the first pass missed all of them.",
            "dialogue, choice and ui_label have an explicit length field in "
            "`command`; literal does not and must be reinserted at the exact "
            "same byte length.",
            "text_quality=structured marks length-delimited records; literal "
            "rows are graded readable/review/suspect because graphics bytes "
            "can look like SJIS. Nothing inside the text region is filtered out.",
            "literal scanning stops at 0x9947, the end of SEN_DATA.DAT's "
            "plain-text region (00 1b 01 delimiter + 1,728-byte zero pad + "
            "offset table). The old 0xC000 bound produced 74 fake rows from "
            "packed graphics; those are archived in excluded-noise.csv.",
            "the in-region graphics island 0x45DD-0x4B00 is excluded and its "
            "4 false positives are archived too (see catalog/export-audit.txt); "
            "the LITERAL_RUN token floor was lowered from 4 to 2 for the "
            "in-region scan, recovering 34 real short records.",
            "--preserve-ids keeps legacy catalog ids stable and appends only "
            "genuinely new records, so translations.txt / translation-units.txt "
            "/ the lexicon never need renumbering.",
            "SEN_DATA.DAT's 0x400 pointer table holds 16-bit display-list words, "
            "not glyph indices (values exceed the 1377-glyph font bank): "
            "see SEN_DATA.ui-index.csv.",
        ],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                           encoding="utf-8")

    print(f"\nStructured text records : {len(catalog)}  {by_kind}")
    print(f"By group                 : {by_group}")
    print(f"Files with records       : {len(per_file)}")
    print(f"Raw SJIS runs (audit)    : {len(raw_rows)}")
    print(f"Excluded noise (archive) : {len(excluded_rows)}")
    print(f"Catalog                  : {cat_dir / 'text-catalog.csv'}")
    print(f"Research dumps           : {args.output / 'japan' if args.research_output else 'disabled (use --research-output)'}")
    print(f"Report                   : {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
