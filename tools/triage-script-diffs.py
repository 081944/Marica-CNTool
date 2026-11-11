#!/usr/bin/env python3
"""把剧本对齐产出的「实词差异」按**成品用法的出现频次**分成几类。

背景
----
`tools/align-author-script.py` 会输出 172 条 `content` 差异（听写稿与作者剧本
在实词上不一致）。这些差异绝大多数不是听写错误，而是成品**改过名**——剧本是
1995 年的早期版本，成品把 `武藤まりか` 换成了 `神崎マリカ`、`真実の徒` 换成了
`ファクト機関`。照着剧本改反而会把成品改回旧版。

区分办法不靠逐条肉眼读，而是看**差异词在成品全库里出现多少次**：

- 成品用词在全库反复出现 → 成品的固定叫法（改名/改写），不能按剧本改。
  `神崎`、`ファクト機関`、`トゥルーマン` 都属于这一类。
- 成品用词在全库只出现一两次，而剧本用词在库里更常见 → 极可能是**一次性听写错误**。
  `粘土売り機`（剧本 `念動力`）、`真相真理`（剧本 `深層心理`）、
  `正徳デパート`（剧本 `西徳デパート`）都属于这一类。

依据是：系统性改名必然反复出现，听写错误必然是个例。

差异词用 `difflib` 的 opcode 切出最小替换段，不把前后文算进去——
否则 `母さん / かあさん` 这种只差一个词的会被当成整段不同。

已经改过中文的行（第 4、5 轮）会标 `already_fixed`，避免重复复核。

只读脚本，不写 `work/translation/`。

用法
----
    python tools/triage-script-diffs.py
    python tools/triage-script-diffs.py --show suspect_asr
    python tools/triage-script-diffs.py --min-block 1 --min-established 4
"""

from __future__ import annotations

import argparse
import csv
import difflib
import importlib.util
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work/asr/proofread"
SOURCE = OUT / "script-corrections.csv"
TARGET = OUT / "script-diff-triage.csv"
SUMMARY = OUT / "script-diff-triage-summary.json"
CHANGELOGS = [
    ROOT / "work/build/proofread-semantics/changelog-script-round4.csv",
    ROOT / "work/build/proofread-semantics/changelog-script-round4b.csv",
    ROOT / "work/build/proofread-semantics/changelog-script-round5.csv",
]


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def diff_runs(a: str, b: str) -> tuple[list[str], list[str]]:
    """返回 a 侧、b 侧的最小差异片段列表（不含公共前后文）。"""
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    a_runs: list[str] = []
    b_runs: list[str] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("replace", "delete"):
            a_runs.append(a[i1:i2])
        if tag in ("replace", "insert"):
            b_runs.append(b[j1:j2])
    return a_runs, b_runs


def trim_pair(x: str, y: str) -> tuple[str, str]:
    """把 replace 段两侧共同的字符剥掉，只留真正不同的部分。"""
    i = 0
    while i < len(x) and i < len(y) and x[i] == y[i]:
        i += 1
    j = 0
    while j < len(x) - i and j < len(y) - i and x[-1 - j] == y[-1 - j]:
        j += 1
    return x[i:len(x) - j], y[i:len(y) - j]


def load_fixed_keys() -> dict[str, str]:
    """第 4、5 轮改过的行，键为 chain:key，值为轮次。"""
    fixed: dict[str, str] = {}
    for path in CHANGELOGS:
        if not path.exists():
            continue
        tag = path.stem.replace("changelog-script-", "")
        with path.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                fixed[f"{r['chain']}:{r['key']}"] = tag
    return fixed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--category", default="content",
                    help="只看某一类差异，默认 content（实词差异）")
    ap.add_argument("--min-block", type=int, default=2,
                    help="block_size 下限，默认 2（只保留已确认段落）")
    ap.add_argument("--min-established", type=int, default=5,
                    help="成品用词出现多少次算「固定叫法」，默认 5")
    ap.add_argument("--suspect-max", type=int, default=2,
                    help="成品用词出现不超过多少次算「疑似听错」，默认 2")
    ap.add_argument("--show", default="all",
                    help="all / suspect_asr / review / kana_variant / established / short_diff")
    ap.add_argument("--limit", type=int, default=0, help="只打印前 N 条，0 为全部")
    args = ap.parse_args()

    if not SOURCE.exists():
        raise SystemExit(f"缺少 {SOURCE}，先跑 tools/align-author-script.py")

    mas = load_module("mas", "match-author-script.py")
    norm = mas.norm

    with SOURCE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    picked = [r for r in rows
              if r["category"] == args.category
              and int(r["block_size"] or 0) >= args.min_block]
    if not picked:
        raise SystemExit("没有符合条件的行")

    corpus = [norm(r["japanese"]) for r in mas.load_game_rows() if r["japanese"]]
    fixed = load_fixed_keys()

    def count(needle: str) -> int:
        return sum(1 for s in corpus if needle in s)

    out: list[dict] = []
    for r in picked:
        g_runs, d_runs = diff_runs(norm(r["japanese"]), norm(r["script_text"]))
        if len(g_runs) == 1 and len(d_runs) == 1:
            g_runs[0], d_runs[0] = trim_pair(g_runs[0], d_runs[0])

        g_runs = [x for x in g_runs if x]
        d_runs = [x for x in d_runs if x]
        g_cnt = max((count(x) for x in g_runs), default=0)
        d_cnt = max((count(x) for x in d_runs), default=0)
        g_txt = "|".join(g_runs)
        d_txt = "|".join(d_runs)

        # 只差一个假名/送假名，或差异段都是单字虚词：频次无意义
        if not g_runs or not d_runs:
            verdict = "short_diff"
            reason = "只有插入/删除，或差异段为空，需人工读"
        elif min(len(g_txt), len(d_txt)) <= 1 and g_cnt >= 5 and d_cnt >= 5:
            verdict = "kana_variant"
            reason = f"单字差异且两侧都常见（成品 {g_cnt} / 剧本 {d_cnt}），按假名/送假名处理"
        elif g_cnt <= args.suspect_max and d_cnt > g_cnt:
            verdict = "suspect_asr"
            reason = f"成品用词仅 {g_cnt} 处、剧本用词 {d_cnt} 处 → 疑似一次性听错"
        elif g_cnt >= args.min_established:
            verdict = "established"
            reason = f"成品用词 {g_cnt} 处 → 成品固定叫法（改名/改写），不可按剧本改"
        else:
            verdict = "review"
            reason = f"成品 {g_cnt} 处 / 剧本 {d_cnt} 处，频次接近，需人工判断"

        out.append({
            "verdict": verdict,
            "fixed_in": fixed.get(f"{r['chain']}:{r['key']}", ""),
            "key": r["key"],
            "file": r["file"],
            "japanese": r["japanese"],
            "chinese": r["chinese"],
            "korean": r["korean"],
            "asr": r["asr"],
            "asr2": r["asr2"],
            "script_text": r["script_text"],
            "script_chapter": r["script_chapter"],
            "diff_game": g_txt,
            "diff_script": d_txt,
            "game_count": g_cnt,
            "script_count": d_cnt,
            "block_size": r["block_size"],
            "reason": reason,
        })

    order = {"suspect_asr": 0, "review": 1, "kana_variant": 2,
             "short_diff": 3, "established": 4}
    out.sort(key=lambda x: (order[x["verdict"]], -x["script_count"], x["key"]))

    OUT.mkdir(parents=True, exist_ok=True)
    with TARGET.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)

    counts = Counter(r["verdict"] for r in out)
    summary = {
        "source": str(SOURCE.relative_to(ROOT)),
        "category": args.category,
        "min_block": args.min_block,
        "min_established": args.min_established,
        "suspect_max": args.suspect_max,
        "rows": len(out),
        "verdicts": dict(counts),
        "already_fixed": sum(1 for r in out if r["fixed_in"]),
        "corpus_rows": len(corpus),
    }
    SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")

    print(f"rows={len(out)}  corpus={len(corpus)}  already_fixed={summary['already_fixed']}")
    for k, v in counts.most_common():
        print(f"  {k:13s} {v}")
    print(f"-> {TARGET.relative_to(ROOT)}")

    shown = 0
    for r in out:
        if args.show != "all" and r["verdict"] != args.show:
            continue
        if args.limit and shown >= args.limit:
            break
        shown += 1
        mark = f" [已改:{r['fixed_in']}]" if r["fixed_in"] else ""
        print(f"\n[{r['verdict']}] {r['key']}  game={r['game_count']} script={r['script_count']}{mark}")
        print(f"  听写稿 {r['japanese']}")
        print(f"  剧本   {r['script_text']}")
        print(f"  韩文   {r['korean']}")
        print(f"  中文   {r['chinese']}")
        print(f"  差异   {r['diff_game']} → {r['diff_script']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
