#!/usr/bin/env python3
"""Align each voice file's cue sequence to the writer's draft, monotonically.

Per-cue best-match is not enough: one game sentence is often split across
several cues, and the draft has lines the game dropped.  This tool therefore
aligns a whole audio file at once:

    cues  c1 c2 c3 ...            (fixed order, from the worksheet)
    draft s1 s2 s3 ...            (fixed order, inside one chapter window)
    find an increasing mapping  c_i -> s_j  maximising total similarity,
    gaps on either side are free (dropped lines / cues with no counterpart)

Only after a run of consecutive pairs is confirmed as one passage do we look at
per-cue differences.  The tool is READ ONLY: it writes evidence tables under
work/asr/proofread/ and never edits work/translation/.

Outputs
  script-aligned.csv        one row per cue: matched draft line, score, block
  script-corrections.csv    comparable pairs only, with the proposed Japanese
  script-align-summary.json
"""

from __future__ import annotations

import argparse
import csv
import difflib
import importlib.util
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work/asr/proofread"
MATCH = OUT / "author-script-match.csv"
CTRL_RE = re.compile(r"#\d")
KANJI = re.compile(r"[\u3400-\u9fff]")


def load_match_module():
    spec = importlib.util.spec_from_file_location(
        "mas", ROOT / "tools/match-author-script.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def diff_segments(a: str, b: str):
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(a[i1:i2], b[j1:j2])
            for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]


def all_kana(s: str) -> bool:
    return bool(s) and all(0x3041 <= ord(c) <= 0x3096 for c in s)


def all_kanji(s: str) -> bool:
    return bool(s) and all(0x3400 <= ord(c) <= 0x9FFF for c in s)


def orthographic(x: str, y: str) -> bool:
    """達/たち, 様/さま, 下/くだ: same reading, different script."""
    if not x or not y:
        return False
    return (all_kana(x) and all_kanji(y)) or (all_kanji(x) and all_kana(y))


def classify(script_n: str, cue_n: str) -> str:
    if script_n == cue_n:
        return "same"
    diffs = diff_segments(script_n, cue_n)
    content = [(x, y) for x, y in diffs
               if (len(x) >= 2 or len(y) >= 2)
               and (KANJI.search(x) or KANJI.search(y))
               and not orthographic(x, y)]
    if not content:
        return "kana"
    ratio = difflib.SequenceMatcher(
        None, script_n, cue_n, autojunk=False).ratio()
    return "rewrite" if ratio < 0.70 else "content"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--min-score", type=float, default=0.35,
                    help="minimum trigram Dice for a candidate pair")
    ap.add_argument("--window", type=int, default=600,
                    help="maximum draft lines considered per audio file")
    ap.add_argument("--limit", type=int, default=0,
                    help="debug: only the first N audio files")
    args = ap.parse_args()

    mas = load_match_module()
    chapters = mas.load_chapters()
    script = mas.extract_lines(chapters)
    index, exact = mas.build_index(script)

    # chapter spans, so the window follows the story instead of the whole draft
    by_file = defaultdict(list)
    for r in script:
        by_file[r["file"]].append(r)
    spans = []
    for f, rows in by_file.items():
        fmax = max(r["line"] for r in rows)
        starts = [c for c in chapters if c["file"] == f]
        for n, c in enumerate(starts):
            lo = int(c["line"])
            hi = int(starts[n + 1]["line"]) - 1 if n + 1 < len(starts) else fmax
            spans.append((f, lo, min(hi, fmax)))
    idx_of = {(r["file"], r["line"]): i for i, r in enumerate(script)}

    rows = [r for r in csv.DictReader(MATCH.open(encoding="utf-8-sig", newline=""))
            if r["chain"] == "voice"]
    files: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        files[r["audio_id"]].append(r)

    aligned, corrections = [], []
    stats = Counter()
    items = sorted(files.items())
    if args.limit:
        items = items[:args.limit]
    for n, (audio_id, cues) in enumerate(items, 1):
        if n % 200 == 0:
            print(f"  aligned {n}/{len(files)} files", flush=True)

        cands: list[list[tuple[int, float]]] = []
        for cue in cues:
            q = mas.norm(cue["japanese"])
            qg = mas.ngrams(q)
            hits: Counter[int] = Counter()
            for g in qg:
                for i in index.get(g, ()):
                    hits[i] += 1
            scored = []
            for i, _ in hits.most_common(40):
                inner = script[i]["norm"]
                if not inner:
                    continue
                sg = mas.ngrams(inner)
                dice = 2 * len(qg & sg) / (len(qg) + len(sg)) if qg and sg else 0.0
                if dice >= args.min_score:
                    scored.append((i, round(dice, 4)))
            cands.append(scored)

        flat = [c for cs in cands for c in cs]
        if not flat:
            for cue in cues:
                aligned.append({**pick(cue), "script_file": "", "script_line": "",
                                "script_chapter": "", "script_kind": "",
                                "script_text": "", "score": "", "dice": "",
                                "block_id": "", "block_size": 0,
                                "support": "none"})
            stats["no_anchor"] += len(cues)
            continue

        anchor = max(flat, key=lambda x: x[1])[0]
        af, al = script[anchor]["file"], script[anchor]["line"]
        lo = hi = None
        for k, (f, a, b) in enumerate(spans):
            if f == af and a <= al <= b:
                prev_lo = spans[k - 1][1] if k > 0 and spans[k - 1][0] == f else a
                next_hi = spans[k + 1][2] if k + 1 < len(spans) and spans[k + 1][0] == f else b
                lo, hi = prev_lo, next_hi
                break
        if lo is None:
            lo, hi = al, al
        window = [idx_of[(af, ln)] for ln in range(lo, hi + 1)
                  if (af, ln) in idx_of][:args.window]
        if not window:
            for cue in cues:
                aligned.append({**pick(cue), "script_file": "", "script_line": "",
                                "script_chapter": "", "script_kind": "",
                                "script_text": "", "score": "", "dice": "",
                                "block_id": "", "block_size": 0,
                                "support": "none"})
            stats["no_anchor"] += len(cues)
            continue
        pos = {gi: k for k, gi in enumerate(window)}
        W = len(window)
        N = len(cues)

        score = [[0.0] * W for _ in range(N)]
        for i, cs in enumerate(cands):
            for gi, s in cs:
                k = pos.get(gi)
                if k is not None:
                    score[i][k] = s

        dp = [[0.0] * (W + 1) for _ in range(N + 1)]
        for i in range(1, N + 1):
            row, up = dp[i], dp[i - 1]
            sc = score[i - 1]
            for k in range(1, W + 1):
                best = up[k] if up[k] > row[k - 1] else row[k - 1]
                s = sc[k - 1]
                if s > 0:
                    cand = up[k - 1] + s
                    if cand > best:
                        best = cand
                row[k] = best

        pairs = []
        i, k = N, W
        while i > 0 and k > 0:
            if abs(dp[i][k] - dp[i - 1][k]) < 1e-9:
                i -= 1
            elif abs(dp[i][k] - dp[i][k - 1]) < 1e-9:
                k -= 1
            else:
                pairs.append((i - 1, k - 1))
                i -= 1
                k -= 1
        pairs.reverse()

        block_id, block_size, blocks = "", 0, []
        for a, b in pairs:
            if blocks and a == blocks[-1][-1][0] + 1 and \
                    b - blocks[-1][-1][1] <= 3:
                blocks[-1].append((a, b))
            else:
                blocks.append([(a, b)])
        for bn, blk in enumerate(blocks, 1):
            if len(blk) >= 2:
                for a, b in blk:
                    block_size = max(block_size, len(blk))

        pair_of = {a: b for a, b in pairs}
        blk_of = {}
        for bn, blk in enumerate(blocks, 1):
            for a, b in blk:
                blk_of[a] = (f"{audio_id}#{bn}", len(blk))

        for i, cue in enumerate(cues):
            rec = pick(cue)
            if i in pair_of:
                k = pair_of[i]
                s = script[window[k]]
                bid, bsz = blk_of.get(i, ("", 0))
                qn = mas.norm(cue["japanese"])
                exact = difflib.SequenceMatcher(
                    None, qn, s["norm"], autojunk=False).ratio() if s["norm"] else 0.0
                rec.update({
                    "script_file": s["file"], "script_line": s["line"],
                    "script_chapter": s["chapter"], "script_kind": s["kind"],
                    "script_text": s["raw"], "score": round(exact, 4),
                    "dice": score[i][k],
                    "block_id": bid if bsz >= 2 else "",
                    "block_size": bsz,
                    "support": "passage" if bsz >= 2 else "single",
                })
                aligned.append(rec)
                stats["paired"] += 1
                if bsz >= 2:
                    stats["in_passage"] += 1
                if s["kind"] != "dialogue":
                    continue
                cn = s["norm"]
                if not cn or not qn:
                    continue
                lr = min(len(cn), len(qn)) / max(len(cn), len(qn))
                cat = classify(cn, qn)
                if lr < 0.72:
                    stats["fragment"] += 1
                    corrections.append({
                        **rec, "category": "fragment",
                        "length_ratio": round(lr, 3), "diff": "",
                        "proposed_japanese": "", "note": "cue 只是剧本行的一部分，不做整句替换",
                    })
                    continue
                stats[cat] += 1
                corrections.append({
                    **rec, "category": cat,
                    "length_ratio": round(lr, 3),
                    "diff": "; ".join(f"{x or '∅'}→{y or '∅'}"
                                      for x, y in diff_segments(cn, qn)[:4]),
                    "proposed_japanese": s["raw"],
                    "note": "passage" if bsz >= 2 else "single",
                })
            else:
                rec.update({"script_file": "", "script_line": "",
                            "script_chapter": "", "script_kind": "",
                            "script_text": "", "score": "", "dice": "",
                            "block_id": "", "block_size": 0,
                            "support": "none"})
                aligned.append(rec)

    def dump(path: Path, data: list[dict]):
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0].keys()))
            w.writeheader()
            w.writerows(data)

    dump(OUT / "script-aligned.csv", aligned)
    dump(OUT / "script-corrections.csv", corrections)
    summary = {
        "voice_cues": len(aligned),
        "audio_files": len(files),
        "paired": stats["paired"],
        "paired_rate": round(stats["paired"] / len(aligned), 4),
        "in_passage": stats["in_passage"],
        "no_anchor": stats["no_anchor"],
        "categories": {k: v for k, v in stats.items()
                       if k in ("same", "kana", "content", "rewrite", "fragment")},
        "correction_rows": len(corrections),
        "min_score": args.min_score,
        "note": "A passage-level match confirms the correspondence; a content "
                "difference may still be a production rewrite, not an ASR error.",
    }
    (OUT / "script-align-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def pick(row: dict) -> dict:
    return {k: row.get(k, "") for k in
            ("chain", "key", "file", "audio_id", "row_id", "japanese",
             "chinese", "korean", "asr", "asr2", "verdict", "priority")}


if __name__ == "__main__":
    raise SystemExit(main())
