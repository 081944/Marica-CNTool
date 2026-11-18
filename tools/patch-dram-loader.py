"""Prepare BOOT's verified CD/DRAM loader as an intermediate build file.

Does not create a BIN/CUE. The disc builder must update BOOT's existing ISO
directory size, retaining its LBA 128 and 19 allocated sectors.
"""
import argparse
import json
from pathlib import Path
from dram_cd_loader import patch_boot

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--payload', type=Path, required=True)
    ap.add_argument('--output', type=Path, default=ROOT / 'work/build/japan/BOOT.BIN')
    ap.add_argument('--report', type=Path, default=ROOT / 'work/build/reports/dram-loader.json')
    ap.add_argument('--payload-lba', type=int, default=273234)
    a = ap.parse_args()
    original = (ROOT / 'unpacked/japan/BOOT.BIN').read_bytes()
    result, report = patch_boot(original, a.payload.read_bytes(), a.payload_lba)
    if a.output.exists() and a.output.read_bytes() not in (original, result):
        raise RuntimeError('Existing BOOT has other changes; refusing to overwrite it')
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_bytes(result)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
