#!/usr/bin/env python3
"""Patch the translated DAT files into the Saturn data track and build BIN/CUE.

This mirrors the reference pipeline (Wachenroeder-CNTool/tools/build-disc-image.py):

  1. every translated file is written back into the **same** ISO extent it came
     from - the game reads resources through cached/fixed LBAs, so relocating a
     file or moving a directory record is not an option;
  2. the Mode 1 header address, EDC and ECC of every touched sector are rebuilt,
     because overwriting user data invalidates them;
  3. the audio tracks are copied through untouched and a fresh CUE is emitted;
  4. the result is read back from the finished BIN and compared against both the
     build tree and the original disc before the manifest is written.

Translated resources preserve size. The sole controlled exception is a
payload-matched BOOT loader appended within BOOT's existing 19 sectors;
only that existing ISO record's two endian size fields change.

    python tools/build-disc-image.py
    python tools/build-disc-image.py --verify-only
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from mode1_ecc import (  # noqa: E402
    SECTOR_RAW, USER_OFFSET, USER_SIZE, check_sector, rewrite_sector,
)
from saturn_iso import SaturnDisc, clean_name, parse_cue  # noqa: E402
from dram_cd_loader import patch_boot, validate_payload  # noqa: E402

SECTOR = SECTOR_RAW
OUT_NAME = "Marica-CN"
DRAM_PAYLOAD_LBA = 273234


def load_manifest(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return {r["output"]: r for r in rows}


def collect_build_files(build_dir: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for p in sorted(build_dir.rglob("*")):
        if p.is_file():
            out[p.relative_to(build_dir).as_posix()] = p
    return out


def plan_patches(build_dir: Path, manifest: dict[str, dict],
                 track_sectors: int, dram_boot: bytes | None = None) -> list[dict]:
    """Match every file in the build tree to its original ISO extent."""
    plan: list[dict] = []
    errors: list[str] = []
    for rel, path in collect_build_files(build_dir).items():
        row = manifest.get(rel)
        if row is None:
            errors.append(f"{rel}: not in analysis/file-manifest.csv")
            continue
        lba, orig_size, orig_sectors = int(row["lba"]), int(row["size"]), int(row["sectors"])
        data = path.read_bytes()
        sectors = (len(data) + USER_SIZE - 1) // USER_SIZE
        verified_boot = (rel == 'BOOT.BIN' and dram_boot is not None and data == dram_boot
                         and lba == 128 and orig_size == 38008 and orig_sectors == 19)
        if len(data) != orig_size and not verified_boot:
            errors.append(f"{rel}: size {len(data)} != original {orig_size} "
                          "(in-place patching requires size-preserving output)")
            continue
        if sectors > orig_sectors:
            errors.append(f"{rel}: needs {sectors} sectors, disc reserves {orig_sectors}")
            continue
        if lba + sectors > track_sectors:
            errors.append(f"{rel}: LBA {lba}+{sectors} is past the data track")
            continue
        plan.append({"file": rel, "lba": lba, "size": len(data),
                     "original_size": orig_size,
                     "sectors": sectors, "data": data,
                     "md5": hashlib.md5(data).hexdigest()})
    if errors:
        raise SystemExit("Cannot patch the disc:\n  " + "\n  ".join(errors))
    return sorted(plan, key=lambda p: p["lba"])


def update_boot_directory_sector(user: bytes, old_size: int, new_size: int) -> tuple[bytes, int]:
    """Change only BOOT's two endian size fields in its existing root record."""
    result = bytearray(user)
    off, matches = 0, 0
    while off < len(user) and user[off]:
        length = user[off]
        if length < 34 or off + length > len(user):
            raise ValueError('Malformed ISO root directory record')
        record = user[off:off + length]
        if record[33:33 + record[32]] == b'BOOT.BIN;1':
            if (struct.unpack_from('<I', record, 2)[0] != 128
                    or struct.unpack_from('>I', record, 6)[0] != 128
                    or struct.unpack_from('<I', record, 10)[0] != old_size
                    or struct.unpack_from('>I', record, 14)[0] != old_size):
                raise ValueError('BOOT original directory anchor differs')
            struct.pack_into('<I', result, off + 10, new_size)
            struct.pack_into('>I', result, off + 14, new_size)
            matches += 1
        off += length
    return bytes(result), matches


def patch_track(track_in: Path, track_out: Path, plan: list[dict]) -> dict:
    """Copy the data track and overwrite each planned extent, fixing EDC/ECC."""
    track_out.parent.mkdir(parents=True, exist_ok=True)
    directory_patches = []
    resized = [p for p in plan if p['size'] != p['original_size']]
    if resized:
        if len(resized) != 1 or resized[0]['file'] != 'BOOT.BIN':
            raise ValueError('Only the verified BOOT append may change ISO file size')
        boot = resized[0]
        with SaturnDisc(track_path=track_in) as source:
            root = source.read_sector(16)[156:190]
            root_lba, root_size = struct.unpack_from('<I', root, 2)[0], struct.unpack_from('<I', root, 10)[0]
            matches = 0
            for offset in range(0, root_size, USER_SIZE):
                lba = root_lba + offset // USER_SIZE
                updated, count = update_boot_directory_sector(source.read_sector(lba), boot['original_size'], boot['size'])
                if count:
                    directory_patches.append((lba, updated))
                matches += count
            if matches != 1:
                raise ValueError(f'Expected one BOOT directory record, found {matches}')
    shutil.copyfile(track_in, track_out)
    with track_out.open("r+b") as fh:
        total = track_out.stat().st_size // SECTOR
        for item in plan:
            for i in range(item["sectors"]):
                base = (item["lba"] + i) * SECTOR
                chunk = item["data"][i * USER_SIZE:(i + 1) * USER_SIZE]
                fh.seek(base + USER_OFFSET)
                fh.write(chunk.ljust(USER_SIZE, b"\0"))
            # Rebuild sync/address/EDC/ECC for exactly the sectors we touched.
            for i in range(item["sectors"]):
                lba = item["lba"] + i
                fh.seek(lba * SECTOR)
                sector = bytearray(fh.read(SECTOR))
                rewrite_sector(sector, 0, lba)
                fh.seek(lba * SECTOR)
                fh.write(sector)
            item["patched"] = True
        for lba, data in directory_patches:
            fh.seek(lba * SECTOR)
            raw = bytearray(fh.read(SECTOR))
            raw[USER_OFFSET:USER_OFFSET + USER_SIZE] = data
            rewrite_sector(raw, 0, lba)
            fh.seek(lba * SECTOR)
            fh.write(raw)
    return {"sectors": total, "patched_files": len(plan),
            "directory_sectors": [lba for lba, _ in directory_patches],
            "patched_sectors": sum(p["sectors"] for p in plan)}


def write_dram_payload(track: Path, payload_path: Path, lba: int,
                       data_sectors: int) -> dict:
    """Write a payload into verified zero-filled data-track sectors."""
    payload = payload_path.read_bytes()
    validate_payload(payload)
    sectors = (len(payload) + USER_SIZE - 1) // USER_SIZE
    if not payload or sectors == 0:
        raise SystemExit("DRAM payload is empty")
    if (lba < DRAM_PAYLOAD_LBA or lba + sectors > DRAM_PAYLOAD_LBA + 150
            or lba + sectors > data_sectors):
        raise SystemExit(f"DRAM payload range {lba}+{sectors} exceeds data track")
    padded = payload + bytes(sectors * USER_SIZE - len(payload))
    with track.open("r+b") as fh:
        for index in range(sectors):
            current_lba = lba + index
            offset = current_lba * SECTOR
            fh.seek(offset)
            raw = fh.read(SECTOR)
            if len(raw) != SECTOR:
                raise SystemExit(f"cannot read payload sector LBA {current_lba}")
            if not check_sector(raw, current_lba)["ok"]:
                raise SystemExit(f"source payload sector LBA {current_lba} fails EDC/ECC")
            if raw[USER_OFFSET:USER_OFFSET + USER_SIZE] != bytes(USER_SIZE):
                raise SystemExit(f"payload target LBA {current_lba} is not zero-filled")
            sector = bytearray(raw)
            start = index * USER_SIZE
            sector[USER_OFFSET:USER_OFFSET + USER_SIZE] = padded[start:start + USER_SIZE]
            rewrite_sector(sector, 0, current_lba)
            fh.seek(offset)
            fh.write(sector)
    with track.open('rb') as fh:
        back = bytearray()
        for index in range(sectors):
            current_lba = lba + index
            fh.seek(current_lba * SECTOR)
            raw = fh.read(SECTOR)
            if not check_sector(raw, current_lba)['ok']:
                raise SystemExit(f'payload readback sector fails EDC/ECC: {current_lba}')
            back.extend(raw[USER_OFFSET:USER_OFFSET + USER_SIZE])
        if back != padded:
            raise SystemExit('DRAM payload sector readback differs from source')
    return {"lba": lba, "sectors": sectors, "bytes": len(payload),
            "padded_bytes": len(padded), "sha256": hashlib.sha256(payload).hexdigest()}


def read_extent(track: Path, lba: int, size: int) -> bytes:
    with track.open("rb") as fh:
        fh.seek(lba * SECTOR + USER_OFFSET)
        return fh.read(size)


def verify_patched_iso(track: Path, plan: list[dict],
                       sample_every: int = 0) -> dict:
    """Read every patched file back from the patched track itself.

    The ISO directory is re-walked on the patched output, so a broken directory
    record (or a relocated extent) cannot pass just because the original disc
    was fine. Untouched files are sampled against ``unpacked/japan``.
    """
    with SaturnDisc(track_path=track) as disc:
        by_rel = {clean_name(e.path.lstrip("/")): e for e in disc.files()}
        checked = 0
        for item in plan:
            entry = by_rel.get(item["file"])
            if entry is None:
                raise SystemExit(f"patched file vanished from the ISO tree: {item['file']}")
            if entry.lba != item["lba"] or entry.size != item["size"]:
                raise SystemExit(
                    f"{item['file']}: ISO record moved ({entry.lba},{entry.size}) "
                    f"!= expected ({item['lba']},{item['size']})")
            back = disc.read(entry)
            if hashlib.md5(back).hexdigest() != item["md5"]:
                raise SystemExit(f"{item['file']}: read-back differs from the build tree")
            checked += 1
        sampled = 0
        if sample_every:
            patched = {p["file"] for p in plan}
            for i, entry in enumerate(disc.files()):
                rel = clean_name(entry.path.lstrip("/"))
                if rel in patched or i % sample_every:
                    continue
                src = ROOT / "unpacked" / "japan" / rel
                back = disc.read(entry)
                if hashlib.md5(back).hexdigest() != hashlib.md5(
                        src.read_bytes()).hexdigest():
                    raise SystemExit(f"untouched file differs after patching: {rel}")
                sampled += 1
        data_sectors = disc.data_sectors
    bad = []
    for item in plan:
        for i in range(item["sectors"]):
            lba = item["lba"] + i
            with track.open("rb") as fh:
                fh.seek(lba * SECTOR)
                sector = fh.read(SECTOR)
            report = check_sector(sector, lba)
            if not report["ok"]:
                bad.append((lba, report))
    if bad:
        raise SystemExit(f"{len(bad)} patched sectors fail EDC/ECC: {bad[:4]}")
    return {"patched_verified": checked, "untouched_sampled": sampled,
            "patched_sectors_structure_ok": sum(p["sectors"] for p in plan),
            "data_sectors": data_sectors}


def msf(frames: int) -> str:
    minutes, rest = divmod(frames, 60 * 75)
    seconds, frame = divmod(rest, 75)
    return f"{minutes:02d}:{seconds:02d}:{frame:02d}"


def build_bin_cue(disc: SaturnDisc, patched_track: Path, out_dir: Path) -> dict:
    """Concatenate the patched data track with every audio track and write a CUE."""
    tracks = disc.tracks
    out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = out_dir / f"{OUT_NAME}.bin"
    cue_path = out_dir / f"{OUT_NAME}.cue"
    with bin_path.open("wb") as out:
        with patched_track.open("rb") as src:
            shutil.copyfileobj(src, out, 1024 * 1024)
        for track in tracks[1:]:
            with track.path.open("rb") as src:
                shutil.copyfileobj(src, out, 1024 * 1024)

    lines = [f'FILE "{bin_path.name}" BINARY']
    start = 0
    cue_tracks = []
    for index, track in enumerate(tracks):
        kind = "AUDIO" if track.mode.upper().startswith("AUDIO") else "MODE1/2352"
        lines.append(f"  TRACK {track.number:02d} {kind}")
        if index == 0:
            lines.append(f"    INDEX 01 {msf(0)}")
            pregap = 0
        else:
            # The audio file already carries its 150-frame pregap.
            pregap = 150 if track.size // SECTOR >= 150 else 0
            if pregap:
                lines.append(f"    INDEX 00 {msf(start)}")
            lines.append(f"    INDEX 01 {msf(start + pregap)}")
        cue_tracks.append({"number": track.number, "type": kind,
                           "start_frame": start, "pregap": pregap,
                           "frames": track.size // SECTOR})
        start += track.size // SECTOR
    cue_path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")

    expected = start * SECTOR
    actual = bin_path.stat().st_size
    if actual != expected:
        raise SystemExit(f"combined BIN is {actual} bytes, expected {expected}")
    return {"bin": str(bin_path), "cue": str(cue_path),
            "frames": start, "bytes": actual, "tracks": cue_tracks}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--build-root", type=Path)
    ap.add_argument('--build-dir', type=Path, help='explicit verified file staging tree')
    ap.add_argument("--source-cue", type=Path)
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--sample-every", type=int, default=37,
                    help="verify 1 in N untouched files (0 = skip)")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--dram-payload", type=Path,
                    help="write payload.bin into the verified empty data-track tail")
    ap.add_argument("--payload-lba", type=int, default=DRAM_PAYLOAD_LBA)
    a = ap.parse_args()

    root = a.root.resolve()
    build_root = (a.build_root or root / "work" / "build").resolve()
    out_dir = (a.out_dir or build_root / "final").resolve()
    build_dir = (a.build_dir or build_root / "japan").resolve()
    manifest_csv = root / "analysis" / "file-manifest.csv"
    if not build_dir.is_dir():
        raise SystemExit(f"missing build tree: {build_dir}")
    if not manifest_csv.is_file():
        raise SystemExit(f"missing manifest: {manifest_csv}")

    cues = sorted((root / "rom").glob("*.cue"))
    cue_path = a.source_cue or (cues[0] if cues else None)
    if cue_path is None:
        raise SystemExit("no source CUE found in rom/")

    disc = SaturnDisc(cue_path)
    try:
        dram_boot = None
        if a.dram_payload:
            dram_boot, _ = patch_boot((root / 'unpacked/japan/BOOT.BIN').read_bytes(),
                                      a.dram_payload.read_bytes(), a.payload_lba)
            boot_path = build_dir / 'BOOT.BIN'
            if not boot_path.is_file() or boot_path.read_bytes() != dram_boot:
                raise SystemExit('DRAM payload requires matching BOOT loader; run tools/patch-dram-loader.py first')
        patched_track = build_root / "temp" / "track01-patched.bin"
        if not a.verify_only:
            plan = plan_patches(build_dir, load_manifest(manifest_csv),
                                disc.data_sectors, dram_boot)
            stats = patch_track(disc.track.path, patched_track, plan)
            if a.dram_payload:
                stats["dram_payload"] = write_dram_payload(
                    patched_track, a.dram_payload.resolve(), a.payload_lba,
                    disc.data_sectors)
                print(f"DRAM payload: LBA {stats['dram_payload']['lba']} + "
                      f"{stats['dram_payload']['sectors']} sectors "
                      f"({stats['dram_payload']['bytes']} bytes)")
            print(f"Patched  : {stats['patched_files']} files, "
                  f"{stats['patched_sectors']} sectors into a "
                  f"{stats['sectors']}-sector copy of {disc.track.path.name}")
            readback = verify_patched_iso(patched_track, plan, a.sample_every)
            with patched_track.open('rb') as fh:
                for lba in stats['directory_sectors']:
                    fh.seek(lba * SECTOR)
                    if not check_sector(fh.read(SECTOR), lba)['ok']:
                        raise SystemExit(f'BOOT directory sector fails EDC/ECC: {lba}')
            print(f"Readback : {readback['patched_verified']} patched files match the "
                  f"build tree, {readback['untouched_sampled']} untouched files "
                  "still match the original disc, all patched sectors pass EDC/ECC")
            output = build_bin_cue(disc, patched_track, out_dir)
            print(f"Image    : {output['bin']} ({output['bytes']} bytes, "
                  f"{output['frames']} frames, {len(output['tracks'])} tracks)")
            manifest = {
                "format": "marica-bin-cue-rebuild-v1",
                "source_cue": str(cue_path),
                "source_track": str(disc.track.path),
                "patched_track": str(patched_track),
                "patched_sectors": stats["patched_sectors"],
                "dram_payload": stats.get("dram_payload"),
                "directory_sectors": stats['directory_sectors'],
                "readback": readback,
                "output": output,
                "files": [{k: v for k, v in p.items() if k != "data"} for p in plan],
            }
            (out_dir / "build-manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            return 0

        if not patched_track.is_file():
            raise SystemExit(f"nothing to verify: {patched_track} is missing")
        plan = plan_patches(build_dir, load_manifest(manifest_csv), disc.data_sectors, dram_boot)
        result = verify_patched_iso(patched_track, plan, a.sample_every)
        print(f"Verify   : {result['patched_verified']} patched files OK, "
              f"{result['untouched_sampled']} untouched samples OK, "
              f"{result['patched_sectors_structure_ok']} sectors pass EDC/ECC")
        return 0
    finally:
        disc.close()


if __name__ == "__main__":
    sys.exit(main())
