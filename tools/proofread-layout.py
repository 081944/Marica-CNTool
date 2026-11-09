#!/usr/bin/env python3
"""Read-only layout proofreader: one rule set per text pipeline.

The legacy ``validate-translation.py`` still assumes fixed slots and compares
control tags line by line.  The current build uses variable-length MAC operand
rebuilds plus a separate subtitle runtime, so that report is dominated by
false positives (271 ``overflow``, 398 control-tag items).  This scanner uses
the rules that actually match the shipped image:

* ``menu``    - SEN_DATA.DAT fixed slots: alignment spaces, tail padding,
                column anchors, runtime placeholders, control tags.
* ``dialogue``- FLD/MAC variable operands: renderer column budget, and
                sentence-group level quotes / control tags / line balance.
* ``subtitle``- voice runtime: page splitting by glyph advances, punctuation
                kinsoku, per-page duration, forbidden characters.

Nothing is edited.  Output goes to ``work/build/proofread/``.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

CATALOG = ROOT / "work/text/catalog/text-catalog.csv"
TRANSLATIONS = ROOT / "work/build/translations.csv"
WRITEBACK = ROOT / "work/build/text-writeback.csv"
GROUPS = ROOT / "analysis/translation-sentence-groups.csv"
VOICE_JSON = ROOT / "work/build/voice-subtitles.json"
ADVANCES = ROOT / "work/build/voice-subtitle-assets/shared-advances.bin"
PLAN = ROOT / "work/fonts/chinese/charset-plan.csv"
ORIGINAL_MAP = ROOT / "work/fonts/original/font-map.csv"

CTRL = re.compile(r"#[0-9]")
PLACEHOLDER = re.compile(r"(?<![Ａ-Ｚ０-９])[ＸＷＹＺＶＵＲ](?![Ａ-Ｚ０-９])|ＳＰ|ＨＰ|ＥＸ|ＥＮ|ＰＫ|ＴＰ|ＡＬ")
LINE_INITIAL = "，。！？、；：…”）》」』·"
TAIL_DANGLING = "的得地把被和与若虽因即还就都也很更最在是着了"
CLOSERS = "。？！…”》」』）"
OPENERS = "“《「『（"
SUBTITLE_MAX_WIDTH = 300
SUBTITLE_FPS = 60

FIELDS = ["scope", "key", "source", "unit", "issue", "severity", "detail",
          "original", "translation", "suggestion", "status"]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def char_width(ch: str) -> int:
    """Project byte budget: fullwidth = 2 B, ASCII = 1 B."""
    if ord(ch) < 0x80:
        return 1
    if unicodedata.east_asian_width(ch) in ("W", "F") or ord(ch) >= 0xFF00:
        return 2
    if ch in "·—…“”‘’《》※　":
        return 2
    return 1


def byte_len(text: str) -> int:
    return sum(char_width(c) for c in text)


def render_cols(text: str) -> int:
    """Display columns; ``#N`` is a palette control and draws no glyph."""
    return byte_len(CTRL.sub("", text))


def space_counts(text: str) -> tuple[int, int]:
    lead = 0
    for c in text:
        if c in "　 ":
            lead += char_width(c)
        else:
            break
    trail = 0
    for c in reversed(text):
        if c in "　 ":
            trail += char_width(c)
        else:
            break
    return lead, trail


def column_anchors(text: str) -> list[int]:
    """Start columns of runs of >=2 space columns (composite UI blocks)."""
    anchors, col, run, start = [], 0, 0, 0
    for ch in text:
        w = char_width(ch)
        if ch in "　 ":
            if run == 0:
                start = col
            run += w
        else:
            if run >= 2:
                anchors.append(start)
            run = 0
        col += w
    if run >= 2:
        anchors.append(start)
    return anchors


def add(rows: list, scope: str, key: str, source: str, unit: str, issue: str,
        severity: str, detail: str, original: str, translation: str,
        suggestion: str) -> None:
    rows.append(dict(scope=scope, key=key, source=source, unit=unit, issue=issue,
                     severity=severity, detail=detail, original=original,
                     translation=translation, suggestion=suggestion,
                     status="open"))


# --------------------------------------------------------------------------
# 1. Fixed UI / menu
# --------------------------------------------------------------------------

def scan_menu(catalog: dict, trans: dict, writeback: list) -> list[dict]:
    rows = []
    for wb in writeback:
        if wb["source"].startswith("FLD/"):
            continue
        key = wb["id"]
        original = catalog[key]["original"]
        text = trans.get(key, "")
        if not text:
            continue
        padded = int(wb["padded_bytes"] or 0)
        slot = int(wb["slot_bytes"])
        kind = wb["kind"]
        src = wb["source"]
        if padded >= 6:
            add(rows, "menu", key, src, kind, "tail_padding",
                "high" if padded >= 12 else "medium",
                f"尾部补 {padded} B（{padded // 2} 个全角空格）；槽位 {slot} B，译文 {byte_len(text)} B",
                original, text,
                "按中文实际列宽重新分配首尾空格，禁止把补白全留在尾部")
        ol, ot = space_counts(original)
        tl, tt = space_counts(text)
        if (ol, ot) != (tl, tt):
            add(rows, "menu", key, src, kind, "alignment_shift", "high",
                f"对齐空格变化：原文首/尾 {ol}/{ot} 列，译文 {tl}/{tt} 列",
                original, text, "恢复与原文同型的前导/尾随空格，或按新列宽重新居中")
        if ol > 0 and ot > 0 and (tl == 0 or tt == 0):
            add(rows, "menu", key, src, kind, "centered_label", "high",
                "原文是首尾空格对称的居中标签，译文失去一侧空格",
                original, text, "中文短词用等宽首尾空格重新居中")
        oa, ta = column_anchors(original), column_anchors(text)
        if len(oa) >= 3 and (len(oa) != len(ta) or
                             (ta and max(abs(a - b) for a, b in zip(oa, ta)) >= 8)):
            add(rows, "menu", key, src, kind, "column_anchor_shift", "high",
                f"复合块列锚点变化：原文 {oa[:8]}，译文 {ta[:8]}",
                original, text, "按原列锚点重排各字段，保持数值/状态列对齐")
        missing = [p for p in set(PLACEHOLDER.findall(original))
                   if p not in text]
        if missing:
            add(rows, "menu", key, src, kind, "placeholder_missing", "high",
                f"运行时占位符丢失：{','.join(sorted(missing))}",
                original, text, "原样保留占位符，只翻译其后的文字")
        if CTRL.findall(original) != CTRL.findall(text):
            add(rows, "menu", key, src, kind, "control_tag_mismatch", "high",
                f"控制符序列：原文 {CTRL.findall(original)} / 译文 {CTRL.findall(text)}",
                original, text, "恢复 #N 的序列、次数与顺序")
        if byte_len(text) > slot:
            add(rows, "menu", key, src, kind, "slot_overflow", "high",
                f"译文 {byte_len(text)} B > 槽位 {slot} B",
                original, text, "固定槽位不可变长，按压缩顺序缩短")
    return rows


# --------------------------------------------------------------------------
# 2. Variable dialogue
# --------------------------------------------------------------------------

def scan_dialogue(catalog: dict, trans: dict, groups: list, max_cols: int) -> list[dict]:
    rows = []
    for g in groups:
        ids = g["ids"].split("|")
        unit, src = g["unit_id"], g["source"]
        if not src.startswith("FLD/"):
            continue  # fixed UI is handled by scan_menu under slot rules
        texts = [trans.get(i, "") for i in ids]
        originals = [catalog[i]["original"] if i in catalog else "" for i in ids]
        if any(texts) and not all(texts):
            add(rows, "dialogue", "|".join(ids), src, unit, "partial_unit", "high",
                "单元内部分行无译文", " / ".join(originals), " / ".join(texts),
                "整单元同时补译或同时留空")
        widths = [render_cols(t) for t in texts if t]
        for i, text in zip(ids, texts):
            if not text:
                continue
            stripped = text.lstrip("　 ")
            if stripped and stripped[0] in LINE_INITIAL:
                add(rows, "dialogue", i, src, unit, "line_initial_punct", "high",
                    f"行首标点「{stripped[0]}」", catalog[i]["original"] if i in catalog else "",
                    text, "把标点移到上一行，或重新在分句边界分行")
            if render_cols(text) > max_cols:
                add(rows, "dialogue", i, src, unit, "line_too_wide", "high",
                    f"显示宽度 {render_cols(text)} 列 > 上限 {max_cols} 列",
                    catalog[i]["original"] if i in catalog else "", text,
                    "缩短本行或把内容挪到同单元其它行")
            if text.rstrip("　 ") != text and text.rstrip("　 ") and text[-1] in "　 ":
                add(rows, "dialogue", i, src, unit, "trailing_space", "medium",
                    "译文末尾有空格（对白为变长重建，不需要补白）",
                    catalog[i]["original"] if i in catalog else "", text, "删除尾随空格")
            if text.count("#1") != text.count("#0"):
                add(rows, "dialogue", i, src, unit, "emphasis_not_closed", "high",
                    f"#1×{text.count('#1')} / #0×{text.count('#0')}，强调对未在本行闭合",
                    catalog[i]["original"] if i in catalog else "", text,
                    "把 #1…#0 移回同一行并紧贴被强调词")
            if i != ids[-1]:
                last = text.rstrip("　 ")
                if last and last[-1] not in CLOSERS + "，、；：…":
                    tail = last
                    if tail[-1] in TAIL_DANGLING:
                        add(rows, "dialogue", i, src, unit, "dangling_tail", "medium",
                            f"行尾悬空虚词「{tail[-1]}」",
                            catalog[i]["original"] if i in catalog else "", text,
                            "断在中文词组/分句边界，不留在虚词后")
        if len(widths) > 1 and max(widths) - min(widths) >= 16:
            add(rows, "dialogue", "|".join(ids), src, unit, "line_imbalance", "medium",
                f"句群内行宽 {widths}，极差 {max(widths)-min(widths)} 列",
                " / ".join(originals), " / ".join(texts),
                "保持行数，把内容重新均分到各行")
        # A single un-punctuated narration line is a style choice, not a layout
        # defect.  Only multi-line spoken units must close on their last line.
        if len(ids) > 1 and "“" in "".join(texts) and texts and texts[-1]:
            last = texts[-1].rstrip("　 ")
            if last and last[-1] not in CLOSERS:
                add(rows, "dialogue", "|".join(ids), src, unit, "unit_no_closing", "medium",
                    f"对白单元末行未以句末标点收尾：「{last[-1]}」",
                    " / ".join(originals), " / ".join(texts),
                    "末行以 。？！…… 或 ” 收尾")
        joined_o = "".join(originals)
        joined_t = "".join(texts)
        if CTRL.findall(joined_o) != CTRL.findall(joined_t):
            add(rows, "dialogue", "|".join(ids), src, unit, "control_tag_mismatch", "high",
                f"单元内 #N 序列：原文 {CTRL.findall(joined_o)} / 译文 {CTRL.findall(joined_t)}",
                " / ".join(originals), " / ".join(texts),
                "按单元聚合恢复序列；允许在单元内换行，不允许增删或换序")
        if joined_t.count("“") != joined_t.count("”"):
            add(rows, "dialogue", "|".join(ids), src, unit, "quote_unbalanced", "high",
                f"单元内引号 “×{joined_t.count('“')} / ”×{joined_t.count('”')}",
                " / ".join(originals), " / ".join(texts),
                "只在首行开引号、末行闭引号，整单元成对")
    return rows


# --------------------------------------------------------------------------
# 3. Voice subtitles
# --------------------------------------------------------------------------

def load_slots() -> tuple[dict[str, int], bytes]:
    slots = {}
    for row in read_csv(PLAN):
        if row.get("char"):
            slots[row["char"]] = int(row["slot_index"])
    for row in read_csv(ORIGINAL_MAP):
        if row.get("char") and row["char"] not in slots:
            slots[row["char"]] = int(row["index"])
    if " " not in slots and "　" in slots:
        slots[" "] = slots["　"]
    return slots, ADVANCES.read_bytes()


def split_pages(text: str, slots: dict, advances: bytes) -> tuple[list[str], bool]:
    """Mirror build-voice-subtitle-assets.py, and flag character-level cuts."""
    def width(value: str) -> int:
        total = 0
        for c in value.replace("|", " ").replace("\n", " "):
            idx = slots.get(c)
            total += advances[idx] if idx is not None and idx < len(advances) else 16
        return total

    pages, current, hard = [], "", False
    for word in text.replace("　", " ").split(" "):
        candidate = word if not current else current + " " + word
        if current and width(candidate) > SUBTITLE_MAX_WIDTH:
            pages.append(current)
            current, candidate = "", word
        while candidate and width(candidate) > SUBTITLE_MAX_WIDTH:
            hard = True
            cut = len(candidate)
            while cut > 1 and width(candidate[:cut]) > SUBTITLE_MAX_WIDTH:
                cut -= 1
            pages.append(candidate[:cut])
            candidate = candidate[cut:]
        current = candidate
    if current:
        pages.append(current)
    return pages, hard


def scan_subtitle(data: dict, slots: dict, advances: bytes) -> list[dict]:
    rows = []
    for audio_id, voice in data["voices"].items():
        resource = voice.get("resource", "")
        for cue in voice.get("cues", []):
            key = f"{audio_id}:{cue['source_row_id']}"
            text = cue["text"]
            start, end = float(cue["start"]), float(cue["end"])
            if not text.strip():
                add(rows, "subtitle", key, resource, "", "empty_chinese", "high",
                    "中文列为空", "", "", "补译该段")
                continue
            if "|" in text or "\n" in text:
                add(rows, "subtitle", key, resource, "", "forbidden_separator", "medium",
                    "含 | 或换行，运行时会被替换成空格", "", text,
                    "改用中文标点断句，不要手工插分隔符")
            pages, hard = split_pages(text, slots, advances)
            total = max(1, sum(len(p) for p in pages))
            cursor = start
            page_times = []
            for page in pages:
                nxt = cursor + (end - start) * len(page) / total
                page_times.append((cursor, nxt))
                cursor = nxt
            if hard:
                add(rows, "subtitle", key, resource, "", "hard_page_cut", "high",
                    f"共 {len(pages)} 页，存在按字符硬切（中文无空格词边界）",
                    "", text, "手动加空格或改写，让分页落在分句边界")
            for n, page in enumerate(pages):
                body = page.strip()
                if body and body[0] in LINE_INITIAL:
                    add(rows, "subtitle", key, resource, f"p{n+1}", "page_initial_punct", "high",
                        f"第 {n+1} 页行首标点「{body[0]}」", "", body,
                        "避头处理：把标点并入上一页")
                    break
                if body and body[-1] in OPENERS:
                    add(rows, "subtitle", key, resource, f"p{n+1}", "page_trailing_opener", "high",
                        f"第 {n+1} 页以开引号/开括号收尾", "", body,
                        "避尾处理：把开符移到下一页")
                    break
            for n, (page, (a, b)) in enumerate(zip(pages, page_times)):
                if b - a < 1.0:
                    add(rows, "subtitle", key, resource, f"p{n+1}", "page_too_short", "medium",
                        f"第 {n+1} 页仅 {b-a:.2f}s（{len(page)} 字）", "", page,
                        "合并分页或人工调整时间段")
                    break
            if len(pages) > 1 and any(len(p) > 24 for p in pages):
                add(rows, "subtitle", key, resource, "", "dense_page", "low",
                    f"分页 {len(pages)} 页，最长页 {max(len(p) for p in pages)} 字",
                    "", text, "考虑拆成更短的句子再分页")
    return rows


# --------------------------------------------------------------------------

def write_report(rows: list[dict], out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    order = {"high": 0, "medium": 1, "low": 2}
    for scope, name in (("menu", "menu-layout.csv"),
                        ("dialogue", "dialogue-layout.csv"),
                        ("subtitle", "subtitle-layout.csv")):
        part = sorted((r for r in rows if r["scope"] == scope),
                      key=lambda r: (order[r["severity"]], r["issue"], r["key"]))
        with (out / name).open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(part)
    summary = dict(
        generated="2026-11-10",
        total=len(rows),
        by_scope=dict(Counter(r["scope"] for r in rows)),
        by_severity=dict(Counter(r["severity"] for r in rows)),
        by_issue=dict(Counter(r["issue"] for r in rows).most_common()),
        top_sources=dict(Counter(r["source"] for r in rows if r["source"]).most_common(12)),
        inputs={p.name: sha256(p) for p in
                (CATALOG, TRANSLATIONS, WRITEBACK, GROUPS, VOICE_JSON, ADVANCES)},
        rules=dict(dialogue_max_cols="configurable, default 40 (20 fullwidth chars)",
                   subtitle_max_width=SUBTITLE_MAX_WIDTH,
                   control_tags="menu: per line; dialogue: aggregated per sentence group",
                   read_only=True),
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "work/build/proofread")
    ap.add_argument("--max-cols", type=int, default=40,
                    help="dialogue renderer column budget (default 40 = 20 fullwidth chars)")
    ap.add_argument("--scope", choices=["all", "menu", "dialogue", "subtitle"],
                    default="all")
    args = ap.parse_args()

    catalog = {r["id"]: r for r in read_csv(CATALOG)}
    trans = {r["id"]: r["translation"] for r in read_csv(TRANSLATIONS)}
    writeback = read_csv(WRITEBACK)
    groups = read_csv(GROUPS)
    rows = []
    if args.scope in ("all", "menu"):
        rows += scan_menu(catalog, trans, writeback)
    if args.scope in ("all", "dialogue"):
        rows += scan_dialogue(catalog, trans, groups, args.max_cols)
    if args.scope in ("all", "subtitle"):
        data = json.loads(VOICE_JSON.read_text(encoding="utf-8"))
        slots, advances = load_slots()
        rows += scan_subtitle(data, slots, advances)
    summary = write_report(rows, args.out_dir.resolve())
    print(json.dumps({k: summary[k] for k in
                      ("total", "by_scope", "by_severity", "by_issue")},
                     ensure_ascii=False, indent=2))
    print(f"Reports: {args.out_dir.resolve()}")


if __name__ == "__main__":
    main()
