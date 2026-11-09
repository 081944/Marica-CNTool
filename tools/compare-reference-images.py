"""Verify external image/font layout claims against original assets; no writes to game."""
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.lha_codec import parse_entries, decompress


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    out = ROOT / 'work/reference-comparison'
    out.mkdir(parents=True, exist_ok=True)
    with (ROOT / 'work/imageori/manifests/image-manifest.csv').open(encoding='utf-8-sig', newline='') as h:
        images = list(csv.DictReader(h))
    expected = {'TITLE.BIN': ['TITL_WK.DT', 'TITL_WK1.DT'],
                'SEN/SEN_DATA.DAT': ['CMD_DATA.DAT'],
                'LAST/O01.D': ['OP_07_WK.DT', 'OP_14_WK.DT', 'OP_21_WK.DT', 'OP_28_WK.DT',
                               'OP_02.CSB', 'OP_08.CSB', 'OP_15.CSB', 'OP_22.CSB', 'OP_29.CSB',
                               'OP_30_WK.DT']}
    records = []
    for source, names in expected.items():
        data = (ROOT / 'unpacked/japan' / source).read_bytes()
        entries = {e.name: e for e in parse_entries(data)}
        for name in names:
            entry = entries.get(name)
            record = dict(source=source, entry=name, exists_on_disc=entry is not None,
                          local_exports=[dict(width=r['Width'], height=r['Height'], bpp=r['BitsPerPixel'],
                                              pixel_offset=r['PixelOffset'], pixel_bytes=r['PixelBytes'])
                                         for r in images if r['File'] == source and r['Entry'] == name])
            if entry:
                raw = decompress(data, entry)
                record.update(decoded_bytes=len(raw), entry_offset=hex(entry.offset))
            records.append(record)
    title = (ROOT / 'unpacked/japan/TITLE.BIN').read_bytes()
    sen = (ROOT / 'unpacked/japan/SEN/SEN_DATA.DAT').read_bytes()
    cn = (ROOT / 'work/fonts/chinese/font-16x14-cn.bin').read_bytes()
    font_size = 1377 * 28
    built_title_path = ROOT / 'work/build/japan/TITLE.BIN'
    built_title = built_title_path.read_bytes() if built_title_path.exists() else title
    font = dict(original_title_copy_equals_sen=title[0x68800:0x68800+font_size] == sen[0xE000:0xE000+font_size],
                title_font_offset='0x68800', built_title_exists=built_title_path.exists(),
                built_title_font_equals_chinese=built_title[0x68800:0x68800+font_size] == cn,
                built_title_font_equals_original=built_title[0x68800:0x68800+font_size] == title[0x68800:0x68800+font_size],
                title_code_table_equals_sen=title[0x82BC:0x82BC+2754] == (ROOT / 'unpacked/japan/SEN.BIN').read_bytes()[0x630E8:0x630E8+2754])
    name_paths = sorted((ROOT / 'unpacked/japan/SEN').glob('B*/B*_01.DAT'))
    from PIL import Image, ImageDraw
    sheet = Image.new('RGB', (430, max(1, len(name_paths)) * 22), '#404040')
    draw = ImageDraw.Draw(sheet)
    name_records = []
    for i, path in enumerate(name_paths):
        raw = path.read_bytes()[:576]
        pixels = bytes(c for b in raw for c in (b >> 4, b & 15))
        image = Image.frombytes('L', (72, 16), bytes(255 if c else 0 for c in pixels))
        sheet.paste(image, (220, i * 22))
        draw.text((3, i * 22), path.relative_to(ROOT / 'unpacked/japan').as_posix(), fill='white')
        name_records.append(dict(file=path.relative_to(ROOT / 'unpacked/japan').as_posix(),
                                 indices=sorted(set(pixels)), bytes=len(raw)))
    sheet.save(out / 'original-enemy-name-strips.png')
    report = dict(image_layouts=records, title_font=font, raw_enemy_name_strips=name_records)
    (out / 'image-font-coverage.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(layouts=records, title_font=font, enemy_name_strips=len(name_records)), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
