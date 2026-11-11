"""Download a CTranslate2 Whisper model into the project-local ASR cache.

Kept separate from the ROM toolchain.  Model weights land under
``work/asr/models/<repo-name>`` (gitignored by the repository whitelist);
no audio is uploaded.  Supports resume: re-running after an interrupted
download continues the same ``.incomplete`` file instead of restarting.

Usage (from the project-local ASR venv)::

    work/asr/venv/Scripts/python.exe tools/fetch-asr-model.py
    work/asr/venv/Scripts/python.exe tools/fetch-asr-model.py \
        --model Systran/faster-whisper-large-v3
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "kotoba-tech/kotoba-whisper-v2.0-faster"
DEFAULT_CACHE = ROOT / "work/asr/models"
REQUIRED = ("config.json", "model.bin", "preprocessor_config.json",
            "tokenizer.json", "vocabulary.json")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=DEFAULT_MODEL,
                    help="Hugging Face repo id of a CTranslate2 Whisper model")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE,
                    help="project-local model root")
    ap.add_argument("--endpoint", default="",
                    help="optional HF_ENDPOINT mirror, e.g. https://hf-mirror.com")
    args = ap.parse_args()

    if args.endpoint:
        import os
        os.environ["HF_ENDPOINT"] = args.endpoint
    # 0.25.2 has no hf-xet; keep plain HTTP downloads and disable telemetry.
    import os
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    from huggingface_hub import hf_hub_download, list_repo_files

    dest = args.cache / args.model.split("/")[-1]
    dest.mkdir(parents=True, exist_ok=True)
    files = list_repo_files(args.model)
    missing = [f for f in REQUIRED if f not in files]
    if missing:
        raise SystemExit(f"repo is missing required files: {missing}")
    wanted = [f for f in files if f in REQUIRED or f.endswith((".json", ".txt"))]
    print(f"repo   {args.model}", flush=True)
    print(f"dest   {dest}", flush=True)
    print(f"files  {len(wanted)}: {', '.join(wanted)}", flush=True)

    started = time.monotonic()
    for i, name in enumerate(wanted, 1):
        path = hf_hub_download(repo_id=args.model, filename=name,
                               local_dir=str(dest))
        size = Path(path).stat().st_size
        print(f"[{i}/{len(wanted)}] {name}: {size/1e6:.2f} MB "
              f"({time.monotonic()-started:.1f}s elapsed)", flush=True)
    print(f"OK: model ready at {dest} in {time.monotonic()-started:.1f}s", flush=True)
    print("Load with: WhisperModel(r'%s', device=..., compute_type=...)" % dest,
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
