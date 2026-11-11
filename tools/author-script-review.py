#!/usr/bin/env python3
"""Turn author-script matches into reviewable evidence groups.

Consumes work/asr/proofread/author-script-match.csv and groups rows that share
the same matched draft line, so a sentence split across cues is reviewed once
instead of once per fragment.  READ ONLY: it writes candidate tables under
work/asr/proofread/ and never edits work/translation/.

Categories
  confirm      normalised game sentence == normalised draft line
  minor        only kana / okurigana / particle level differences
  content      at least one content-word (kanji) difference, needs judgement
  paraphrase   same draft line but substantially rewritten in the game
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
OUT = ROOT / "work/asr/proofread"
MATCH = OUT / "author-script-match.csv"

CTRL_RE = re.compile(r"#\d")
KANJI = re.compile(r"[\u3400-\u9fff]")


def norm(text: str) -> str:
    text = CTRL_RE.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    out = []
    for ch in text:
        o = ord(ch)
        if 0x30A1 <= o <= 0x30F6 or 0x30F7 <= o <= 0x30FA:
            o -= 0x60
        if 0x3041 <= o <= 0x3096 or 0x3400 <= o <= 0x9FFF \
                or (ch.isascii() and ch.isalnum()):
            out.append(chr(o).lower() if o < 0x80 else chr(o))
    return "".join(out)


def diff_segments(a: str, b: str) -> list[tuple[str, str]]:
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append((a[i1:i2], b[j1:j2]))
    return out


def classify(a: str, b: str) -> tuple[str, list[tuple[str, str]]]:
    if a == b:
        return "confirm", []
    diffs = diff_segments(a, b)
    content = [(x, y) for x, y in diffs
               if (len(x) >= 2 or len(y) >= 2) and (KANJI.search(x) or KANJI.search(y))]
    if not content:
        return "minor", diffs
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    if ratio < 0.75 or len(content) >= 3:
        return "paraphrase", diffs
    return "content", diffs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--threshold", type=float, default=0.80)
    args = ap.parse_args()

    with MATCH.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    def strong(r):
        return r["match_type"] in ("exact", "contained") or \
            (r["match_type"] == "fuzzy" and float(r["score"]) >= args.threshold)

    groups: dict[tuple, list[dict]] = defaultdict(list)
    order: list[tuple] = []
    for r in rows:
        if not strong(r) or not r["script_file"]:
            continue
        key = (r["chain"], r["script_file"], r["script_line"], r["query_text"])
        if key not in groups:
            order.append(key)
        groups[key].append(r)

    out_rows = []
    for n, key in enumerate(order, 1):
        members = groups[key]
        chain, sfile, sline, query = key
        script = members[0]["script_text"]
        a, b = norm(script), norm(query)
        cat, diffs = classify(a, b)
        out_rows.append({
            "group_id": f"S{n:04d}",
            "chain": chain,
            "category": cat,
            "score": members[0]["score"],
            "match_type": members[0]["match_type"],
            "row_count": len(members),
            "keys": "|".join(m["key"] for m in members),
            "script_file": sfile,
            "script_line": sline,
            "script_chapter": members[0]["script_chapter"],
            "script_text": script,
            "game_text": query,
            "diff": "; ".join(f"{x or '∅'}→{y or '∅'}" for x, y in diffs[:4]),
            "chinese": " / ".join(m["chinese"] for m in members),
            "korean": " / ".join(m["korean"] for m in members),
            "upstream": " / ".join(m["japanese"] for m in members),
            "asr": " / ".join(m["asr"] for m in members),
            "priority": members[0]["priority"],
        })

    cols = list(out_rows[0].keys())
    with (OUT / "author-script-review.csv").open(
            "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(out_rows)

    by_cat = Counter(r["category"] for r in out_rows)
    by_chain = defaultdict(Counter)
    for r in out_rows:
        by_chain[r["chain"]][r["category"]] += 1
    summary = {
        "groups": len(out_rows),
        "by_category": dict(by_cat),
        "by_chain": {k: dict(v) for k, v in by_chain.items()},
        "rows_covered": sum(r["row_count"] for r in out_rows),
        "threshold": args.threshold,
    }
    (OUT / "author-script-review-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
