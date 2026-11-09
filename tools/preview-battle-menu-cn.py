"""Build five isolated Chinese battle-menu image prototypes, without disc output.

Adapted to the layout documented by the Korean battle_ui.py. Retains the
64x18 8bpp windows, transparent index 0, white ink 1 and black outline 31.
Indexed PNG palettes match our supplemental exports; display colours below
are reference screenshot approximations, not a newly captured runtime CRAM.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.lha_codec import decompress, find_entry, rebuild_with_size, unchanged_outside_entry

SOURCE = 'SEN/SEN_DATA.DAT'
ENTRY = 'CMD_DATA.DAT'
LABELS = [('攻撃', '攻击'), ('超能力', '超能力'), ('道具', '道具'),
          ('防御', '防御'), ('逃亡', '逃跑')]
VARIANTS = [('A-simsun', 'A 宋体 14px', 'C:/Windows/Fonts/simsun.ttc', 'plain'),
            ('B-simhei', 'B 黑体加粗 14px', 'C:/Windows/Fonts/simhei.ttf', 'bold')]
W, H = 64, 18
COLOURS = {0: (28, 66, 40), 1: (248, 248, 248), 13: (77, 77, 77),
           14: (144, 152, 152), 15: (40, 40, 40), 31: (0, 0, 0)}


def draw_label(text, font, bold=False):
    chars = []
    for ch in text:
        image = Image.new('L', (32, 32))
        ImageDraw.Draw(image).text((0, 0), ch, font=font, fill=255)
        image = image.point(lambda v: 255 if v >= 128 else 0)
        if bold:
            shifted = Image.new('L', image.size)
            shifted.paste(image, (1, 0))
            image = ImageChops.lighter(image, shifted)
        box = image.getbbox()
        if box is None:
            raise ValueError(f'Empty character: {ch}')
        chars.append(image.crop(box))
    # Spread two-character buttons like the original; three-character words
    # use the same glyph size with a tighter gap. Leave room for the outline.
    gap = 12 if len(chars) == 2 else 2
    width = sum(c.width for c in chars) + gap * (len(chars)-1)
    height = max(c.height for c in chars)
    if width > W-2 or height > H-2:
        raise ValueError(f'Label exceeds its window: {text} {width}x{height}')
    mask = Image.new('L', (W, H))
    x, y = (W-width)//2, (H-height)//2
    for char in chars:
        mask.paste(char, (x, y+height-char.height))
        x += char.width+gap
    ring = mask.filter(ImageFilter.MaxFilter(3))
    pixels = bytes(1 if ink else 31 if edge else 0
                   for ink, edge in zip(mask.tobytes(), ring.tobytes()))
    assert set(pixels) <= {0, 1, 31}
    return pixels


def display(pixels):
    image = Image.new('RGB', (W, H))
    image.putdata([COLOURS.get(v, (v, v, v)) for v in pixels])
    return image


def draw_shaded_label(text, font_path):
    """Rasterize at 8x, retaining original menu indices for grey coverage.

    Supersampling preserves grey coverage around the emboldened glyphs.
    The lower-right offset dark layer stays inside the black outer contour.
    """
    scale = 8
    font = ImageFont.truetype(font_path, 15*scale)
    chars = []
    for ch in text:
        glyph = Image.new('L', (32*scale, 32*scale))
        ImageDraw.Draw(glyph).text((0, 0), ch, font=font, fill=255)
        glyph = glyph.point(lambda v:255 if v>=128 else 0).filter(ImageFilter.MaxFilter(3))
        chars.append(glyph.crop(glyph.getbbox()))
    gap = (12 if len(chars) == 2 else 2)*scale
    width = sum(c.width for c in chars)+gap*(len(chars)-1)
    height = max(c.height for c in chars)
    assert width <= (W-3)*scale and height <= (H-3)*scale
    mask = Image.new('L', (W*scale, H*scale))
    x, y = ((W*scale-width)//(2*scale))*scale, ((H*scale-height)//(2*scale))*scale
    for char in chars:
        mask.paste(char, (x, y+height-char.height))
        x += char.width+gap
    shadow = Image.new('L', mask.size)
    shadow.paste(mask, (5, 5))
    contour = ImageChops.lighter(mask, shadow).filter(ImageFilter.MaxFilter(17))
    coverage = mask.resize((W, H), Image.Resampling.BOX).tobytes()
    darkness = shadow.resize((W, H), Image.Resampling.BOX).tobytes()
    edge = contour.resize((W, H), Image.Resampling.BOX).tobytes()
    result = bytearray(W*H)
    for i, (ink, dark, outer) in enumerate(zip(coverage, darkness, edge)):
        value = 31 if outer >= 72 else 0
        if dark >= 128: value = 15
        if ink >= 160: value = 1
        elif ink >= 80: value = 14
        elif ink >= 24: value = 13
        result[i] = value
    assert set(result) <= {0, 1, 13, 14, 15, 31}
    return bytes(result)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--out-dir', type=Path)
    ap.add_argument('--shaded', action='store_true', help='compare previous B with grey-transition C')
    args = ap.parse_args()
    variants = VARIANTS if not args.shaded else [VARIANTS[1],
        ('C-simhei-shaded', 'C 黑体＋灰阶过渡', 'C:/Windows/Fonts/simhei.ttf', 'shaded')]
    out = (args.out_dir or ROOT/'work/image-prototypes'/
           ('battle-menu-v2' if args.shaded else 'battle-menu-v1')).resolve()
    out.mkdir(parents=True, exist_ok=True)
    original = (ROOT/'unpacked/japan'/SOURCE).read_bytes()
    # Preserve existing text/font work in this isolated module copy.
    built = ROOT/'work/build/japan'/SOURCE
    base = built.read_bytes() if built.exists() else original
    entry = find_entry(base, ENTRY)
    raw = decompress(base, entry)
    original_raw = decompress(original, find_entry(original, ENTRY))
    with (ROOT/'work/imageori/manifests/supplemental-image-manifest.csv').open(
            encoding='utf-8-sig', newline='') as handle:
        rows = {r['label']: r for r in csv.DictReader(handle)
                if r['source'] == SOURCE and r['entry'] == ENTRY}
    label_font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 18)
    small_font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 15)
    sheet = Image.new('RGB', (960, 600), '#202832')
    draw = ImageDraw.Draw(sheet)
    draw.text((24, 16), '战斗菜单中文样稿 · 原尺寸 64×18 · 下方放大 4 倍', font=label_font, fill='white')
    for x, title in zip((24, 344, 664), ('日文原版', *[v[1] for v in variants])):
        draw.text((x, 55), title, font=label_font, fill='#d9e3ef')
    for i, (jp, cn) in enumerate(LABELS):
        y = 98+i*90
        old = original_raw[i*0x480:i*0x480+W*H]
        sheet.paste(display(old).resize((W*4, H*4), Image.Resampling.NEAREST), (24, y))
    reports = []
    for v, (key, title, font_path, style) in enumerate(variants):
        font = ImageFont.truetype(font_path, 14)
        changed = bytearray(raw)
        allowed = set()
        for i, (jp, cn) in enumerate(LABELS):
            pixels = (draw_shaded_label(cn, font_path) if style == 'shaded'
                      else draw_label(cn, font, bold=style == 'bold'))
            offset = i*0x480
            changed[offset:offset+W*H] = pixels
            allowed.update(range(offset, offset+W*H))
            row = rows[f'menu-{i}']
            indexed = ROOT/row['indexed']
            target = out/key/'imageedit'/indexed.relative_to(ROOT/'work/imageori')
            target.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(indexed) as template:
                image = Image.frombytes('P', (W, H), pixels)
                image.putpalette(template.getpalette())
                image.save(target)
                with Image.open(target) as saved:
                    assert saved.mode == 'P' and saved.size == (W, H)
                    assert saved.getpalette() == template.getpalette()
                    assert saved.tobytes() == pixels
            sheet.paste(display(pixels).resize((W*4, H*4), Image.Resampling.NEAREST),
                        (344+v*320, 98+i*90))
        assert all(a == b or i in allowed for i, (a, b) in enumerate(zip(raw, changed)))
        patched, used = rebuild_with_size(base, entry, bytes(changed))
        assert decompress(patched, find_entry(patched, ENTRY)) == changed
        assert len(patched) == len(base)
        assert unchanged_outside_entry(base,patched,entry)
        assert patched[entry.end_offset:] == base[entry.end_offset:]
        dest = out/key/'modules'/SOURCE
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(patched)
        reports.append(dict(variant=key, font=font_path,
                            font_sha256=hashlib.sha256(Path(font_path).read_bytes()).hexdigest(),
                            font_size=15 if style=='shaded' else 14, style=style, packed_bytes=used, slot_bytes=entry.compressed_size,
                            roundtrip_equal=True, outside_windows_unchanged=True,
                            module_bytes=len(patched)))
    draw.text((24, 558), '底色用于预览；颜色参考韩文化截图记录，尚未进行本次游戏内验收。',
              font=small_font, fill='#b9c6d4')
    preview = out/'comparison.png'
    sheet.save(preview)
    report = dict(source=SOURCE, entry=ENTRY, labels=[dict(source=a,chinese=b) for a,b in LABELS],
                  base=str(built if built.exists() else ROOT/'unpacked/japan'/SOURCE),
                  base_sha256=hashlib.sha256(base).hexdigest(),
                  variants=reports, disc_built=False, runtime_verified=False,
                  preview_palette='approximate colours from Korean screenshot records')
    (out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(preview=str(preview), variants=reports, disc_built=False), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
