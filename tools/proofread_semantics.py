#!/usr/bin/env python3
"""Semantic proofreading workbench for the Marica Chinese translation.

Read-only by default.  It scans the two manual translation surfaces
(``work/translation/events/*.txt`` and ``work/translation/voice/*.txt``),
builds a SHA-256 baseline, a scene map, context packs and candidate lists
for terminology, duplicated resources and ASR corrections.

``apply`` is the only mutating command: it consumes explicit decision CSVs,
backups the affected worksheets, rewrites the last field (events) or the
``chinese`` column (voice) and writes a changelog.  Nothing is inferred.

All output goes to ``work/build/proofread-semantics/``; build products and
the ROM image are never touched.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVENTS = ROOT / "work/translation/events"
VOICE = ROOT / "work/translation/voice"
GROUPS = ROOT / "analysis/translation-sentence-groups.csv"
GLOSSARY = ROOT / "work/translation/专用名词表.txt"
WAV = ROOT / "work/audio/wav"
OUT = ROOT / "work/build/proofread-semantics"

EVENT_RE = re.compile(
    r"^(\[\d{4}\] @0x[0-9a-f]+ len=\d+ kind=\S+ \| )(.*?)( \| )(.*)$"
)
CTRL_RE = re.compile(r"#[0-9]")
SEP = " | "


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_lines(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", newline="") as fh:
        return fh.read().splitlines(keepends=True)


def write_lines(path: Path, lines: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("".join(lines))


def eol(line: str) -> str:
    return "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")


def parse_event_line(line: str):
    body = line.rstrip("\r\n")
    m = EVENT_RE.match(body)
    if not m:
        return None
    return {"prefix": m.group(1), "original": m.group(2),
            "sep": m.group(3), "chinese": m.group(4), "eol": eol(line)}


def load_events() -> list[dict]:
    rows = []
    for path in sorted(EVENTS.glob("*.txt")):
        for idx, line in enumerate(read_lines(path)):
            parsed = parse_event_line(line)
            if parsed:
                local_id = line[1:5]
                slot = int(re.search(r"len=(\d+)", line).group(1))
                kind = re.search(r"kind=(\S+)", line).group(1)
                rows.append({
                    "chain": "events", "file": path.name, "index": idx,
                    "key": f"{path.name}:{local_id}", "local_id": local_id,
                    "slot": slot, "kind": kind,
                    "original": parsed["original"], "chinese": parsed["chinese"],
                    "prefix": parsed["prefix"], "sep": parsed["sep"],
                    "eol": parsed["eol"], "path": path,
                })
    return rows


def load_voice() -> list[dict]:
    rows = []
    for path in sorted(VOICE.glob("*.txt")):
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            fields = reader.fieldnames
            for idx, data in enumerate(reader):
                rows.append({
                    "chain": "voice", "file": path.name, "index": idx,
                    "key": f"{path.stem}:{data['source_row_id']}",
                    "audio_id": path.stem, "row_id": data["source_row_id"],
                    "chinese": data.get("chinese", ""),
                    "japanese": data.get("japanese_asr_original", ""),
                    "korean": data.get("korean_reference", ""),
                    "note": data.get("upstream_correction_note", ""),
                    "fields": fields, "data": data, "path": path,
                })
    return rows


def display_width(text: str) -> int:
    width = 0
    for ch in CTRL_RE.sub("", text):
        width += 2 if ord(ch) > 0x7F else 1
    return width


def all_chinese(events: list[dict], voice: list[dict]) -> set[str]:
    chars = set()
    for row in events + voice:
        chars.update(CTRL_RE.sub("", row["chinese"]))
    chars.discard("#")
    chars.discard("0")
    chars.discard("1")
    chars.discard("3")
    chars.discard("7")
    return chars


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\r\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in columns})


def scene_of_events(name: str) -> str:
    m = re.match(r"FLD_(M[0-9A-F]{2})_", name)
    return m.group(1) if m else name.split(".")[0]


def scene_of_audio(name: str) -> str:
    m = re.match(r"FLD_(M[0-9A-F]{2})_", name)
    return m.group(1) if m else name.split("_")[0]


def cmd_scan(args) -> int:
    out = Path(args.out_dir) if args.out_dir else OUT
    out.mkdir(parents=True, exist_ok=True)
    events = load_events()
    voice = load_voice()
    print(f"events {len(events)} rows / voice {len(voice)} cues")

    baseline = {}
    for folder in (EVENTS, VOICE):
        for path in sorted(folder.glob("*.txt")):
            baseline[str(path.relative_to(ROOT)).replace("\\", "/")] = sha256(path)
    baseline[str(GLOSSARY.relative_to(ROOT)).replace("\\", "/")] = sha256(GLOSSARY)
    baseline[str(GROUPS.relative_to(ROOT)).replace("\\", "/")] = sha256(GROUPS)
    (out / "baseline-sha256.json").write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2), encoding="utf-8")
    chars = sorted(all_chinese(events, voice))
    (out / "char-baseline.json").write_text(
        json.dumps(chars, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"baseline {len(baseline)} files / {len(chars)} distinct Chinese chars")

    # 1. same Japanese original, different Chinese
    by_jp = defaultdict(list)
    for row in events:
        by_jp[row["original"].strip()].append(row)
    dup_cols = ["japanese", "variant_count", "variants", "locations", "scene_files",
                "cross_line_suspect", "status"]
    dup_rows = []
    for jp, group in sorted(by_jp.items()):
        variants = defaultdict(list)
        for row in group:
            variants[row["chinese"]].append(row["key"])
        if len(variants) < 2:
            continue
        files = sorted({r["file"] for r in group})
        cross = not re.search(r"[。！？!?…」』）】]$", jp) or jp.count("「") > jp.count("」")
        dup_rows.append({
            "japanese": jp,
            "variant_count": len(variants),
            "variants": " ⟷ ".join(sorted(variants)),
            "locations": "; ".join(f"{c} @ {','.join(locs)}"
                                   for c, locs in sorted(variants.items())),
            "scene_files": ",".join(files),
            "cross_line_suspect": "yes" if cross else "no",
            "status": "open",
        })
    write_csv(out / "duplicate-divergence.csv", dup_cols, dup_rows)
    print(f"duplicate-divergence {len(dup_rows)} Japanese lines with >1 Chinese")

    # 2. ASR correction rows with neighbouring cues
    by_audio = defaultdict(list)
    for row in voice:
        by_audio[row["audio_id"]].append(row)
    asr_cols = ["key", "audio_id", "row_id", "start", "end", "japanese_asr",
                "korean_reference", "correction_note", "chinese",
                "prev_chinese", "next_chinese", "wav", "status"]
    asr_rows = []
    for row in voice:
        if not row["note"].strip():
            continue
        cues = by_audio[row["audio_id"]]
        pos = next(i for i, c in enumerate(cues) if c["key"] == row["key"])
        wav = sorted(WAV.rglob(f"{row['audio_id']}.wav"))
        asr_rows.append({
            "key": row["key"], "audio_id": row["audio_id"], "row_id": row["row_id"],
            "start": row["data"].get("start", ""), "end": row["data"].get("end", ""),
            "japanese_asr": row["japanese"], "korean_reference": row["korean"],
            "correction_note": row["note"], "chinese": row["chinese"],
            "prev_chinese": cues[pos - 1]["chinese"] if pos > 0 else "",
            "next_chinese": cues[pos + 1]["chinese"] if pos + 1 < len(cues) else "",
            "wav": str(wav[0].relative_to(ROOT)).replace("\\", "/") if wav else "",
            "status": "open",
        })
    write_csv(out / "asr-corrections.csv", asr_cols, asr_rows)
    print(f"asr-corrections {len(asr_rows)} rows")

    # 3. glossary pending terms + where the Japanese term occurs
    glossary = []
    for line in GLOSSARY.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        glossary.append({"term": parts[0], "name": parts[1], "category": parts[2],
                         "hits": parts[3], "catalog_id": parts[4]})
    pending = [g for g in glossary if g["name"] == "待定"]
    gl_cols = ["term", "current_name", "category", "hits", "catalog_id",
               "events_lines", "voice_lines", "sample_chinese", "status"]
    gl_rows = []
    for g in pending:
        ev_hits = [r for r in events if g["term"] in r["original"]]
        vc_hits = [r for r in voice if g["term"] in r["japanese"] or g["term"] in r["korean"]]
        samples = [r["chinese"] for r in ev_hits[:3]]
        gl_rows.append({
            "term": g["term"], "current_name": g["name"], "category": g["category"],
            "hits": g["hits"], "catalog_id": g["catalog_id"],
            "events_lines": len(ev_hits), "voice_lines": len(vc_hits),
            "sample_chinese": " ⟷ ".join(samples), "status": "open",
        })
    write_csv(out / "glossary-pending.csv", gl_cols, gl_rows)
    print(f"glossary-pending {len(gl_rows)} terms")

    # 4. scene map
    scene_map = defaultdict(lambda: {"events": [], "audio": []})
    for row in events:
        scene_map[scene_of_events(row["file"])]["events"].append(row["file"])
    for row in voice:
        scene_map[scene_of_audio(row["file"])]["audio"].append(row["audio_id"])
    sm_rows = []
    for scene, data in sorted(scene_map.items()):
        sm_rows.append({"scene": scene,
                        "events_files": len(set(data["events"])),
                        "events_rows": sum(1 for r in events if scene_of_events(r["file"]) == scene),
                        "audio_files": len(set(data["audio"])),
                        "voice_cues": sum(1 for r in voice if scene_of_audio(r["file"]) == scene)})
    write_csv(out / "scene-map.csv", ["scene", "events_files", "events_rows",
                                      "audio_files", "voice_cues"], sm_rows)

    # 5. context packs, one plain-text file per scene
    packdir = out / "context-packs"
    packdir.mkdir(parents=True, exist_ok=True)
    for scene in sorted(scene_map):
        lines = [f"# scene {scene}", "", "## game text (Japanese | Chinese | key)"]
        for row in events:
            if scene_of_events(row["file"]) == scene:
                lines.append(f"[{row['file']} {row['local_id']}] "
                             f"{row['original']} | {row['chinese']} | {row['key']}")
        lines += ["", "## voice cues (Japanese ASR | Korean | Chinese | key)"]
        for row in voice:
            if scene_of_audio(row["file"]) == scene:
                flag = " [ASR-CORRECTION]" if row["note"].strip() else ""
                lines.append(f"[{row['audio_id']} {row['row_id']}]{flag} "
                             f"{row['japanese']} | {row['korean']} | {row['chinese']} | {row['key']}")
        (packdir / f"{scene}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"context packs {len(scene_map)} scenes")

    summary = {
        "events_rows": len(events), "voice_cues": len(voice),
        "duplicate_divergence": len(dup_rows), "asr_corrections": len(asr_rows),
        "glossary_pending": len(gl_rows), "scenes": len(scene_map),
        "distinct_chinese_chars": len(chars),
        "inputs": {k: v[:16] for k, v in baseline.items()
                   if k.endswith(("专用名词表.txt", "translation-sentence-groups.csv"))},
    }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def cmd_check(args) -> int:
    out = Path(args.out_dir) if args.out_dir else OUT
    baseline_file = out / "char-baseline.json"
    if not baseline_file.exists():
        raise SystemExit("run scan first")
    baseline = set(json.loads(baseline_file.read_text(encoding="utf-8")))
    current = all_chinese(load_events(), load_voice())
    added = sorted(current - baseline)
    removed = sorted(baseline - current)
    print(f"chars baseline={len(baseline)} current={len(current)} "
          f"added={len(added)} removed={len(removed)}")
    if added:
        print("NEW CHARACTERS (font rebuild required):", "".join(added))
    if removed:
        print("unused characters:", "".join(removed))

    # Control tags are filed per resource: emphasis may move between lines of a
    # sentence group, so a per-line comparison would produce hundreds of false
    # positives.  Per-file totals must still match the Japanese original.
    tag_problems = []
    slot_warnings = []
    by_file = defaultdict(lambda: [Counter(), Counter()])
    for row in load_events():
        by_file[row["file"]][0].update(CTRL_RE.findall(row["original"]))
        by_file[row["file"]][1].update(CTRL_RE.findall(row["chinese"]))
        if row["kind"] in ("fixed_text", "ui_label") and display_width(row["chinese"]) > row["slot"]:
            slot_warnings.append((row["key"], "slot_overflow",
                                  f"width={display_width(row['chinese'])} slot={row['slot']}"))
    for filename, (want, got) in sorted(by_file.items()):
        if want != got:
            tag_problems.append((filename, "control_tag_mismatch",
                                 f"original={dict(want)} chinese={dict(got)}"))
    print(f"control-tag problems: {len(tag_problems)} / slot warnings: {len(slot_warnings)}")
    for key, issue, detail in tag_problems[:20]:
        print(" ", key, issue, detail)
    return 1 if added or tag_problems else 0


def cmd_pack(args) -> int:
    out = Path(args.out_dir) if args.out_dir else OUT
    path = out / "context-packs" / f"{args.scene}.txt"
    if not path.exists():
        raise SystemExit(f"no pack for {args.scene}; run scan")
    print(path.read_text(encoding="utf-8"))
    return 0


def cmd_apply(args) -> int:
    out = Path(args.out_dir) if args.out_dir else OUT
    tag = getattr(args, "tag", "") or ""
    # Each round keeps its own backup tree so a second apply never silently
    # reuses (and therefore loses) the pre-round state of a previously
    # touched worksheet.
    backup = out / "backup" / tag if tag else out / "backup"
    backup.mkdir(parents=True, exist_ok=True)
    events = load_events()
    voice = load_voice()
    ev_by_key = {r["key"]: r for r in events}
    vc_by_key = {r["key"]: r for r in voice}
    changes = []
    touched = set()

    # global replacements first, so exact line decisions win
    if args.replace_decisions:
        with open(args.replace_decisions, encoding="utf-8-sig", newline="") as fh:
            replacements = list(csv.DictReader(fh))
        for rep in replacements:
            old, new = rep["old"], rep["new"]
            scope = rep.get("scope", "all")
            count = 0
            for row in (events if scope in ("all", "events") else []):
                if old in row["chinese"]:
                    changes.append((row["chain"], row["key"], row["chinese"],
                                    row["chinese"].replace(old, new),
                                    f"term:{old}→{new} {rep.get('reason','')}"))
                    row["chinese"] = row["chinese"].replace(old, new)
                    touched.add(("events", row["file"]))
                    count += 1
            for row in (voice if scope in ("all", "voice") else []):
                if old in row["chinese"]:
                    changes.append((row["chain"], row["key"], row["chinese"],
                                    row["chinese"].replace(old, new),
                                    f"term:{old}→{new} {rep.get('reason','')}"))
                    row["chinese"] = row["chinese"].replace(old, new)
                    touched.add(("voice", row["file"]))
                    count += 1
            print(f"replace {old} → {new} [{scope}]: {count} rows")

    # exact line decisions
    for decision_file in args.line_decisions or []:
        with open(decision_file, encoding="utf-8-sig", newline="") as fh:
            decisions = list(csv.DictReader(fh))
        for dec in decisions:
            chain, key, new_text = dec["chain"], dec["key"], dec["new_text"]
            if new_text == "" and dec.get("allow_empty", "").lower() not in ("yes", "true", "1"):
                print(f"skip empty decision for {key} (set allow_empty=yes to override)")
                continue
            row = (ev_by_key if chain == "events" else vc_by_key).get(key)
            if row is None:
                raise SystemExit(f"unknown key: {chain}:{key}")
            old = row["chinese"]
            if old == new_text:
                continue
            if Counter(CTRL_RE.findall(old)) != Counter(CTRL_RE.findall(new_text)):
                raise SystemExit(f"control tag mismatch on {key}: {old!r} -> {new_text!r}")
            changes.append((chain, key, old, new_text, dec.get("reason", "")))
            row["chinese"] = new_text
            touched.add((chain, row["file"]))
        print(f"applied {len(decisions)} line decisions from {decision_file}")

    # write back, preserving CRLF / column order / all non-target fields
    for chain, filename in sorted(touched):
        folder = EVENTS if chain == "events" else VOICE
        path = folder / filename
        target = backup / chain / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            shutil.copy2(path, target)
        if chain == "events":
            lines = read_lines(path)
            by_index = {r["index"]: r for r in events if r["file"] == filename}
            for idx, row in by_index.items():
                parsed = parse_event_line(lines[idx])
                lines[idx] = (parsed["prefix"] + parsed["original"] + parsed["sep"]
                              + row["chinese"] + parsed["eol"])
            write_lines(path, lines)
        else:
            rows = [r for r in voice if r["file"] == filename]
            fields = rows[0]["fields"]
            with path.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=fields,
                                        delimiter="\t", lineterminator="\r\n")
                writer.writeheader()
                for row in rows:
                    data = dict(row["data"])
                    data["chinese"] = row["chinese"]
                    writer.writerow(data)
    cols = ["chain", "key", "old_chinese", "new_chinese", "reason"]
    payload = [dict(zip(cols, c)) for c in changes]
    write_csv(out / "changelog.csv", cols, payload)
    if tag:
        write_csv(out / f"changelog-{tag}.csv", cols, payload)
    print(f"changed {len(changes)} rows in {len(touched)} files; "
          f"backups in {backup}; changelog written")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("scan", "check", "pack", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--out-dir", default=None)
        if name == "pack":
            p.add_argument("--scene", required=True)
        if name == "apply":
            p.add_argument("--line-decisions", nargs="*", default=[])
            p.add_argument("--replace-decisions", default=None)
            p.add_argument("--tag", default="",
                           help="isolate backups/changelog snapshot for this round")
    args = ap.parse_args()
    return {"scan": cmd_scan, "check": cmd_check,
            "pack": cmd_pack, "apply": cmd_apply}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
