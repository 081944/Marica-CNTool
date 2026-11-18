"""Write translated text back into disc modules without moving any offset.

    python tools/import-text.py --translations work/build/data/translations.csv

Input   ``work/text/catalog/text-catalog.csv`` supplies the record layout
        (source, offset, data_offset, length, original).  A row is written only
        when its ``translation`` is non-empty, either in the catalog itself or
        in the optional ``--translations`` CSV (columns ``id, translation``).
Output  ``work/build/japan/<same relative path>`` - the source tree under
        ``unpacked/japan`` is never touched.  If a module already exists in the
        output tree (e.g. after ``import-images.py``), it is used as the base so
        image and text patches stack instead of overwriting each other.

Why ``--mode slot`` (default, zero risk):

* MAC script streams are compact - only 0-12 command bytes between records -
  so changing a length field shifts every downstream offset.
* Several MAC files contain absolute BE32 pointers into the text area
  (MAC004.DAT 0x74-0x88 -> 0x10838..0x1200C) which cannot be enumerated
  reliably (13k+ BE32 words look like pointers, most are graphics noise).
* The ISO directory records expect a fixed file size.

In slot mode a length field is NEVER modified.  Each translation is encoded and
then padded to exactly its original byte slot with the game's own blank glyph.
That handles shorter translations and any longer one that still fits the slot;
a translation longer than the slot is reported as ``overflow`` and skipped.

``--mode reflow`` (supports genuinely longer lines):

Since Chinese is normally shorter, the whole script region usually has spare
bytes.  Reflow rebuilds the region with per-record lengths, redistributes the
spare as padding so the region's TOTAL length - and every offset after it -
stays identical, and relocates the contiguous BE32 segment table at 0x40 with
a byte-exact old->new map.  It refuses a region whose translations grow on
balance.  Record starts inside the region do move, so this mode needs an
emulator check; see docs/text-writeback.md.  SEN_DATA.DAT always uses slot mode.

Simplified Chinese needs ``--code-map``: char -> reused Japanese character
whose SJIS code is written in its place (the glyph is later redrawn as Chinese).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from text_codec import (  # noqa: E402
    control_tags, encode_translation, fit_to_slot, parse_choices,
    parse_literal_runs, parse_records, parse_ui_labels,
)

REPORT_FIELDS = ["id", "source", "kind", "offset", "data_offset",
                 "slot_bytes", "new_bytes", "delta_bytes", "padded_bytes",
                 "status", "note"]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_translations(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    out = {}
    for row in read_csv(path):
        text = row.get("translation", "")
        if text:
            out[row["id"]] = text
    return out


def load_code_map(path: Path | None) -> dict[str, str]:
    """CSV columns ``char,reuse``: write `reuse`'s SJIS code for `char`."""
    if path is None:
        return {}
    out = {}
    for row in read_csv(path):
        char, reuse = row.get("char", ""), row.get("reuse", "")
        if len(char) != 1 or len(reuse) != 1:
            raise SystemExit(f"bad code-map row: {row} (need single char + reuse char)")
        out[char] = reuse
    return out


def record_index(rel: str, data: bytes) -> dict[int, int]:
    """Re-derive offset -> text byte count from the module itself."""
    idx: dict[int, int] = {}
    if rel.upper().startswith("FLD/"):
        for rec in parse_records(data) + parse_choices(data):
            idx[rec["offset"]] = rec["length"]
    elif rel.upper() == "SEN/SEN_DATA.DAT":
        for rec in parse_ui_labels(data):
            idx[rec["offset"]] = rec["length"]
        spans = [(r["offset"], r["offset"] + 3 + r["length"])
                 for r in parse_ui_labels(data)]
        # Short (2-3 char) literals are real text too; the catalog includes
        # them, so the slot index must as well or every one is reported as a
        # "catalog/disc mismatch".
        for rec in parse_literal_runs(data, exclude=spans,
                                      include_short=True):
            idx[rec["offset"]] = rec["length"]
    return idx


def verify_reparse(rel: str, before: bytes, after: bytes) -> str | None:
    """Record count / offsets / lengths must be identical after patching."""
    a, b = record_index(rel, before), record_index(rel, after)
    if a == b:
        return None
    lost = sorted(set(a) - set(b))
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
    return (f"re-parse changed: {len(lost)} records lost, "
            f"{len(changed)} lengths changed (first {lost[:3] + changed[:3]})")


def process_reflow(rel: str, base: bytes, out_path: Path,
                   all_rows: list[dict], trans: dict[str, str],
                   code_map: dict[str, str], report: list[dict],
                   statuses: Counter) -> tuple[int, list[str]]:
    """Reallocate byte budgets inside one MAC script region so long lines fit.

    Every record keeps its own translated bytes (shorter *or* longer).  Bytes
    saved by shorter translations are redistributed as blank padding, keeping
    the region's total length - and therefore every offset after it - exactly
    the same.  Record starts inside the region do move, so the contiguous BE32
    segment table at 0x40 is relocated with a byte-exact old->new map.
    """
    recs = sorted(parse_records(base) + parse_choices(base),
                  key=lambda r: r["offset"])
    if not recs:
        return 0, ["no script records found"]
    lo = recs[0]["offset"]
    hi = recs[-1]["offset"] + 4 + recs[-1]["length"]
    cat = {int(r["offset"], 16): r for r in all_rows}
    trans_rows = {r["id"]: r for r in all_rows if trans.get(r["id"])}

    bodies: list[bytes] = []
    try:
        for r in recs:
            crow = cat.get(r["offset"])
            if crow and trans.get(crow["id"]):
                bodies.append(encode_translation(trans[crow["id"]], code_map))
            else:
                bodies.append(base[r["offset"] + 4:r["offset"] + 4 + r["length"]])
    except ValueError as exc:
        return 0, [str(exc)]

    total = sum(r["length"] for r in recs)
    need = sum(len(b) for b in bodies)
    if need > total:
        return 0, [f"net growth: translations need {need} B, region only has "
                   f"{total} B (-{need - total} B); shorten some translations "
                   f"or use --mode slot"]

    lens = [len(b) for b in bodies]
    spare = total - need
    i = guard = 0
    while spare >= 2 and guard < 200000:
        if lens[i] + 2 <= 240:
            lens[i] += 2
            spare -= 2
        i = (i + 1) % len(lens)
        guard += 1
    if spare == 1:
        for j, n in enumerate(lens):
            if n + 1 <= 240:
                lens[j] += 1
                spare = 0
                break
    if spare:
        return 0, ["cannot redistribute spare bytes within the 240 B record cap"]

    padded = [fit_to_slot(bodies[k], lens[k]) for k in range(len(bodies))]
    if any(p is None or len(p) != lens[k] for k, p in enumerate(padded)):
        return 0, ["padding mismatch"]

    parts: list[bytes] = []
    mapping: dict[int, int] = {}
    newpos = pos = lo
    for k, r in enumerate(recs):
        s = r["offset"]
        gap = base[pos:s]
        for j in range(len(gap)):
            mapping[pos + j] = newpos + j
        parts.append(gap)
        newpos += len(gap)
        hdr = bytearray(base[s:s + 4])
        hdr[2:4] = struct.pack(">H", lens[k])
        for j in range(4):
            mapping[s + j] = newpos + j
        parts.append(bytes(hdr))
        newpos += 4
        for j in range(len(padded[k])):
            mapping[s + 4 + j] = newpos + j
        parts.append(padded[k])
        newpos += len(padded[k])
        pos = s + 4 + r["length"]
    if newpos != hi or pos != hi:
        return 0, [f"region rebuild length mismatch: 0x{newpos:X} vs 0x{hi:X}"]
    region = b"".join(parts)
    if len(region) != hi - lo:
        return 0, ["rebuilt region size mismatch"]

    out = bytearray(base)
    out[lo:hi] = region

    # Head segment table: strictly ascending BE32 from 0x40, ends 0xFFFFFFFF.
    relocated: list[tuple[int, int, int]] = []
    q = 0x40
    while q + 4 <= min(len(out), 0x400):
        v = struct.unpack_from(">I", out, q)[0]
        if v == 0xFFFFFFFF:
            break
        if lo <= v < hi:
            if v in mapping:
                nv = mapping[v]
                struct.pack_into(">I", out, q, nv)
                relocated.append((q, v, nv))
        q += 4

    problems = []
    if len(out) != len(base):
        problems.append("file size changed")
    if bytes(out[hi:]) != base[hi:]:
        problems.append("bytes after the script region changed")
    head_written = {x for a, _, _ in relocated for x in range(a, a + 4)}
    if any(out[a] != base[a] for a in range(lo) if a not in head_written):
        problems.append("unexpected change outside the relocated head pointers")
    new_recs = parse_records(bytes(out)) + parse_choices(bytes(out))
    if len(new_recs) != len(recs):
        problems.append(f"re-parse found {len(new_recs)} records, expected {len(recs)}")
    vals, vals_old = [], []
    q = 0x40
    while q + 4 <= min(len(out), 0x400):
        v = struct.unpack_from(">I", out, q)[0]
        if v == 0xFFFFFFFF:
            break
        vals.append(v)
        vals_old.append(struct.unpack_from(">I", base, q)[0])
        q += 4
    # The table has zero separators, so only pairs that ascended on the disc
    # are required to stay ascending.
    bad = [k for k in range(len(vals) - 1)
           if vals_old[k] < vals_old[k + 1] and vals[k] >= vals[k + 1]]
    if bad:
        k = bad[0]
        problems.append(f"head segment table order broken at "
                        f"0x{0x40 + 4 * k:X}: 0x{vals[k]:X} >= 0x{vals[k + 1]:X}; "
                        f"relocated={[(hex(a), hex(x), hex(y)) for a, x, y in relocated]}")
    if problems:
        return 0, problems

    by_off = {r["offset"]: k for k, r in enumerate(recs)}
    for rid, crow in trans_rows.items():
        off = int(crow["offset"], 16)
        k = by_off.get(off)
        if k is None:
            report.append({**blank(crow), "status": "error",
                           "note": "record not found in rebuilt region"})
            statuses["error"] += 1
            continue
        missing = control_tags(crow["original"]) - control_tags(trans[rid])
        report.append({
            **blank(crow), "status": "written",
            "new_bytes": len(bodies[k]),
            "delta_bytes": len(bodies[k]) - int(crow["length"]),
            "padded_bytes": lens[k] - len(bodies[k]),
            "note": "reflow; " + (("lost control tags " + ", ".join(sorted(missing)))
                                  if missing else "ok"),
        })
        statuses["written"] += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(out))
    return 1, [f"{len(relocated)} head pointers relocated, region "
               f"0x{lo:X}-0x{hi:X} kept at {hi - lo} B"]


def main() -> int:
    ap = argparse.ArgumentParser(description="Marica text writeback")
    ap.add_argument("--mode", choices=("slot", "reflow"), default="slot",
                    help="slot = fixed slots (zero offset drift); "
                         "reflow = reallocate byte budgets inside each MAC "
                         "script region so longer lines fit (relocates the "
                         "head segment table)")
    ap.add_argument("--catalog", type=Path,
                    default=ROOT / "work/text/catalog/text-catalog.csv")
    ap.add_argument("--translations", type=Path,
                    default=ROOT / "work" / "build" / "data" / "translations.csv",
                    help="CSV with id,original,translation assembled from "
                         "work/translation/events by assemble-translations.py")
    ap.add_argument("--code-map", type=Path,
                    help="optional CSV with char,reuse for simplified Chinese")
    ap.add_argument("--source-root", type=Path, default=ROOT / "unpacked/japan")
    ap.add_argument("--out", type=Path, default=ROOT / "work/build/japan",
                    help="patched modules; an existing module is used as the base")
    ap.add_argument("--report", type=Path,
                    default=ROOT / "work/build/data/text-writeback.csv")
    ap.add_argument("--summary", type=Path,
                    default=ROOT / "work/extracted/text-writeback-report.json")
    args = ap.parse_args()

    if not args.catalog.exists():
        raise SystemExit(f"missing {args.catalog} - run tools/extract-text.py first")
    catalog = read_csv(args.catalog)
    overrides = load_translations(args.translations)
    code_map = load_code_map(args.code_map)

    todo: dict[str, list[dict]] = defaultdict(list)
    for row in catalog:
        text = overrides.get(row["id"], "") or row.get("translation", "")
        if not text:
            continue
        todo[row["source"]].append({**row, "_translation": text})

    all_rows: dict[str, list[dict]] = defaultdict(list)
    for row in catalog:
        all_rows[row["source"]].append(row)
    trans_by_id = {r["id"]: t for r in catalog
                   for t in [overrides.get(r["id"], "") or r.get("translation", "")]
                   if t}

    print(f"Catalog rows          : {len(catalog)}")
    print(f"Rows with translation : {sum(len(v) for v in todo.values())}")
    print(f"Mode                  : {args.mode}")
    print(f"Code map entries      : {len(code_map)}")
    if not todo:
        print("Nothing to write. Fill the `translation` column or pass --translations.")

    report: list[dict] = []
    statuses: Counter = Counter()
    files_written = 0

    for rel in sorted(todo):
        start = len(report)
        pristine_path = args.source_root / rel
        if not pristine_path.exists():
            for row in todo[rel]:
                report.append({**blank(row), "status": "error",
                               "note": f"missing source {rel}"})
                statuses["error"] += 1
            continue
        pristine = pristine_path.read_bytes()
        out_path = args.out / rel
        base = out_path.read_bytes() if out_path.exists() else pristine
        if len(base) != len(pristine):
            for row in todo[rel]:
                report.append({**blank(row), "status": "error",
                               "note": "existing patched module has a different size"})
                statuses["error"] += 1
            continue

        if args.mode == "reflow" and rel.upper().startswith("FLD/"):
            # Rebuild from the pristine module every time: reflow moves record
            # starts, so catalog offsets no longer match a previously patched
            # module.  This keeps repeated runs byte-identical.
            ok, notes = process_reflow(rel, pristine, out_path, all_rows[rel],
                                       trans_by_id, code_map, report, statuses)
            if ok:
                files_written += 1
                print(f"  {rel}: reflow OK - {'; '.join(notes)}")
            else:
                for row in todo[rel]:
                    report.append({**blank(row), "status": "error",
                                   "note": "; ".join(notes)})
                    statuses["error"] += 1
                print(f"  {rel}: reflow FAILED - {'; '.join(notes)}")
            continue

        patched = bytearray(base)
        written = bytearray(len(base))
        idx = record_index(rel, pristine)

        for row in todo[rel]:
            rec = blank(row)
            off = int(row["offset"], 16)
            data_off = int(row["data_offset"], 16)
            slot = int(row["length"])
            try:
                fixed_verified = (row['kind'] == 'fixed_text' and off == data_off
                                  and pristine[data_off:data_off+slot] == row['original'].encode('cp932'))
                if not fixed_verified and idx.get(off) != slot:
                    raise ValueError(f"catalog/disc mismatch at 0x{off:X} "
                                     f"(catalog {slot}, disc {idx.get(off)})")
                if data_off + slot > len(pristine):
                    raise ValueError("slot runs past end of file")
                # Fixed-slot writes are idempotent: never reject a slot just
                # because a previous run already put a translation there.
                try:
                    base[data_off:data_off + slot].decode("cp932")
                except UnicodeDecodeError as exc:
                    raise ValueError("slot is not Shift-JIS text - "
                                     "catalog/disc layout drifted?") from exc
                payload = encode_translation(row["_translation"], code_map)
                fitted = fit_to_slot(payload, slot)
                if fitted is None:
                    rec.update(status="overflow", new_bytes=len(payload),
                               delta_bytes=len(payload) - slot,
                               note=f"translation needs {len(payload)} B, slot is "
                                    f"{slot} B; shorten it or leave untranslated")
                    statuses["overflow"] += 1
                    report.append(rec)
                    continue
                missing = control_tags(row["original"]) - control_tags(row["_translation"])
                patched[data_off:data_off + slot] = fitted
                written[data_off:data_off + slot] = b"\x01" * slot
                rec.update(status="written", new_bytes=len(payload),
                           delta_bytes=len(payload) - slot,
                           padded_bytes=slot - len(payload),
                           note=("warning: lost control tags " + ", ".join(sorted(missing)))
                                if missing else "")
                statuses["written"] += 1
            except (ValueError, UnicodeDecodeError) as exc:
                rec.update(status="error", note=str(exc))
                statuses["error"] += 1
            report.append(rec)

        out = bytes(patched)
        problems = []
        if len(out) != len(base):
            problems.append("file size changed")
        drift = [i for i in range(len(base))
                 if not written[i] and out[i] != base[i]]
        if drift:
            problems.append(f"{len(drift)} bytes outside text slots changed")
        reparse = verify_reparse(rel, base, out)
        if reparse:
            problems.append(reparse)
        n_written = sum(1 for r in report[start:] if r["status"] == "written")
        if problems:
            for rec in report[start:]:
                if rec["status"] == "written":
                    rec["status"] = "error"
                    rec["note"] = "; ".join(problems)
            statuses["error"] += n_written
            statuses["written"] -= n_written
            print(f"  {rel}: FAILED - {'; '.join(problems)}")
            continue
        if not n_written:
            print(f"  {rel}: nothing written (all rows skipped)")
            continue

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(out)
        files_written += 1
        print(f"  {rel}: {n_written} records written, {len(out):,} B, "
              f"sha256 {hashlib.sha256(out).hexdigest()[:12]}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=REPORT_FIELDS)
        w.writeheader()
        w.writerows(report)

    deltas = Counter("shorter" if int(r["delta_bytes"] or 0) < 0
                     else "longer" if int(r["delta_bytes"] or 0) > 0
                     else "same"
                     for r in report if r["status"] == "written")
    summary = {
        "catalog_rows": len(catalog),
        "translations_supplied": sum(len(v) for v in todo.values()),
        "status": dict(statuses),
        "length_change": dict(deltas),
        "files_written": files_written,
        "mode": args.mode,
        "code_map_entries": len(code_map),
        "strategy": ("reflow: per-record lengths reallocated within each MAC "
                     "script region; region size and all downstream offsets "
                     "unchanged; head BE32 segment table relocated"
                     if args.mode == "reflow" else
                     "fixed-slot: length fields and all offsets unchanged; "
                     "shorter translations padded with U+3000, longer ones "
                     "accepted up to the original slot"),
        "output_root": str(args.out),
    }
    args.summary.parent.mkdir(parents=True, exist_ok=True)
    args.summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    print(f"\nStatus                : {dict(statuses)}")
    print(f"Length change         : {dict(deltas)}")
    print(f"Patched modules       : {files_written}")
    print(f"Report                : {args.report}")
    return 1 if statuses.get("error") else 0


def blank(row: dict) -> dict:
    return {"id": row["id"], "source": row["source"], "kind": row["kind"],
            "offset": row["offset"], "data_offset": row["data_offset"],
            "slot_bytes": row["length"], "new_bytes": "", "delta_bytes": "",
            "padded_bytes": "", "status": "", "note": ""}


if __name__ == "__main__":
    raise SystemExit(main())
