"""Independent Japanese ASR -> voice-text proofreading workbench.

Two stages, both read-only with respect to the translation worksheets:

  transcribe  run a local CTranslate2 Whisper model over exported WAVs and
              save timestamped machine drafts under work/asr/drafts/<run>/
  compare     align those drafts to the voice worksheets, score the agreement
              with ``japanese_asr_original``, and emit auditable review queues
              under work/asr/proofread/

Two transcription modes:

  --mode whole  one plain transcription of the whole WAV (fast, ~17x realtime).
                Segment boundaries drift relative to the worksheet cue grid,
                so this is a *triage* signal, not cue-level evidence.
  --mode cue    one transcription per worksheet cue window using
                ``clip_timestamps`` (BatchedInferencePipeline).  Every ASR
                string is scope-locked to exactly one cue, so it can be
                compared with ``japanese_asr_original`` directly, with no
                boundary drift.  This is the evidence mode.

Nothing here edits ``work/translation/voice/*.txt``.  A machine draft is a
*third opinion*, not ground truth: the decision chain stays
WAV audio + upstream 고침.tsv / Korean reference + ROM Japanese -> human.

Kotoba-Whisper v2.0 is a distilled model (full large-v3 encoder, 2-layer
decoder) whose config.json still carries large-v3 alignment heads.  Asking
faster-whisper for word_timestamps=True indexes non-existent decoder layers
and segfaults the process, so this tool always uses word_timestamps=False.

Cue windows must be clamped to the real WAV duration: the corpus contains
at least one cue whose end exceeds its WAV, which makes the batched pipeline
compute a negative ``duration - duration_after_vad`` and assert.

Typical use (from the project-local ASR venv)::

  work/asr/venv/Scripts/python.exe tools/asr-proofread.py transcribe \
      --run triage --model kotoba --scope all --mode whole
  work/asr/venv/Scripts/python.exe tools/asr-proofread.py transcribe \
      --run kotoba-cues --model kotoba --scope flagged --mode cue
  work/asr/venv/Scripts/python.exe tools/asr-proofread.py transcribe \
      --run largev3-cues --model large-v3 --scope flagged --mode cue
  work/asr/venv/Scripts/python.exe tools/asr-proofread.py compare \
      --runs kotoba-cues,largev3-cues
"""
from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import importlib.metadata
import json
import os
import sys
import time
import unicodedata
import wave
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "work/audio/manifest.csv"
VOICE = ROOT / "work/translation/voice"
GLOSSARY = ROOT / "work/translation/专用名词表.txt"
MODELS = ROOT / "work/asr/models"
DRAFTS = ROOT / "work/asr/drafts"
OUT = ROOT / "work/asr/proofread"
VENV_SITE = ROOT / "work/asr/venv/Lib/site-packages"

MODEL_ALIASES = {
    "kotoba": "kotoba-whisper-v2.0-faster",
    "large-v3": "faster-whisper-large-v3",
}

# Glossary categories whose Chinese name is a stable, checkable proper noun.
NAME_CATEGORIES = {"人物", "地名", "作品·组织", "技能", "术语"}

# Whisper's encoder accepts at most 30 s of mel features per window.
MAX_CLIP_SECONDS = 29.9


def add_cuda_dll_dirs() -> None:
    """Expose the pip-installed CUDA 12 / cuDNN 9 DLLs on Windows."""
    if os.name != "nt":
        return
    for sub in ("nvidia/cublas/bin", "nvidia/cudnn/bin", "nvidia/cuda_nvrtc/bin"):
        d = VENV_SITE / sub
        if d.exists():
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]


def resolve_model(name: str) -> Path:
    leaf = MODEL_ALIASES.get(name, name)
    p = Path(leaf)
    if p.is_absolute() or p.exists():
        return p.resolve()
    return (MODELS / leaf).resolve()


def wav_index() -> dict[str, Path]:
    with MANIFEST.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    out = {}
    for r in rows:
        p = ROOT / "work/audio" / r["wav_path"]
        if p.is_file():
            out[r["audio_id"]] = p
    return out


def voice_rows(audio_id: str) -> list[dict]:
    p = VOICE / f"{audio_id}.txt"
    if not p.is_file():
        return []
    with p.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def flagged_ids() -> list[str]:
    ids = []
    for p in sorted(VOICE.glob("*.txt")):
        rows = voice_rows(p.stem)
        if any(r["upstream_correction_note"].strip()
               or r["timing_review_required"].strip().lower() == "true"
               for r in rows):
            ids.append(p.stem)
    return ids


def worksheet_ids() -> list[str]:
    return [p.stem for p in sorted(VOICE.glob("*.txt"))]


PILOT_IDS = ["FLD_M00_PCM0101", "FLD_M00_PCM0104", "FLD_M00_PCM0106",
             "FLD_M00_PCM0108", "FLD_M00_PCM0603", "FLD_M01_PCM1210",
             "FLD_M08_PCM5610"]


def select_ids(args, index: dict[str, Path]) -> list[str]:
    if args.ids:
        wanted = list(args.ids)
    elif args.ids_file:
        wanted = [l.strip() for l in args.ids_file.read_text(encoding="utf-8-sig").splitlines()
                  if l.strip() and not l.startswith("#")]
    elif args.scope == "flagged":
        wanted = flagged_ids()
    elif args.scope == "all":
        wanted = worksheet_ids()
    else:  # pilot
        wanted = list(PILOT_IDS)
    ids = [i for i in wanted if i in index]
    missing = [i for i in wanted if i not in index]
    if missing:
        print(f"warning: {len(missing)} audio ids have no WAV: {missing[:5]}", flush=True)
    if args.limit:
        ids = ids[:args.limit]
    return ids


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as fh:
        return fh.getnframes() / fh.getframerate()


def prompt_text(args) -> str:
    if args.prompt_file:
        return args.prompt_file.read_text(encoding="utf-8-sig").strip()
    return args.prompt or ""


def build_clips(rows: list[dict], duration: float,
                only: set[str] | None = None) -> tuple[list[dict], dict[str, str]]:
    """Return (clip windows, per-row notes).

    Each clip is a dict with start/end in seconds plus ``row`` = source_row_id
    and ``row_index``.  Windows are clamped to the real WAV duration; a cue
    longer than Whisper's 30 s window is split into consecutive sub-clips.
    ``only`` optionally restricts transcription to a set of source_row_ids,
    which makes a targeted second-model cross-check cheap.
    """
    clips: list[dict] = []
    notes: dict[str, str] = {}
    prev_end = 0.0
    for i, r in enumerate(rows):
        rid = r["source_row_id"]
        if only is not None and rid not in only:
            continue
        try:
            start, end = float(r["start"]), float(r["end"])
        except (ValueError, KeyError):
            notes[rid] = "invalid cue timestamps"
            continue
        raw_end = end
        start = max(0.0, min(start, duration))
        end = max(0.0, min(end, duration))
        if raw_end > duration + 0.05:
            notes[rid] = f"cue end {raw_end:.2f}s exceeds WAV {duration:.2f}s; clamped"
        if start < prev_end - 1e-6:  # overlapping cue windows: push forward
            start = prev_end
        if end <= start + 0.02:
            notes.setdefault(rid, "empty / out-of-range cue window; skipped")
            continue
        parts = []
        s = start
        while s < end - 0.02:
            e = min(end, s + MAX_CLIP_SECONDS)
            parts.append((s, e))
            s = e
        if len(parts) > 1:
            notes.setdefault(rid, f"cue longer than 30s; split into {len(parts)} clips")
        for a, b in parts:
            clips.append({"start": a, "end": b, "row": rid, "row_index": i})
        prev_end = end
    return clips, notes


def cmd_transcribe(args) -> int:
    add_cuda_dll_dirs()
    from faster_whisper import WhisperModel, BatchedInferencePipeline

    model_path = resolve_model(args.model)
    if not model_path.is_dir():
        raise SystemExit(f"model directory missing: {model_path}; run fetch-asr-model.py first")
    index = wav_index()
    ids = select_ids(args, index)
    if not ids:
        raise SystemExit("no audio selected")

    cue_filter: dict[str, set[str]] = {}
    if args.cue_filter:
        with args.cue_filter.open(encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                cue_filter.setdefault(r["audio_id"].strip(), set()).add(
                    r["source_row_id"].strip())
        ids = [i for i in ids if i in cue_filter]
        print(f"cue filter: {sum(len(v) for v in cue_filter.values())} cues "
              f"in {len(ids)} audio files", flush=True)

    dest = DRAFTS / args.run
    dest.mkdir(parents=True, exist_ok=True)
    prompt = prompt_text(args)
    print(f"run={args.run} model={model_path.name} mode={args.mode} device={args.device} "
          f"compute={args.compute_type} files={len(ids)}", flush=True)
    t0 = time.monotonic()
    model = WhisperModel(str(model_path), device=args.device,
                         compute_type=args.compute_type, cpu_threads=args.threads)
    batched = BatchedInferencePipeline(model) if args.mode == "cue" else None
    print(f"model loaded in {time.monotonic()-t0:.1f}s", flush=True)

    meta = {
        "run": args.run,
        "model": str(model_path),
        "model_name": model_path.name,
        "mode": args.mode,
        "device": args.device,
        "compute_type": args.compute_type,
        "beam_size": args.beam_size,
        "batch_size": args.batch_size if args.mode == "cue" else None,
        "chunk_length": args.chunk_length,
        "condition_on_previous_text": False,
        "word_timestamps": False,
        "initial_prompt": prompt,
        "backend": "faster-whisper",
        "backend_version": importlib.metadata.version("faster-whisper"),
        "ctranslate2_version": importlib.metadata.version("ctranslate2"),
        "selected_files": len(ids),
        "cue_filter_file": str(args.cue_filter) if args.cue_filter else None,
        "cue_filter_rows": sum(len(v) for v in cue_filter.values()) if cue_filter else None,
    }
    (dest / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
    done = skipped = failed = 0
    audio_seconds = 0.0
    cue_count = 0
    for n, audio_id in enumerate(ids, 1):
        target = dest / f"{audio_id}.json"
        if target.exists() and not args.overwrite:
            skipped += 1
            continue
        wav = index[audio_id]
        try:
            dur = wav_duration(wav)
            started = time.monotonic()
            report = {
                "audio_id": audio_id,
                "wav": str(wav.relative_to(ROOT).as_posix()),
                "wav_sha256": hashlib.sha256(wav.read_bytes()).hexdigest(),
                "wav_duration_seconds": dur,
                "run": args.run,
                "mode": args.mode,
                "elapsed_seconds": None,
                "status": "machine_draft_unreviewed",
            }
            if args.mode == "cue":
                rows = voice_rows(audio_id)
                only = cue_filter.get(audio_id) if cue_filter else None
                clips, notes = build_clips(rows, dur, only=only)
                plain = [{"start": c["start"], "end": c["end"]} for c in clips]
                segs = []
                if plain:
                    kw = dict(language="ja", task="transcribe", beam_size=args.beam_size,
                              condition_on_previous_text=False, word_timestamps=False,
                              temperature=0.0, vad_filter=False, without_timestamps=True,
                              clip_timestamps=plain, batch_size=args.batch_size)
                    if prompt:
                        kw["initial_prompt"] = prompt
                    out_segments, info = batched.transcribe(str(wav), **kw)
                    segs = [{"start": s.start, "end": s.end, "text": s.text}
                            for s in out_segments]
                # Batched pipeline emits exactly one segment per clip, in order.
                by_row: dict[str, list[tuple[float, str]]] = defaultdict(list)
                if len(segs) == len(clips):
                    pairs = zip(clips, segs)
                else:  # defensive: match by window instead of position
                    used = set()
                    pairs = []
                    for c in clips:
                        best_j, best = None, -1.0
                        for j, s in enumerate(segs):
                            if j in used:
                                continue
                            ov = min(c["end"], s["end"]) - max(c["start"], s["start"])
                            if ov > best:
                                best_j, best = j, ov
                        if best_j is not None:
                            used.add(best_j)
                            pairs.append((c, segs[best_j]))
                for c, s in pairs:
                    by_row[c["row"]].append((c["start"], s["text"]))
                cues = []
                for i, r in enumerate(rows):
                    rid = r["source_row_id"]
                    pieces = sorted(by_row.get(rid, []))
                    cues.append({
                        "source_row_id": rid,
                        "start": r["start"],
                        "end": r["end"],
                        "asr_text": "".join(t for _, t in pieces).strip(),
                        "clip_count": len(pieces),
                        "window_note": notes.get(rid, ""),
                    })
                report["cues"] = cues
                report["segments"] = segs
                report["language"] = "ja"
                report["language_probability"] = 1.0
                # With --cue-filter, `cues` still lists every worksheet row of
                # the touched file (unselected rows keep an empty asr_text).
                # Count only rows that actually had a transcribed window, so the
                # progress log does not overstate how many cues were processed.
                cue_count += len({c["row"] for c in clips})
            else:
                kw = dict(language="ja", task="transcribe", beam_size=args.beam_size,
                          condition_on_previous_text=False, word_timestamps=False,
                          vad_filter=args.vad, temperature=0.0)
                if args.chunk_length:
                    kw["chunk_length"] = args.chunk_length
                if prompt:
                    kw["initial_prompt"] = prompt
                segments, info = model.transcribe(str(wav), **kw)
                segs = [{"start": s.start, "end": s.end, "text": s.text} for s in segments]
                report["segments"] = segs
                report["language"] = info.language
                report["language_probability"] = info.language_probability
            report["elapsed_seconds"] = time.monotonic() - started
            target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
            done += 1
            audio_seconds += dur
        except Exception as exc:  # keep the batch alive, report at the end
            failed += 1
            print(f"  FAIL {audio_id}: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        if n % 25 == 0 or n == len(ids):
            el = time.monotonic() - t0
            print(f"  {n}/{len(ids)} done={done} skipped={skipped} failed={failed} "
                  f"audio={audio_seconds:.0f}s asr_cues={cue_count} wall={el:.0f}s "
                  f"speed={audio_seconds/max(el,1):.1f}x", flush=True)
    meta.update({"completed_files": done, "skipped_files": skipped,
                 "failed_files": failed, "audio_seconds": audio_seconds,
                 "wall_seconds": time.monotonic() - t0})
    (dest / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
    print(f"OK: {done} drafts in {dest}; {skipped} skipped, {failed} failed", flush=True)
    return 1 if failed else 0


def norm(text: str) -> str:
    """Strip punctuation/space and normalise width for Japanese comparisons."""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(ch for ch in text
                   if not ch.isspace() and not unicodedata.category(ch).startswith("P"))


def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return round(difflib.SequenceMatcher(None, a, b).ratio(), 3)


def assign_segments(rows: list[dict], segments: list[dict]) -> dict[int, str]:
    """Whole-WAV fallback: assign each ASR segment to the cue it overlaps most."""
    cues = []
    for i, r in enumerate(rows):
        try:
            cues.append((i, float(r["start"]), float(r["end"])))
        except (ValueError, KeyError):
            continue
    texts: dict[int, list[tuple[float, str]]] = defaultdict(list)
    for s in segments:
        try:
            a, b = float(s["start"]), float(s["end"])
        except (ValueError, KeyError, TypeError):
            continue
        best_i, best = None, 0.0
        for i, cs, ce in cues:
            ov = max(0.0, min(b, ce) - max(a, cs))
            if ov > best:
                best_i, best = i, ov
        if best_i is not None and s.get("text", "").strip():
            texts[best_i].append((a, s["text"].strip()))
    return {i: "".join(t for _, t in sorted(v)) for i, v in texts.items()}


def cue_texts(draft: dict, rows: list[dict]) -> dict[int, str]:
    """Return cue-index -> ASR text for either draft mode."""
    if draft.get("mode") == "cue" or "cues" in draft:
        by_id = {c["source_row_id"]: c.get("asr_text", "")
                 for c in draft.get("cues", [])}
        return {i: by_id.get(r["source_row_id"], "") for i, r in enumerate(rows)}
    return assign_segments(rows, draft.get("segments", []))


def load_glossary() -> list[tuple[str, str]]:
    out = []
    for line in GLOSSARY.read_text(encoding="utf-8-sig").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 3:
            continue
        jp, cn, cat = parts[0], parts[1], parts[2]
        if cat not in NAME_CATEGORIES or len(jp) < 3 or "（语境译）" in cn:
            continue
        if "/" in cn or "／" in cn:
            continue
        out.append((jp, cn))
    return out


REVIEW_AUDIO = ROOT / "work/asr/review-audio"


def cmd_shortlist(args) -> int:
    """Turn a comparison into a targeted cross-check / listening queue.

    Raw low similarity is dominated by one-syllable interjections, so the
    shortlist is content-aware instead: long-cue divergence, upstream
    corrections that still disagree, and proper nouns heard in ASR that the
    worksheet Japanese does not contain (a classic ASR mishearing that can
    produce an invented name in Chinese).
    """
    with (OUT / "asr-comparison.csv").open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    runs = [k[4:] for k in rows[0] if k.startswith("asr_")] if rows else []
    glossary = load_glossary()
    out = []
    for r in rows:
        jp = norm(r["japanese_asr_original"])
        asr_all = "".join(r.get(f"asr_{run}", "") for run in runs)
        asr = norm(asr_all)
        sim = float(r["best_similarity"])
        heard = [(t, c) for t, c in glossary if norm(t) in asr]
        new_names = [f"{t}→{c}" for t, c in heard if norm(t) not in jp]
        missing_cn = [c for t, c in heard if c and c not in r["chinese"]]
        reasons = []
        if len(jp) >= 8 and len(asr) >= 8 and sim < args.long_sim:
            reasons.append("long-cue divergence")
        if r["upstream_correction_note"] and sim < args.upstream_sim:
            reasons.append("upstream correction still disagrees")
        if new_names:
            reasons.append("name heard only in ASR: " + ", ".join(new_names))
        if missing_cn:
            reasons.append("name missing in Chinese: " + ", ".join(missing_cn))
        if reasons:
            out.append({
                "audio_id": r["audio_id"], "source_row_id": r["source_row_id"],
                "best_similarity": r["best_similarity"],
                "reason": "; ".join(reasons),
                "japanese_asr_original": r["japanese_asr_original"],
                "korean_reference": r["korean_reference"],
                "chinese": r["chinese"],
                **{f"asr_{run}": r.get(f"asr_{run}", "") for run in runs},
            })
    out.sort(key=lambda r: (float(r["best_similarity"]), r["audio_id"], r["source_row_id"]))
    with (OUT / "shortlist.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["audio_id", "source_row_id"],
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    cols = ["audio_id", "source_row_id", "best_similarity", "reason",
            "japanese_asr_original", "korean_reference", "chinese"] + [f"asr_{x}" for x in runs]
    with (OUT / "shortlist-review.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(out)
    print(f"shortlist: {len(out)} cues in {len({r['audio_id'] for r in out})} files", flush=True)
    return 0


def cmd_clips(args) -> int:
    """Export exact cue WAV snippets for human listening review."""
    with args.cue_filter.open(encoding="utf-8-sig", newline="") as fh:
        wanted = list(csv.DictReader(fh))
    index = wav_index()
    REVIEW_AUDIO.mkdir(parents=True, exist_ok=True)
    written = []
    for item in wanted:
        aid, rid = item["audio_id"].strip(), item["source_row_id"].strip()
        wav = index.get(aid)
        if wav is None:
            print(f"  no WAV for {aid}", flush=True)
            continue
        row = next((r for r in voice_rows(aid) if r["source_row_id"] == rid), None)
        if row is None:
            print(f"  no cue {aid}:{rid}", flush=True)
            continue
        try:
            a, b = float(row["start"]), float(row["end"])
        except ValueError:
            continue
        with wave.open(str(wav), "rb") as src:
            rate, width, channels = src.getframerate(), src.getsampwidth(), src.getnchannels()
            total = src.getnframes()
            s = max(0, int((a - args.pad) * rate))
            e = min(total, int((b + args.pad) * rate))
            src.setpos(s)
            frames = src.readframes(e - s)
        out = REVIEW_AUDIO / f"{aid}__{rid}.wav"
        with wave.open(str(out), "wb") as dst:
            dst.setnchannels(channels)
            dst.setsampwidth(width)
            dst.setframerate(rate)
            dst.writeframes(frames)
        written.append({"audio_id": aid, "source_row_id": rid,
                        "clip": str(out.relative_to(ROOT).as_posix()),
                        "cue_start": row["start"], "cue_end": row["end"],
                        "clip_start": round(s / rate, 3), "clip_end": round(e / rate, 3),
                        "japanese_asr_original": row["japanese_asr_original"],
                        "korean_reference": row["korean_reference"],
                        "chinese": row["chinese"]})
    with (REVIEW_AUDIO / "index.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["audio_id", "source_row_id", "clip",
                                           "cue_start", "cue_end", "clip_start", "clip_end",
                                           "japanese_asr_original", "korean_reference",
                                           "chinese"])
        w.writeheader()
        w.writerows(written)
    print(f"OK: {len(written)} review clips in {REVIEW_AUDIO}", flush=True)
    return 0


def cmd_compare(args) -> int:
    runs = [r.strip() for r in args.runs.split(",") if r.strip()]
    OUT.mkdir(parents=True, exist_ok=True)
    drafts: dict[str, dict[str, dict]] = {}
    metas = {}
    for run in runs:
        d = DRAFTS / run
        if not (d / "run.json").exists():
            raise SystemExit(f"no run.json for {run}; run transcribe first")
        metas[run] = json.loads((d / "run.json").read_text(encoding="utf-8"))
        drafts[run] = {p.stem: json.loads(p.read_text(encoding="utf-8"))
                       for p in d.glob("*.json") if p.name != "run.json"}
        print(f"run {run}: {len(drafts[run])} drafts, model={metas[run]['model_name']}, "
              f"mode={metas[run].get('mode', 'whole')}")

    ids = sorted(set().union(*(set(d) for d in drafts.values())))
    glossary = load_glossary()
    comparison: list[dict] = []
    timing: list[dict] = []
    triage: list[dict] = []
    verdicts: Counter = Counter()
    priorities: Counter = Counter()
    name_flags = 0

    for audio_id in ids:
        rows = voice_rows(audio_id)
        if not rows:
            continue
        wav_dur = None
        for run in runs:
            if audio_id in drafts[run]:
                wav_dur = drafts[run][audio_id].get("wav_duration_seconds")
                break
        assigned = {run: cue_texts(drafts[run][audio_id], rows)
                    for run in runs if audio_id in drafts[run]}
        file_jp, file_asr = [], []
        for i, r in enumerate(rows):
            start_s, end_s = r["start"], r["end"]
            try:
                start, end = float(start_s), float(end_s)
            except ValueError:
                continue
            jp = r["japanese_asr_original"]
            cn = r["chinese"]
            upstream = r["upstream_correction_note"].strip()
            timing_flag = r["timing_review_required"].strip().lower() == "true"
            texts = {run: assigned.get(run, {}).get(i, "") for run in runs}
            sims = {run: similarity(jp, texts[run]) if texts[run] else 0.0 for run in runs}
            covered = any(texts[run] for run in runs)
            best = max(sims.values()) if sims else 0.0
            if not covered:
                verdict = "uncovered"
            elif best >= args.agree:
                verdict = "agree"
            elif best >= args.partial:
                verdict = "partial"
            else:
                verdict = "differ"
            verdicts[verdict] += 1
            norms = {norm(t) for t in texts.values() if t}
            # Cross-run agreement only counts when every run actually covered
            # the cue (a cue-filtered run leaves other cues empty).
            cross = bool(norms) and all(texts[run] for run in runs) and len(norms) <= 1
            file_jp.append(norm(jp))
            if texts:
                file_asr.append(norm(max(texts.values(), key=lambda t: len(norm(t)))))

            detected = {cn_name for jp_name, cn_name in glossary
                        if jp_name in "".join(texts.values())}
            missing_names = sorted(n for n in detected if n and n not in cn)
            if missing_names:
                name_flags += 1

            anomaly = ""
            if wav_dur is not None:
                if end > wav_dur + 0.05:
                    anomaly = f"cue end {end:.2f}s exceeds WAV {wav_dur:.2f}s"
                elif start > wav_dur:
                    anomaly = f"cue start {start:.2f}s beyond WAV {wav_dur:.2f}s"
            if anomaly or timing_flag:
                timing.append({"audio_id": audio_id, "source_row_id": r["source_row_id"],
                               "start": start_s, "end": end_s,
                               "wav_duration_seconds": wav_dur,
                               "timing_review_required": timing_flag,
                               "issue": anomaly or "upstream timing flag",
                               "japanese_asr_original": jp, "chinese": cn})

            if upstream and verdict != "agree":
                priority, reason = 1, "upstream ASR correction needs independent confirmation"
            elif verdict == "differ" and cross and len(runs) > 1:
                priority, reason = 2, "all ASR runs agree with each other but not with the worksheet"
            elif verdict == "differ":
                priority, reason = 3, "ASR disagrees with the worksheet Japanese"
            elif anomaly or timing_flag:
                priority, reason = 4, "timing anomaly / upstream timing flag"
            elif verdict == "uncovered":
                priority, reason = 4, "no ASR segment covers this cue"
            elif verdict == "partial":
                priority, reason = 5, "partial wording difference"
            elif missing_names:
                priority, reason = 6, "glossary name not reflected in Chinese (advisory)"
            else:
                priority, reason = 9, ""
            if priority < 9:
                priorities[priority] += 1

            rec = {
                "audio_id": audio_id,
                "source_row_id": r["source_row_id"],
                "start": start_s, "end": end_s,
                "wav_duration_seconds": wav_dur,
                "japanese_asr_original": jp,
                "korean_reference": r["korean_reference"],
                "chinese": cn,
                "upstream_correction_note": upstream,
                "timing_review_required": timing_flag,
                "best_similarity": best,
                "verdict": verdict,
                "cross_run_agreement": cross,
                "glossary_names_detected": "|".join(sorted(detected)),
                "glossary_names_missing_in_chinese": "|".join(missing_names),
                "timing_issue": anomaly,
                "priority": priority,
                "review_reason": reason,
                "context_prev_japanese": rows[i - 1]["japanese_asr_original"] if i > 0 else "",
                "context_next_japanese": rows[i + 1]["japanese_asr_original"] if i + 1 < len(rows) else "",
            }
            for run in runs:
                rec[f"asr_{run}"] = texts[run]
                rec[f"sim_{run}"] = sims[run]
            comparison.append(rec)

        triage.append({
            "audio_id": audio_id,
            "cues": len(rows),
            "wav_duration_seconds": wav_dur,
            "worksheet_japanese_norm": "".join(file_jp),
            "asr_norm": "".join(file_asr),
            "file_similarity": similarity("".join(file_jp), "".join(file_asr)),
        })

    cols = ["audio_id", "source_row_id", "start", "end", "wav_duration_seconds",
            "japanese_asr_original", "korean_reference", "chinese",
            "upstream_correction_note", "timing_review_required",
            "best_similarity", "verdict", "cross_run_agreement",
            "glossary_names_detected", "glossary_names_missing_in_chinese",
            "timing_issue", "priority", "review_reason",
            "context_prev_japanese", "context_next_japanese"]
    for run in runs:
        cols += [f"asr_{run}", f"sim_{run}"]

    def write_csv(name: str, data: list[dict], columns: list[str]) -> None:
        with (OUT / name).open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
            w.writeheader()
            w.writerows(data)

    write_csv("asr-comparison.csv", comparison, cols)
    candidates = [r for r in comparison if r["priority"] < 9]
    candidates.sort(key=lambda r: (r["priority"], r["best_similarity"],
                                   r["audio_id"], r["source_row_id"]))
    write_csv("review-candidates.csv", candidates, cols)
    tcols = ["audio_id", "source_row_id", "start", "end", "wav_duration_seconds",
             "timing_review_required", "issue", "japanese_asr_original", "chinese"]
    write_csv("timing-anomalies.csv", timing, tcols)
    triage.sort(key=lambda r: r["file_similarity"])
    write_csv("file-triage.csv", triage,
              ["audio_id", "cues", "wav_duration_seconds", "file_similarity",
               "worksheet_japanese_norm", "asr_norm"])

    summary = {
        "runs": {r: {"model_name": metas[r]["model_name"],
                     "mode": metas[r].get("mode", "whole"),
                     "beam_size": metas[r]["beam_size"],
                     "device": metas[r]["device"]} for r in runs},
        "audio_files_compared": len(ids),
        "worksheet_cues_compared": len(comparison),
        "verdicts": dict(verdicts),
        "review_priorities": {str(k): v for k, v in sorted(priorities.items())},
        "review_candidates": len(candidates),
        "glossary_name_advisories": name_flags,
        "timing_rows": len(timing),
        "agree_threshold": args.agree,
        "partial_threshold": args.partial,
        "note": "Machine ASR is an independent third opinion. Review candidates "
                "are not automatic corrections; decide with WAV + upstream "
                "고침.tsv / Korean reference + ROM Japanese before editing Chinese.",
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    print(f"cues={len(comparison)} verdicts={dict(verdicts)} "
          f"candidates={len(candidates)} timing={len(timing)}", flush=True)
    print(f"wrote asr-comparison.csv, review-candidates.csv, "
          f"timing-anomalies.csv, file-triage.csv, summary.json", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    t = sub.add_parser("transcribe")
    t.add_argument("--run", required=True, help="draft set name, e.g. kotoba / largev3")
    t.add_argument("--model", default="kotoba",
                   help="kotoba | large-v3 | local path | HF repo id")
    t.add_argument("--mode", choices=("whole", "cue"), default="whole",
                   help="whole = fast triage; cue = scope-locked per-cue evidence")
    t.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    t.add_argument("--compute-type", default="float16",
                   help="float16 / int8_float16 (cuda) or int8 (cpu)")
    t.add_argument("--threads", type=int, default=8)
    t.add_argument("--beam-size", type=int, default=5)
    t.add_argument("--batch-size", type=int, default=16,
                   help="cue-mode batch size; 16 fits an 8 GiB RTX 2070")
    t.add_argument("--chunk-length", type=int, default=0,
                   help="whole-mode only; 0 = native 30s window")
    t.add_argument("--vad", action="store_true", help="whole-mode only")
    t.add_argument("--scope", choices=("pilot", "flagged", "all"), default="pilot")
    t.add_argument("--ids", nargs="*", default=[])
    t.add_argument("--ids-file", type=Path, default=None)
    t.add_argument("--cue-filter", type=Path, default=None,
                   help="cue-mode CSV with audio_id,source_row_id; transcribe only these cues")
    t.add_argument("--limit", type=int, default=0)
    t.add_argument("--prompt", default="")
    t.add_argument("--prompt-file", type=Path, default=None)
    t.add_argument("--overwrite", action="store_true")

    c = sub.add_parser("compare")
    c.add_argument("--runs", required=True, help="comma-separated draft set names")
    c.add_argument("--agree", type=float, default=0.80)
    c.add_argument("--partial", type=float, default=0.45)

    k = sub.add_parser("clips", help="export exact cue WAV snippets for listening review")
    k.add_argument("--cue-filter", type=Path, required=True,
                   help="CSV with audio_id,source_row_id")
    k.add_argument("--pad", type=float, default=0.35,
                   help="seconds of context before/after each cue")

    s = sub.add_parser("shortlist", help="build a content-aware cross-check queue")
    s.add_argument("--long-sim", type=float, default=0.60)
    s.add_argument("--upstream-sim", type=float, default=0.70)

    args = ap.parse_args()
    return {"transcribe": cmd_transcribe, "compare": cmd_compare,
            "clips": cmd_clips, "shortlist": cmd_shortlist}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
