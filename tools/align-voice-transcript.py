"""Align an existing Japanese TXT transcript to a short WAV using CTranslate2.

No fresh transcription, no PyTorch dependency. This pinned faster-whisper
backend prototype deliberately rejects clips longer than 30 seconds; use a
long-form aligner (e.g. Stable-ts) instead of silently truncating longer audio.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("asr_export", Path(__file__).with_name("transcribe-voice-audio.py"))
asr_export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(asr_export)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("audio", type=Path)
    ap.add_argument("transcript", type=Path, help="UTF-8 Japanese original text, not Chinese translation")
    ap.add_argument("--model", default="base")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--output", type=Path, default=ROOT / "work/audio/aligned")
    ap.add_argument("--model-cache", type=Path,
                    default=Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache"))) / "Marica-CNTool-ASR/models")
    args = ap.parse_args()
    if importlib.metadata.version("faster-whisper") != "1.2.1":
        raise SystemExit("Alignment backend is pinned to faster-whisper 1.2.1; revalidate before changing")
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio, pad_or_trim
    from faster_whisper.tokenizer import Tokenizer
    audio = decode_audio(str(args.audio), sampling_rate=16000)
    duration = len(audio) / 16000
    if duration > 30:
        raise SystemExit(f"Clip is {duration:.3f}s; short-clip aligner is limited to 30s. No audio was truncated.")
    text = args.transcript.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise SystemExit("Empty Japanese transcript")
    base = args.output / args.audio.stem
    for suffix in (".json", ".srt"):
        if base.with_suffix(suffix).exists():
            raise SystemExit("Alignment output exists; choose another --output folder")
    started = time.monotonic()
    print("Loading alignment model; the provided text will not be re-transcribed", flush=True)
    model = WhisperModel(args.model, device="cpu", compute_type="int8", cpu_threads=4,
                         download_root=str(args.model_cache), local_files_only=args.offline)
    tokenizer = Tokenizer(model.hf_tokenizer, model.model.is_multilingual, task="transcribe", language="ja")
    tokens = tokenizer.encode(text)
    if len(tokens) > model.max_length - len(tokenizer.sot_sequence) - 1:
        raise SystemExit("Transcript exceeds a single alignment window; use a long-form aligner")
    features = model.feature_extractor(audio)
    frames = min(features.shape[-1] - 1, model.feature_extractor.nb_max_frames)
    encoded = model.encode(pad_or_trim(features))
    aligned = model.find_alignment(tokenizer, [tokens], encoded, frames)[0]
    words = [{"text": w["word"], "start": float(w["start"]), "end": float(w["end"]),
              "probability": float(w["probability"])} for w in aligned]
    cues, pending = [], []
    for index, word in enumerate(words):
        pending.append(word)
        joined = "".join(w["text"] for w in pending)
        if joined.rstrip().endswith(tuple("。！？!?")) or len(joined.strip()) >= 28 or index == len(words) - 1:
            start = max(0, pending[0]["start"])
            end = min(duration, pending[-1]["end"])
            if end > start:
                cues.append({"start": start, "end": end, "text": joined.strip()})
            pending = []
    report = {"status": "alignment_draft_unreviewed", "audio": str(args.audio.resolve()),
              "audio_sha256": hashlib.sha256(args.audio.read_bytes()).hexdigest(),
              "transcript": str(args.transcript.resolve()), "source_text": text,
              "duration_seconds": duration, "model": args.model, "language": "ja",
              "elapsed_seconds": time.monotonic() - started, "words": words, "cues": cues,
              "note": "Forced alignment of supplied text; does not prove the text matches the recording."}
    args.output.mkdir(parents=True, exist_ok=True)
    base.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    srt = "\n".join(f"{i}\n{asr_export.timestamp(c['start'])} --> {asr_export.timestamp(c['end'])}\n{c['text']}\n"
                    for i, c in enumerate(cues, 1))
    base.with_suffix(".srt").write_text(srt, encoding="utf-8-sig")
    print(f"Aligned {len(words)} words/units into {len(cues)} cues; inspect the draft timings", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
