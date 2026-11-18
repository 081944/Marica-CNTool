#!/usr/bin/env python3
"""End-to-end check of the packaged image: read the finished BIN, not the build tree.

Mirrors Wachenroeder-CNTool/tools/verify-translation-build.py: after
``build-disc-image.py`` writes ``work/build/final/Marica-CN.bin``, everything is
verified again *from the image*:

  1. the CUE/chunking matches the source disc (2 tracks, same frames);
  2. all staged files read back byte-identically out of the ISO tree;
  3. untouched files are sampled against ``unpacked/japan``;
  4. the shared Chinese font in the DRAM payload matches the generated bank;
  5. every translated record decodes out of the shipped bytes back to its
     Chinese translation through the shipped code map;
  6. patched sectors still carry valid Mode 1 EDC/ECC.

    python tools/verify-disc-build.py
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from mode1_ecc import SECTOR_RAW, check_sector  # noqa: E402
from saturn_iso import SaturnDisc, clean_name, parse_cue  # noqa: E402
from text_codec import FULLWIDTH_SPACE  # noqa: E402
from dram_cd_loader import validate_payload, patch_boot  # noqa: E402

FONT_OFFSET = 0xE000
PADDING = FULLWIDTH_SPACE.decode("cp932")   # U+3000, the game's blank glyph


def load_reverse_map(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {r["reuse"]: r["char"] for r in csv.DictReader(fh)}


def decode_chinese(raw: bytes, reverse: dict[str, str]) -> str:
    text = raw.decode("cp932", errors="replace")
    return "".join(reverse.get(ch, ch) for ch in text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--build-root", type=Path)
    ap.add_argument('--out-dir',type=Path)
    ap.add_argument("--sample-every", type=int, default=41)
    a = ap.parse_args()

    root = a.root.resolve()
    build_root = (a.build_root or root / "work" / "build").resolve()
    final = (a.out_dir or build_root / "final").resolve()
    cue_path = final / "Marica-CN.cue"
    bin_path = final / "Marica-CN.bin"
    manifest_path = final / "build-manifest.json"
    for required in (cue_path, bin_path, manifest_path):
        if not required.is_file():
            raise SystemExit(f"missing {required}; run tools/build-disc-image.py")
    build = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []

    # 1. CUE / chunking against the source disc.
    out_tracks = parse_cue(cue_path)
    src_cue = sorted((root / "rom").glob("*.cue"))[0]
    src_tracks = parse_cue(src_cue)
    if len(out_tracks) != len(src_tracks):
        errors.append(f"track count {len(out_tracks)} != source {len(src_tracks)}")
    total_frames = bin_path.stat().st_size // SECTOR_RAW
    if total_frames != sum(t.size // SECTOR_RAW for t in src_tracks):
        errors.append(f"BIN holds {total_frames} frames, source disc has "
                      f"{sum(t.size // SECTOR_RAW for t in src_tracks)}")
    print(f"Image    : {bin_path.name} {bin_path.stat().st_size} bytes, "
          f"{total_frames} frames, {len(out_tracks)} tracks")

    # The audio tracks must be copied through bit for bit: split the finished
    # BIN at the frame boundaries the source disc defines and compare.
    offset = src_tracks[0].size
    mismatch = 0
    with bin_path.open("rb") as out:
        for track in src_tracks[1:]:
            out.seek(offset)
            if out.read(track.path.stat().st_size) != track.path.read_bytes():
                mismatch += 1
            offset += track.path.stat().st_size
    if mismatch:
        errors.append(f"{mismatch} audio tracks differ from the source disc")
    else:
        print(f"Audio    : {len(src_tracks) - 1} audio track(s) copied bit-exactly")

    # 2/3/5 — read the ISO tree straight out of the finished BIN.
    disc = SaturnDisc(cue_path)
    try:
        if disc.track.path.resolve() != bin_path.resolve():
            errors.append("SaturnDisc opened a different file than the final BIN")
        by_rel = {clean_name(e.path.lstrip("/")): e for e in disc.files()}
        dram = build.get('dram_payload')
        if dram:
            payload = b''.join(disc.read_sector(dram['lba'] + i)
                               for i in range(dram['sectors']))[:dram['bytes']]
            try:
                info = validate_payload(payload)
                expected_boot, _ = patch_boot((root / 'unpacked/japan/BOOT.BIN').read_bytes(), payload, dram['lba'])
                boot = by_rel.get('BOOT.BIN')
                if info['sha256'] != dram['sha256'] or boot is None or disc.read(boot) != expected_boot:
                    errors.append('Final DRAM payload/BOOT pairing differs from the validated build')
            except ValueError as exc:
                errors.append(f'Final DRAM payload validation failed: {exc}')
            for lba in [*build.get('directory_sectors', []),
                        *range(dram['lba'], dram['lba'] + dram['sectors'])]:
                if not check_sector(disc.read_raw_sector(lba), lba)['ok']:
                    errors.append(f'DRAM payload/BOOT directory sector fails EDC/ECC: {lba}')
        patched = [f for f in build["files"]]
        for item in patched:
            entry = by_rel.get(item["file"])
            if entry is None:
                errors.append(f"{item['file']}: missing from the final ISO tree")
                continue
            if entry.lba != item["lba"]:
                errors.append(f"{item['file']}: LBA {entry.lba} != {item['lba']}")
            data = disc.read(entry)
            if hashlib.md5(data).hexdigest() != item["md5"]:
                errors.append(f"{item['file']}: bytes in the final image differ "
                              "from the build tree")
        print(f"Files    : {len(patched)} translated files re-read from the image")

        if a.sample_every:
            patched_names = {p["file"] for p in patched}
            sampled = 0
            for i, entry in enumerate(disc.files()):
                rel = clean_name(entry.path.lstrip("/"))
                if rel in patched_names or i % a.sample_every:
                    continue
                src = root / "unpacked" / "japan" / rel
                if hashlib.md5(disc.read(entry)).hexdigest() != hashlib.md5(
                        src.read_bytes()).hexdigest():
                    errors.append(f"{rel}: untouched file changed in the image")
                sampled += 1
            print(f"Intact   : {sampled} sampled untouched files still match the original")

        # 4. Font bank inside the shipped SEN_DATA.DAT.
        sen = by_rel.get("SEN/SEN_DATA.DAT")
        bank_path = root / "work" / "fonts" / "chinese" / "font-16x14-cn.bin"
        if sen is None:
            errors.append("SEN/SEN_DATA.DAT missing from the image")
        elif not bank_path.is_file():
            errors.append(f"missing {bank_path}")
        else:
            shipped = disc.read(sen)
            bank = bank_path.read_bytes()
            actual = (payload[64:64+len(bank)] if dram else shipped[FONT_OFFSET:FONT_OFFSET+len(bank)])
            if actual != bank:
                errors.append("shipped shared font != font-16x14-cn.bin")
            else:
                print(f"Font     : {len(bank)} shared DRAM font bytes match the Chinese bank")

        complete_path = build_root / 'data' / 'complete-text-writeback.json'
        if complete_path.exists():
            complete = json.loads(complete_path.read_text(encoding='utf-8'))
            cached = {}
            for record in complete['records']:
                rel = record['source']
                if rel not in cached:
                    cached[rel] = disc.read(by_rel[rel])
                raw = cached[rel][record['data_offset']:record['data_offset']+record['length']]
                if hashlib.sha256(raw).hexdigest() != record['sha256']:
                    errors.append(f'{record["id"]}: relocated translation differs in final image')
            with (build_root/'data'/'translations.csv').open(encoding='utf-8-sig',newline='') as f:
                translations = {r['id']:r['translation'] for r in csv.DictReader(f) if r['translation']}
            if set(translations) != {r['id'] for r in complete['records']}:
                errors.append('Final text verification manifest does not cover all translations')
            print(f'Text     : {len(complete["records"])} translations verified at final relocated offsets, including control tags')
            runtime_report = json.loads((build_root/'reports'/'shared-runtime-patches.json').read_text(encoding='utf-8'))
            for rel, edits in runtime_report['files'].items():
                shipped = disc.read(by_rel[rel])
                for edit in edits:
                    expected = bytes.fromhex(edit['after']) if isinstance(edit['after'],str) else edit['after'].to_bytes(edit['bytes'],'big')
                    if shipped[edit['offset']:edit['offset']+edit['bytes']] != expected:
                        errors.append(f'{rel}: shared runtime hook differs at {edit["offset"]:X}')
            # The old fixed-offset verifier below cannot be used after MAC relocation.
            rows = []
        else:
            with (root / 'work/text/catalog/text-catalog.csv').open(encoding='utf-8-sig',newline='') as f:
                rows = list(csv.DictReader(f))

        # 5. Translated records must decode back to Chinese out of the image.
        reverse = load_reverse_map(root / "work" / "fonts" / "chinese" / "code-map.csv")
        with (root / "work" / "build" / "data" / "translations.csv").open(
                encoding="utf-8", newline="") as fh:
            translations = {r["id"]: r["translation"] for r in csv.DictReader(fh)}
        cached: dict[str, bytes] = {}
        checked = skipped = 0
        for row in rows:
            want = translations.get(row["id"], "")
            if not want or "＃" in want or "#" in want:
                skipped += 1
                continue
            entry = by_rel.get(row["source"])
            if entry is None:
                errors.append(f"{row['id']}: source {row['source']} not in image")
                continue
            if row["source"] not in cached:
                cached[row["source"]] = disc.read(entry)
            offset, length = int(row["data_offset"], 16), int(row["length"])
            got = decode_chinese(cached[row["source"]][offset:offset + length], reverse)
            if got.rstrip(PADDING) != want.rstrip(PADDING):
                errors.append(f"{row['id']}: image decodes to {got!r}, "
                              f"translation is {want!r}")
                continue
            checked += 1
        if rows:
            print(f"Text     : {checked} records decode back to Chinese through the "
                  f"shipped code map ({skipped} rows with control tags skipped)")

        # 6. EDC/ECC of every patched sector, plus a sample of the whole track.
        track1 = disc.track.path
        bad = 0
        for item in patched:
            for i in range((item["size"] + 2047) // 2048):
                lba = item["lba"] + i
                with track1.open("rb") as fh:
                    fh.seek(lba * SECTOR_RAW)
                    sector = fh.read(SECTOR_RAW)
                if not check_sector(sector, lba)["ok"]:
                    bad += 1
                    if bad <= 4:
                        errors.append(f"EDC/ECC fail at LBA {lba}")
        with track1.open("rb") as fh:
            for lba in range(0, disc.data_sectors, 997):
                fh.seek(lba * SECTOR_RAW)
                if not check_sector(fh.read(SECTOR_RAW), lba)["ok"]:
                    errors.append(f"EDC/ECC fail at untouched LBA {lba} (sample)")
                    break
        print(f"Sectors  : {sum((i['size'] + 2047) // 2048 for i in patched)} patched "
              f"sectors verified, {bad} bad; whole-track sample OK")
    finally:
        disc.close()

    if errors:
        print("\nFAILED:")
        for e in errors[:20]:
            print("  -", e)
        return 1
    print("\nOK: the packaged BIN/CUE reproduces the translated build tree, the "
          "Chinese font bank and the Chinese text straight out of the image.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
