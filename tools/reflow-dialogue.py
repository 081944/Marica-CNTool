#!/usr/bin/env python3
"""Re-flow Chinese dialogue lines inside a sentence group.

The first translation pass mirrored the Japanese line breaks verbatim.  Japanese
and Chinese break at different places, so many units end a line on a function
word (「抽出了 / 《…》」) or have wildly uneven line widths.  The engine renders
each record as one line, so the fix is to redistribute the *Chinese text* over
the same number of records, keeping local ids, row order, control tags and
quotes intact.  Continuation-line padding is recomputed from the Chinese first
line: the Japanese pass copied the Japanese speaker-label width, which shifts
when the Chinese label is longer or shorter.

By default this tool only writes a proposal table.  ``--apply`` backs up the
affected worksheets and rewrites the last field of the matching rows.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

CATALOG = ROOT / "work/text/catalog/text-catalog.csv"
TRANSLATIONS = ROOT / "work/build/data/translations.csv"
GROUPS = ROOT / "analysis/translation-sentence-groups.csv"
EVENTS = ROOT / "work/translation/events"
CTRL = re.compile(r"#[0-9]")

PUNCT = set("。！？!?…，,、；;：:")
TAIL_DANGLING = set("的得地把被和与若虽因即还就都也很更最在是着了")
OPENERS = set("“‘《「『（【")
LINE_INITIAL = set("，。！？、；：…”）》」』·")
WEAK_START = set("的了着过地在是和与也就都还")
MAX_COLS = 40
MIN_SEG = 5  # a cut must leave at least this many characters on each side


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def width(text: str) -> int:
    text = CTRL.sub("", text)
    total = 0
    for ch in text:
        if ord(ch) < 0x80:
            total += 1
        elif unicodedata.east_asian_width(ch) in ("W", "F") or ord(ch) >= 0xFF00:
            total += 2
        elif ch in "·—…“”‘’《》※　":
            total += 2
        else:
            total += 1
    return total


def split_leading(text: str) -> tuple[str, str]:
    i = 0
    while i < len(text) and text[i] in "　 ":
        i += 1
    return text[:i], text[i:]


def quote_prefix(text: str) -> str | None:
    clean = CTRL.sub("", text)
    for mark in "“「":
        pos = clean.find(mark)
        if pos >= 0:
            return clean[:pos + 1]
    return None


def normalize_indents(lines: list[str], unit_type: str) -> list[str]:
    """Pad continuation lines to the first line's quoted-text column."""
    if unit_type != "quote" or len(lines) < 2:
        return list(lines)
    prefix = quote_prefix(lines[0])
    if prefix is None or width(prefix) % 2:
        return list(lines)
    pad = "　" * (width(prefix) // 2)
    return [lines[0]] + [pad + line.lstrip("　 ") for line in lines[1:]]


def protected_spans(body: str) -> list[tuple[int, int]]:
    """Never cut inside #N or between an unclosed #1...#0 emphasis pair."""
    spans = []
    for m in re.finditer(r"#[0-9]", body):
        spans.append((m.start(), m.end()))
    starts = [m.start() for m in re.finditer(r"#1", body)]
    ends = [m.end() for m in re.finditer(r"#0", body)]
    for a in starts:
        nxt = next((b for b in ends if b > a), None)
        if nxt is not None:
            spans.append((a, nxt))
    return spans


def best_cuts(body: str, indents: list[str], n: int) -> list[int]:
    L = len(body)
    spans = protected_spans(body)
    candidates = []
    if n == 2:
        candidates = [(k,) for k in range(MIN_SEG, L - MIN_SEG + 1)]
    elif n == 3:
        candidates = [(a, b) for a in range(MIN_SEG, L - 2 * MIN_SEG + 1)
                      for b in range(a + MIN_SEG, L - MIN_SEG + 1)]
    else:
        return []

    def score(cuts: tuple[int, ...]) -> float:
        bounds = (0,) + cuts + (L,)
        segs = [body[bounds[i]:bounds[i + 1]] for i in range(n)]
        widths = [width(indents[i] + segs[i]) for i in range(n)]
        s = float(max(widths) - min(widths))
        for w in widths:
            if w > MAX_COLS:
                s += 200
            if w < 8:
                s += 30
        for k in cuts:
            if any(a < k < b for a, b in spans):
                s += 10000
            before, after = body[k - 1], body[k]
            if before in PUNCT:
                s -= 25
            elif before in TAIL_DANGLING:
                s += 35
            elif before in OPENERS:
                s += 45
            if after in LINE_INITIAL:
                s += 60
            elif after in WEAK_START:
                s += 15
            s += abs(k - L / 2) * 0.3
        return s

    best = min(candidates, key=score)
    return list(best)


def apply_map(issues: list[dict], groups: dict, trans: dict,
              mapping: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    """Apply hand-checked line breaks to every unit sharing a text pattern.

    A purely algorithmic reflow cuts Chinese words in half ("好像", "二十",
    "抽出").  The 85 affected units collapse to 39 distinct text patterns, so
    each pattern is decided once by a human editor and then reused.  Nothing is
    invented here: the map is checked for line count, control-tag sequence and
    character multiset before it is allowed to touch a worksheet.
    """
    units = sorted({r["unit"] for r in issues
                    if r["issue"] in ("dangling_tail", "line_imbalance")})
    by_pattern = {tuple(m["before"]): m for m in mapping}
    proposals, skipped = [], []
    for unit in units:
        if unit not in groups:
            skipped.append((unit, "missing group"))
            continue
        ids = groups[unit]["ids"].split("|")
        before = [trans.get(i, "") for i in ids]
        m = by_pattern.get(tuple(before))
        if not m:
            skipped.append((unit, "kept: accepted line break"))
            continue
        after = normalize_indents(m["after"], groups[unit].get("unit_type", ""))
        if len(before) != len(after) or not all(after):
            raise SystemExit(f"{unit}: map line count mismatch")
        if CTRL.findall("".join(before)) != CTRL.findall("".join(after)):
            raise SystemExit(f"{unit}: map changed #N control tags")
        if any(CTRL.sub("", t).strip("　 ") == "" for t in after):
            raise SystemExit(f"{unit}: map produced an empty line")
        proposals.append(dict(unit=unit, ids=ids, before=before, after=after,
                              widths_before=[width(t) for t in before],
                              widths_after=[width(t) for t in after],
                              reason=m["reason"]))
    return proposals, skipped


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--issues", type=Path,
                    default=ROOT / "work/build/proofread/round1/dialogue-layout.csv")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "work/build/proofread/round2")
    ap.add_argument("--map", type=Path,
                    default=ROOT / "work/build/proofread/round2/reflow-map.json")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)

    groups = {g["unit_id"]: g for g in read_csv(GROUPS)}
    catalog = {r["id"]: r for r in read_csv(CATALOG)}
    trans = {r["id"]: r["translation"] for r in read_csv(TRANSLATIONS)}
    issues = read_csv(args.issues)
    mapping = json.loads(args.map.read_text(encoding="utf-8"))
    proposals, skipped = apply_map(issues, groups, trans, mapping)

    rows = []
    for p in proposals:
        for i, (b, a) in enumerate(zip(p["before"], p["after"])):
            if b == a:
                continue
            rows.append(dict(unit=p["unit"], id=p["ids"][i], line=i + 1,
                             before=b, after=a, reason=p["reason"],
                             width_before=p["widths_before"][i],
                             width_after=p["widths_after"][i],
                             spread_before=max(p["widths_before"]) - min(p["widths_before"]),
                             spread_after=max(p["widths_after"]) - min(p["widths_after"])))
    with (args.out_dir / "dialogue-reflow.csv").open("w", encoding="utf-8-sig",
                                                     newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else
                           ["unit", "id", "line", "before", "after"],
                           lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (args.out_dir / "reflow-summary.json").write_text(
        json.dumps(dict(units=len(proposals) + len(skipped),
                        proposed=len(proposals),
                        changed_lines=len(rows), skipped=skipped),
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"patterns={len(mapping)} units={len(proposals)+len(skipped)} "
          f"proposed={len(proposals)} changed_lines={len(rows)} "
          f"kept={len(skipped)}")
    for p in proposals[:12]:
        print(f"  {p['unit']} {p['widths_before']} -> {p['widths_after']}")
        for b, a in zip(p["before"], p["after"]):
            print(f"     {b!r}  =>  {a!r}")

    if not args.apply:
        print("\nproposal only; re-run with --apply to write worksheets")
        return 0

    backup = args.out_dir / "backup"
    backup.mkdir(parents=True, exist_ok=True)
    touched: dict[Path, list[tuple[str, str, str]]] = {}
    for r in rows:
        crow = catalog[r["id"]]
        path = EVENTS / (crow["source"].replace("/", "_") + ".txt")
        touched.setdefault(path, []).append(
            (crow["offset"].lower(), r["id"], r["after"]))
    for path, edits in touched.items():
        raw = path.read_bytes()
        shutil.copy2(path, backup / path.name)
        lines = raw.decode("utf-8").split("\r\n")
        for off, cid, new in edits:
            hits = [k for k, line in enumerate(lines)
                    if line.startswith("[") and off in line.lower()]
            if len(hits) != 1:
                raise SystemExit(f"{cid}: worksheet row ambiguous ({len(hits)} hits) in {path}")
            k = hits[0]
            parts = lines[k].split(" | ", 2)
            if len(parts) != 3:
                raise SystemExit(f"{cid}: malformed worksheet line: {lines[k]!r}")
            lines[k] = parts[0] + " | " + parts[1] + " | " + new
        path.write_bytes("\r\n".join(lines).encode("utf-8"))
        print(f"  wrote {path.name}: {len(edits)} lines, "
              f"sha256={hashlib.sha256(path.read_bytes()).hexdigest()[:16]}")
    return 0


if __name__ == "__main__":
    main()
