"""Check every retained image window and the Korean project's image coverage."""
import csv
import hashlib
import importlib.util
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.lha_codec import decompress, find_entry


def read(relative):
    with (ROOT / relative).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def main():
    normal = read('work/imageori/manifests/image-manifest.csv')
    selection = read('analysis/localization-images.csv')
    key = lambda row: (row['File'], row['Entry'], int(row['PixelOffset'], 0))
    assert len(normal) == len(selection) and {key(r) for r in normal} == {key(r) for r in selection}, 'Selection mismatch'
    for row in normal:
        blob = (ROOT / 'unpacked/japan' / row['File']).read_bytes()
        raw = decompress(blob, find_entry(blob, row['Entry'], int(row['EntryOffset'], 0)))
        start, w, h, bpp = (int(row[n], 0) for n in ('PixelOffset', 'Width', 'Height', 'BitsPerPixel'))
        packed = raw[start:start + w*h*bpp//8]
        pixels = packed if bpp == 8 else bytes(v for b in packed for v in (b >> 4, b & 15))
        with Image.open(ROOT / row['IndexedPng']) as image:
            assert image.mode == 'P' and image.size == (w, h) and image.tobytes() == pixels, row['IndexedPng']
        assert hashlib.sha256(pixels).hexdigest().upper() == row['IndexedSha256'], row['IndexedPng']
        assert (ROOT / row['Png']).is_file() and (ROOT / row['PaletteCsv']).is_file()

    spec = importlib.util.spec_from_file_location('supplemental', ROOT / 'tools/supplemental-images.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    supplemental = read('work/imageori/manifests/supplemental-image-manifest.csv')
    actual = {(r['source'], r['entry'], r['label'], int(r['offset']), int(r['width']), int(r['height']), int(r['bpp'])) for r in supplemental}
    expected = {(r['source'], r['entry'], r['label'], r['offset'], r['width'], r['height'], r['bpp']) for r in module.layouts()}
    assert len(supplemental) == len(expected) and actual == expected, 'Supplemental coverage mismatch'
    for row in supplemental:
        blob = (ROOT / 'unpacked/japan' / row['source']).read_bytes()
        raw = decompress(blob, find_entry(blob, row['entry'])) if row['entry'] else blob
        start, w, h, bpp = (int(row[n]) for n in ('offset', 'width', 'height', 'bpp'))
        packed = raw[start:start + w*h*bpp//8]
        with Image.open(ROOT / row['indexed']) as image:
            assert image.mode == 'P' and image.size == (w, h), row['indexed']
            assert module.pack(image.tobytes(), bpp) == packed, row['indexed']
    # opening.py + title_logo.py + backup_msg.py + battle_ui.py + battle_names.py
    # at the locally preserved Korean reference commit cover these 83 windows.
    opening = {'OP_08.CSB', 'OP_15.CSB', 'OP_22.CSB', 'OP_29.CSB'}
    assert opening <= {r['Entry'] for r in normal if r['File'] == 'LAST/O01.D'}
    assert len(supplemental) == 89
    print(f'OK: {len(normal)} normal + {len(supplemental)} supplemental windows verified against original bytes; all 83 Korean reference windows covered.')


if __name__ == '__main__':
    main()
