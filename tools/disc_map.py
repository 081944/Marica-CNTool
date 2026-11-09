"""Map Ymir CD-Block FAD reads back to ISO9660 files and byte offsets.

The custom Ymir build exposes ``data_file`` in ``cdblock.trace.read``, but that
field stays empty when a game reads by raw frame address instead of going
through the ISO filesystem API -- Marica does exactly that (measured: 0/467
mapped).  This module does the mapping offline from the disc's own directory
records, which is the DarkSavior-CNTool method (their wall-mural notes map
FAD 44657 to PROGRAM.514 and FAD 28788 to PROGRAM.507).

    LBA = FAD - 150                       (ISO9660 pregap)
    file_offset = (LBA - file_lba) * 2048

Every mapped sector is verified byte-for-byte against the extracted file using
the tracer's 16-byte ``payload_prefix``.  A mapping is only reported as
confirmed when that check succeeds, so a wrong interval assumption cannot
silently turn into a false identification.

    python tools/disc_map.py --trace temp/debug/image-location/seg-00/cdblock/cdblock-trace.json
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "analysis" / "file-manifest.csv"
UNPACKED = ROOT / "unpacked" / "japan"
HEADERS = ROOT / "analysis" / "header-signatures.csv"
BLOCKS = ROOT / "analysis" / "container-blocks.csv"
FAD_PREGAP = 150
SECTOR_SIZE = 2048


class DiscMap:
    def __init__(self, manifest: Path = MANIFEST):
        self.entries: list[dict] = []
        with manifest.open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                row["lba"] = int(row["lba"])
                row["sectors"] = int(row["sectors"])
                row["size"] = int(row["size"])
                self.entries.append(row)
        self.entries.sort(key=lambda e: e["lba"])
        self._starts = [e["lba"] for e in self.entries]
        self.classes: dict[str, str] = {}
        if HEADERS.is_file():
            with HEADERS.open(encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    self.classes[row["path"]] = row["class"]
        self.blocks: dict[str, list[dict]] = defaultdict(list)
        if BLOCKS.is_file():
            with BLOCKS.open(encoding="utf-8-sig", newline="") as fh:
                for row in csv.DictReader(fh):
                    row["offset"] = int(row["offset"], 16)
                    row["size"] = int(row["size"])
                    self.blocks[row["source"]].append(row)

    def lookup(self, fad: int) -> dict | None:
        lba = fad - FAD_PREGAP
        i = bisect.bisect_right(self._starts, lba) - 1
        if i < 0:
            return None
        e = self.entries[i]
        if lba >= e["lba"] + e["sectors"]:
            return None
        off = (lba - e["lba"]) * SECTOR_SIZE
        if off >= e["size"]:
            return None
        return {"file": e["output"], "iso_path": e["path"], "lba": lba,
                "file_lba": e["lba"], "file_sectors": e["sectors"],
                "file_size": e["size"], "file_offset": off,
                "class": self.classes.get(e["output"], "")}

    def verify(self, entry: dict, payload_prefix: str) -> str:
        """Compare the tracer's 16-byte sector prefix with the extracted file."""
        if not payload_prefix:
            return "no-prefix"
        path = UNPACKED / entry["file"]
        if not path.is_file():
            return "no-file"
        expected = bytes.fromhex(payload_prefix)
        with path.open("rb") as fh:
            fh.seek(entry["file_offset"])
            actual = fh.read(len(expected))
        return "yes" if actual == expected else "no"

    def blocks_in_range(self, entry: dict, lo: int, hi: int) -> list[dict]:
        return [b for b in self.blocks.get(entry["output"], [])
                if b["offset"] < hi and b["offset"] + b["size"] > lo]


def analyse(trace_files: list[Path], out_csv: Path, out_json: Path) -> dict:
    dm = DiscMap()
    reads: dict[int, dict] = {}
    for p in trace_files:
        data = json.loads(p.read_text(encoding="utf-8"))
        for r in data.get("reads", []):
            reads[r["index"]] = r
    rows = []
    for r in sorted(reads.values(), key=lambda x: x["index"]):
        e = dm.lookup(r["fad"])
        row = {"index": r["index"], "fad": r["fad"], "lba": r["fad"] - FAD_PREGAP,
               "is_data": r.get("is_data"), "file": "", "file_offset": "",
               "file_size": "", "class": "", "prefix_match": "",
               "payload_prefix": r.get("payload_prefix", "")}
        if e:
            row.update({"file": e["file"], "file_offset": e["file_offset"],
                        "file_size": e["file_size"], "class": e["class"],
                        "prefix_match": dm.verify(e, r.get("payload_prefix", ""))})
        rows.append(row)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else
                           ["index", "fad", "lba", "file", "file_offset"])
        w.writeheader()
        w.writerows(rows)

    by_file: dict[str, dict] = {}
    for r in rows:
        key = r["file"] or "(unmapped)"
        b = by_file.setdefault(key, {"file": key, "class": r["class"],
                                     "sectors": 0, "fad_min": r["fad"],
                                     "fad_max": r["fad"], "offset_min": None,
                                     "offset_max": None, "verified": 0,
                                     "mismatch": 0})
        b["sectors"] += 1
        b["fad_min"] = min(b["fad_min"], r["fad"])
        b["fad_max"] = max(b["fad_max"], r["fad"])
        if r["file"]:
            off = int(r["file_offset"])
            b["offset_min"] = off if b["offset_min"] is None else min(b["offset_min"], off)
            b["offset_max"] = off if b["offset_max"] is None else max(b["offset_max"], off)
        if r["prefix_match"] == "yes":
            b["verified"] += 1
        elif r["prefix_match"] == "no":
            b["mismatch"] += 1
    for b in by_file.values():
        if b["offset_min"] is not None:
            e = next((x for x in dm.entries if x["output"] == b["file"]), None)
            if e:
                b["file_size"] = e["size"]
                b["byte_range"] = [b["offset_min"],
                                   min(e["size"], b["offset_max"] + SECTOR_SIZE)]
                b["blocks"] = [{"index": x["index"], "offset": x["offset"],
                                "size": x["size"]}
                               for x in dm.blocks_in_range(e, b["byte_range"][0],
                                                           b["byte_range"][1])]
    summary = {"trace_files": [str(p) for p in trace_files],
               "reads": len(rows),
               "mapped": sum(1 for r in rows if r["file"]),
               "verified": sum(1 for r in rows if r["prefix_match"] == "yes"),
               "mismatch": sum(1 for r in rows if r["prefix_match"] == "no"),
               "files": sorted(by_file.values(), key=lambda b: b["fad_min"])}
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trace", nargs="+", type=Path, required=True)
    ap.add_argument("--out-csv", type=Path,
                    default=ROOT / "analysis" / "cd-read-map.csv")
    ap.add_argument("--out-json", type=Path,
                    default=ROOT / "work" / "extracted" / "cd-read-summary.json")
    a = ap.parse_args()
    s = analyse(a.trace, a.out_csv, a.out_json)
    print(f"reads={s['reads']} mapped={s['mapped']} "
          f"prefix_verified={s['verified']} mismatch={s['mismatch']}")
    for b in s["files"]:
        print(f"  {b['file']:<28} sectors={b['sectors']:5d} "
              f"fad={b['fad_min']}..{b['fad_max']} "
              f"off={b['offset_min']}..{b['offset_max']} "
              f"verified={b['verified']} class={b['class']}")
    print(f"wrote {a.out_csv} and {a.out_json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
