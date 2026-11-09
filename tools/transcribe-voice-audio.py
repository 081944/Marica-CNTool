"""Local Japanese ASR with timestamped JSON/SRT drafts (optional faster-whisper).

Use the isolated ASR environment; the ordinary ROM tools need no ASR packages.
No audio is uploaded. Model files may be downloaded on the first invocation.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import time
import wave

ROOT = Path(__file__).resolve().parents[1]


def timestamp(value):
    milliseconds = max(0, round(value * 1000))
    seconds, ms = divmod(milliseconds, 1000)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("audio", nargs="+", type=Path)
    ap.add_argument("--model", default="large-v3", help="accuracy-first default; model name or converted model directory")
    ap.add_argument("--output", type=Path, default=ROOT / "work/audio/asr-draft")
    ap.add_argument("--model-cache", type=Path,
                    default=Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".cache"))) / "Marica-CNTool-ASR/models")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--compute-type", choices=("int8", "float32"), default="int8",
                    help="CPU precision; INT8 fits this 8GB machine, FP32 needs more memory")
    ap.add_argument("--beam-size", type=int, default=5)
    ap.add_argument("--independent-chunks", action="store_true",
                    help="disable previous-text conditioning within a long file")
    ap.add_argument("--text-only", action="store_true", help="skip word alignment; still retain native segment timings")
    ap.add_argument("--vad", action="store_true", help="optional VAD; off for short game voice clips")
    ap.add_argument("--offline", action="store_true", help="load only model files already in cache")
    args = ap.parse_args()
    for audio in args.audio:
        if not audio.is_file():
            raise SystemExit(f"Missing WAV: {audio}")
        for suffix in (".json", ".srt", ".txt"):
            if (args.output / (audio.stem + suffix)).exists():
                raise SystemExit(f"Draft exists: {audio.stem}; choose another --output directory")
    from faster_whisper import WhisperModel
    args.output.mkdir(parents=True, exist_ok=True)
    print(f"Loading {args.model}: CPU {args.compute_type}, {args.threads} threads", flush=True)
    model = WhisperModel(args.model, device="cpu", compute_type=args.compute_type,
                         cpu_threads=args.threads, num_workers=1,
                         download_root=str(args.model_cache), local_files_only=args.offline)
    for audio in args.audio:
        started = time.monotonic()
        with wave.open(str(audio), "rb") as handle:
            duration = handle.getnframes() / handle.getframerate()
        segments, info = model.transcribe(str(audio), language="ja", task="transcribe",
                                          beam_size=args.beam_size, condition_on_previous_text=not args.independent_chunks,
                                          word_timestamps=not args.text_only, vad_filter=args.vad,
                                          temperature=0.0)
        raw = []
        for segment in segments:
            raw.append(asdict(segment))
            print(f"{audio.name} {segment.start:.2f}-{segment.end:.2f}: {segment.text}", flush=True)
        transcript = "\n".join(segment["text"].strip() for segment in raw)
        warnings = []
        cues = []
        for segment in raw:
            start, end = segment["start"], segment["end"]
            if end > duration:
                warnings.append("SRT end clipped to audio duration; raw JSON retains original model timestamps")
            end = min(duration, end)
            if start < end and segment["text"].strip():
                cues.append(f"{len(cues) + 1}\n{timestamp(start)} --> {timestamp(end)}\n{segment['text'].strip()}\n")
        report = {"status": "machine_draft_unreviewed", "audio": str(audio.resolve()),
                  "audio_sha256": hashlib.sha256(audio.read_bytes()).hexdigest(),
                  "duration_seconds": duration, "language": "ja", "model": args.model,
                  "backend": "faster-whisper", "backend_version": importlib.metadata.version("faster-whisper"),
                  "device": "cpu", "compute_type": args.compute_type, "vad": args.vad,
                  "beam_size": args.beam_size, "condition_on_previous_text": not args.independent_chunks,
                  "word_timestamps": not args.text_only,
                  "elapsed_seconds": time.monotonic() - started, "segments": raw,
                  "warnings": warnings, "language_probability": info.language_probability}
        base = args.output / audio.stem
        base.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        base.with_suffix(".srt").write_text("\n".join(cues), encoding="utf-8-sig")
        base.with_suffix(".txt").write_text(transcript + "\n", encoding="utf-8")
        print(f"Saved {audio.stem}: {len(raw)} segments, {report['elapsed_seconds']:.1f}s; needs review", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
