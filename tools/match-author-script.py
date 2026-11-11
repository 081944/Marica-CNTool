#!/usr/bin/env python3
"""Match the writer's early Japanese draft against the game corpus.

The draft (遠藤正二朗, 超能力少女まりか, 1995) lives in
work/audio/reference/senka-marica/t01_01..13.txt.  It is prose, has no voice
ids, and is explicitly an EARLY draft: the author notes that some plot and
character names differ from the shipped game and that chapters 14, 21 and part
of 26 were cut after recording.

Therefore this tool is READ ONLY.  It reports how well each game sentence can
be matched to the draft and where the draft disagrees; it never writes back to
work/translation/.  A match is evidence about the Japanese wording, not proof
that the Chinese translation is correct.

Game text is split into display lines, so matching is done per sentence unit:
events use the catalog unit_id, voice groups consecutive cues until a sentence
end mark (max 4 cues).

Outputs (under work/asr/proofread/):
  author-script-lines.csv   one row per extracted draft line
  author-script-units.csv   one row per game sentence unit + best draft match
  author-script-match.csv   one row per game line, inheriting its unit result
  author-script-summary.json
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = ROOT / "work/audio/reference/senka-marica"
CHAPTERS = SCRIPT_DIR / "chapters.csv"
CATALOG = ROOT / "work/text/catalog/japan"
OUT = ROOT / "work/asr/proofread"
COMPARISON = OUT / "asr-comparison.csv"

CHAPTER_RE = re.compile(r"^［.*］")
CTRL_RE = re.compile(r"#\d")
SENT_END = ("。", "！", "？", "!", "?", "…", "」", "』", "）", ")")


def norm(text: str) -> str:
    """Aggressive normalisation for cross-source matching.

    - strips control tags and punctuation
    - folds katakana to hiragana (the game writes names as マリカ while the
      draft writes まりか; without this the two never match)
    """
    text = CTRL_RE.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    out = []
    for ch in text:
        o = ord(ch)
        if 0x30A1 <= o <= 0x30F6:
            o -= 0x60
        elif 0x30F7 <= o <= 0x30FA:
            o -= 0x60
        if 0x3041 <= o <= 0x3096 or 0x3400 <= o <= 0x9FFF \
                or (ch.isascii() and ch.isalnum()):
            out.append(chr(o).lower() if o < 0x80 else chr(o))
    return "".join(out)


def ngrams(text: str, n: int = 3) -> set[str]:
    if len(text) < n:
        return {text} if text else set()
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def load_chapters() -> list[dict]:
    with CHAPTERS.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def chapter_at(chapters: list[dict], file: str, line_no: int) -> str:
    found = ""
    for c in chapters:
        if c["file"] == file and int(c["line"]) <= line_no:
            found = c["heading"]
        elif c["file"] > file:
            break
    return found


def extract_lines(chapters: list[dict]) -> list[dict]:
    """Join multi-line 「...」 dialogue into single logical lines."""
    rows: list[dict] = []
    for path in sorted(SCRIPT_DIR.glob("t01_*.txt")):
        if path.suffix != ".txt":
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        pending: list[str] | None = None
        pending_start = 0
        for i, raw in enumerate(lines, 1):
            stripped = raw.lstrip("　 \t")
            if not stripped:
                continue
            if pending is not None:
                pending.append(stripped)
                if "」" in stripped:
                    rows.append(make_row(path.name, pending_start,
                                         "".join(pending), "dialogue", chapters))
                    pending = None
                continue
            if CHAPTER_RE.match(stripped) or re.match(r"^…[０-９0-9]+$", stripped):
                continue
            if stripped.startswith("「"):
                if "」" in stripped[1:]:
                    rows.append(make_row(path.name, i, stripped,
                                         "dialogue", chapters))
                else:
                    pending = [stripped]
                    pending_start = i
                continue
            rows.append(make_row(path.name, i, stripped, "narration", chapters))
    return rows


def make_row(file: str, line_no: int, text: str, kind: str,
             chapters: list[dict]) -> dict:
    inner = text
    m = re.search(r"「(.*)」", text, re.S)
    if m:
        inner = m.group(1)
    return {
        "file": file,
        "line": line_no,
        "chapter": chapter_at(chapters, file, line_no),
        "kind": kind,
        "raw": text.replace("\t", " ").strip(),
        "norm": norm(inner),
    }


def build_index(script_rows: list[dict]):
    index: dict[str, list[int]] = defaultdict(list)
    exact: dict[str, list[int]] = defaultdict(list)
    for i, row in enumerate(script_rows):
        n = row["norm"]
        if n:
            exact.setdefault(n, []).append(i)
        for g in ngrams(n):
            index[g].append(i)
    return dict(index), dict(exact)


def best_match(queries, script_rows: list[dict], index: dict[str, list[int]],
               exact: dict[str, list[int]], min_len: int, top: int = 40) -> dict:
    """Best draft line for any of the query variants (longest first)."""
    if isinstance(queries, str):
        queries = [queries]
    qs = [norm(q) for q in queries]
    qs = sorted({q for q in qs if len(q) >= min_len}, key=len, reverse=True)
    empty = {"match_type": "none", "score": 0.0, "idx": -1,
             "script_norm": "", "ambiguity": 0, "query": ""}
    if not qs:
        return {**empty, "match_type": "too_short"}

    for q in qs:
        ids = exact.get(q, [])
        if ids:
            return {"match_type": "exact", "score": 1.0, "idx": ids[0],
                    "script_norm": script_rows[ids[0]]["norm"],
                    "ambiguity": len(ids), "query": q}

    hits: Counter[int] = Counter()
    for q in qs:
        for g in ngrams(q):
            for i in index.get(g, ()):
                hits[i] += 1
    if not hits:
        return empty

    best = dict(empty)
    for q in qs:
        for i in hits:
            s = script_rows[i]["norm"]
            if not s:
                continue
            short, long_ = (q, s) if len(q) <= len(s) else (s, q)
            if short in long_ and len(short) / len(long_) >= 0.6:
                if len(short) > len(best.get("script_norm", "")) or \
                        best["match_type"] not in ("contained", "exact"):
                    best = {"match_type": "contained", "score": 0.95, "idx": i,
                            "script_norm": s, "ambiguity": len(hits),
                            "query": q}
    if best["match_type"] == "contained":
        return best

    candidates = [i for i, _ in hits.most_common(top)]
    scorer = difflib.SequenceMatcher()
    for q in qs:
        for i in candidates:
            s = script_rows[i]["norm"]
            if not s:
                continue
            scorer.set_seq1(q)
            scorer.set_seq2(s)
            r = scorer.ratio()
            if r > best["score"]:
                best = {"match_type": "fuzzy", "score": round(r, 4), "idx": i,
                        "script_norm": s, "ambiguity": len(hits), "query": q}
    return best


def load_game_rows() -> list[dict]:
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ps", ROOT / "tools/proofread_semantics.py")
    ps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ps)

    rows: list[dict] = []
    for r in ps.load_events():
        rows.append({"chain": "events", "key": r["key"], "file": r["file"],
                     "japanese": r["original"], "chinese": r["chinese"],
                     "source": "rom", "audio_id": "", "row_id": "",
                     "local_id": r["local_id"], "korean": "", "asr": "",
                     "asr2": "", "verdict": "", "priority": ""})
    for r in ps.load_voice():
        rows.append({"chain": "voice", "key": f"{r['audio_id']}:{r['row_id']}",
                     "file": r["audio_id"] + ".txt",
                     "japanese": r["japanese"], "chinese": r["chinese"],
                     "source": "upstream_asr", "audio_id": r["audio_id"],
                     "row_id": r["row_id"], "local_id": r["row_id"],
                     "korean": r["korean"], "asr": "", "asr2": "",
                     "verdict": "", "priority": ""})
    if COMPARISON.exists():
        with COMPARISON.open(encoding="utf-8-sig", newline="") as f:
            comp = {(r["audio_id"], r["source_row_id"]): r
                    for r in csv.DictReader(f)}
        for r in rows:
            if r["chain"] != "voice":
                continue
            c = comp.get((r["audio_id"], r["row_id"]))
            if c:
                r["asr"] = c.get("asr_kotoba-all", "").strip()
                r["asr2"] = c.get("asr_largev3-crosscheck", "").strip()
                r["verdict"] = c.get("verdict", "")
                r["priority"] = c.get("priority", "")
    return rows


def load_catalog_units() -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    for path in sorted(CATALOG.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        fname = data["source"].replace("/", "_") + ".txt"
        for rec in data.get("records", []):
            mapping[(fname, rec["local_id"])] = rec.get("unit_id", "")
    return mapping


def build_units(rows: list[dict]) -> list[dict]:
    cat = load_catalog_units()
    units: list[dict] = []
    by_unit: dict[tuple[str, str], list[dict]] = defaultdict(list)
    order: list[tuple[str, str]] = []
    for r in rows:
        if r["chain"] == "events":
            uid = cat.get((r["file"], r["local_id"]), "")
            key = (r["file"], uid or r["local_id"])
            if key not in by_unit:
                order.append(key)
            by_unit[key].append(r)
        else:
            key = (r["file"], r["row_id"])
            if key not in by_unit:
                order.append(key)
            by_unit[key].append(r)
    # voice: merge consecutive cues into sentence units
    voice_units: list[dict] = []
    cur: list[dict] = []
    for key in order:
        group = by_unit[key]
        r = group[0]
        if r["chain"] == "events":
            units.append({"unit_id": key[1], "chain": "events",
                          "keys": [x["key"] for x in group],
                          "japanese": "".join(x["japanese"] for x in group)})
            continue
        cur.append(r)
        joined = "".join(x["japanese"] for x in cur).rstrip()
        if joined.endswith(SENT_END) or len(cur) >= 4:
            voice_units.append(cur)
            cur = []
    if cur:
        voice_units.append(cur)
    for group in voice_units:
        units.append({"unit_id": f"{group[0]['audio_id']}:{group[0]['row_id']}",
                      "chain": "voice",
                      "keys": [x["key"] for x in group],
                      "japanese": "".join(x["japanese"] for x in group)})
    return units


def cmd_run(args) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    chapters = load_chapters()
    script_rows = extract_lines(chapters)
    with (OUT / "author-script-lines.csv").open(
            "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file", "line", "chapter", "kind",
                                          "norm", "raw"])
        w.writeheader()
        w.writerows(script_rows)
    index, exact = build_index(script_rows)

    rows = load_game_rows()
    units = build_units(rows)
    print(f"script lines {len(script_rows)} / game rows {len(rows)} "
          f"/ units {len(units)}")

    unit_rows = []
    unit_match: dict[str, dict] = {}
    unit_of: dict[str, dict] = {}
    pos_of: dict[str, int] = {}
    unit_seq: dict[str, list[dict]] = {}
    row_by_key = {r["key"]: r for r in rows}
    for n, u in enumerate(units, 1):
        if n % 1000 == 0:
            print(f"  unit {n}/{len(units)}", flush=True)
        m = best_match(u["japanese"], script_rows, index, exact, args.min_len)
        unit_match[u["unit_id"]] = m
        unit_seq[u["unit_id"]] = [row_by_key[k] for k in u["keys"]]
        for i, k in enumerate(u["keys"]):
            unit_of[k] = u
            pos_of[k] = i
        s = script_rows[m["idx"]] if m["idx"] >= 0 else None
        unit_rows.append({
            "unit_id": u["unit_id"], "chain": u["chain"],
            "row_count": len(u["keys"]), "keys": "|".join(u["keys"]),
            "japanese": u["japanese"], "match_type": m["match_type"],
            "score": m["score"], "ambiguity": m["ambiguity"],
            "query_len": len(m.get("query", "")),
            "script_file": s["file"] if s else "",
            "script_line": s["line"] if s else "",
            "script_chapter": s["chapter"] if s else "",
            "script_kind": s["kind"] if s else "",
            "script_text": s["raw"] if s else "",
            "identical": "yes" if m["match_type"] == "exact" else "no",
        })

    with (OUT / "author-script-units.csv").open(
            "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(unit_rows[0].keys()))
        w.writeheader()
        w.writerows(unit_rows)

    rank = {"exact": 3, "contained": 2, "fuzzy": 1, "none": 0, "too_short": 0}

    def pick(a: dict, b: dict) -> dict:
        if rank.get(b["match_type"], 0) > rank.get(a["match_type"], 0):
            return b
        if rank.get(b["match_type"], 0) < rank.get(a["match_type"], 0):
            return a
        return b if b["score"] > a["score"] else a

    out_rows = []
    for n, r in enumerate(rows, 1):
        if n % 1000 == 0:
            print(f"  row {n}/{len(rows)}", flush=True)
        u = unit_of[r["key"]]
        pos = pos_of[r["key"]]
        seq = unit_seq[u["unit_id"]]
        variants = [r["japanese"]]
        if len(seq) > 1:
            if pos + 1 < len(seq):
                variants.append("".join(x["japanese"] for x in seq[pos:pos + 2]))
            if pos > 0:
                variants.append("".join(x["japanese"] for x in seq[pos - 1:pos + 1]))
        variants.append(u["japanese"])
        row_m = best_match(variants, script_rows, index, exact, args.min_len)
        best = pick(row_m, unit_match[u["unit_id"]])
        s = script_rows[best["idx"]] if best["idx"] >= 0 else None
        scope = "row" if best is row_m else "unit"
        qraw = next((v for v in variants if norm(v) == best.get("query", "")), "")
        rec = {k: r.get(k, "") for k in
               ("chain", "key", "file", "japanese", "chinese", "source",
                "audio_id", "row_id", "korean", "asr", "asr2", "verdict",
                "priority")}
        rec.update({
            "unit_id": u["unit_id"],
            "match_scope": scope,
            "match_type": best["match_type"],
            "score": best["score"],
            "query_len": len(best.get("query", "")),
            "query_text": qraw,
            "identical": "yes" if best["match_type"] == "exact" else "no",
            "script_file": s["file"] if s else "",
            "script_line": s["line"] if s else "",
            "script_chapter": s["chapter"] if s else "",
            "script_kind": s["kind"] if s else "",
            "script_text": s["raw"] if s else "",
        })
        out_rows.append(rec)

    with (OUT / "author-script-match.csv").open(
            "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    def strong(rec):
        return rec["match_type"] in ("exact", "contained") or \
            (rec["match_type"] == "fuzzy" and rec["score"] >= args.threshold)

    by_chain = defaultdict(Counter)
    for u in unit_rows:
        by_chain[u["chain"]][u["match_type"]] += 1
    strong_units = [u for u in unit_rows if strong(u)]
    strong_rows = [r for r in out_rows if strong(r)]
    chapter_counter = Counter(u["script_chapter"] for u in strong_units)
    row_by_chain = defaultdict(Counter)
    for r in out_rows:
        row_by_chain[r["chain"]][r["match_type"]] += 1
    summary = {
        "script_files": 13,
        "script_lines": len(script_rows),
        "script_dialogue_lines": sum(1 for r in script_rows
                                     if r["kind"] == "dialogue"),
        "script_chapters": len(chapters),
        "game_rows": len(rows),
        "game_units": len(units),
        "unit_match_types": dict(Counter(u["match_type"] for u in unit_rows)),
        "unit_by_chain": {k: dict(v) for k, v in by_chain.items()},
        "strong_units": len(strong_units),
        "strong_unit_rate": round(len(strong_units) / len(unit_rows), 4),
        "identical_units": sum(1 for u in unit_rows if u["identical"] == "yes"),
        "strong_but_not_identical": sum(1 for u in strong_units
                                        if u["identical"] != "yes"),
        "row_match_types": dict(Counter(r["match_type"] for r in out_rows)),
        "row_by_chain": {k: dict(v) for k, v in row_by_chain.items()},
        "strong_rows": len(strong_rows),
        "strong_row_rate": round(len(strong_rows) / len(out_rows), 4),
        "identical_rows": sum(1 for r in out_rows if r["identical"] == "yes"),
        "strong_by_chapter": dict(chapter_counter.most_common()),
        "strong_threshold": args.threshold,
        "min_len": args.min_len,
        "note": "A match proves wording overlap with an EARLY draft, not that "
                "the Chinese translation is correct.",
    }
    (OUT / "author-script-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--min-len", type=int, default=6,
                    help="minimum normalised length for fuzzy matching")
    ap.add_argument("--threshold", type=float, default=0.80,
                    help="SequenceMatcher score counted as a strong fuzzy match")
    return cmd_run(ap.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
