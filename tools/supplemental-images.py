"""Export/import missing UI/name pictures using explicit indexed pixel windows.

Palettes are index previews, not verified game CRAM colours. Edit the -indexed.png
in P mode, retaining its palette. No disc images or release packages are built.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image
from tools.lha_codec import decompress, find_entry, rebuild_with_size, unchanged_outside_entry
from tools.image_codec import bgr555_palette

MANIFEST = ROOT / 'work/imageori/manifests/supplemental-image-manifest.csv'


def layouts():
    result = []
    def add(source, entry, label, offset, w, h, bpp):
        result.append(dict(source=source, entry=entry, label=label, offset=offset,
                           width=w, height=h, bpp=bpp))
    for path in sorted((ROOT / 'unpacked/japan/SEN').glob('B*/B*_01.DAT')):
        add(path.relative_to(ROOT / 'unpacked/japan').as_posix(), '', 'enemy-name', 0, 72, 16, 4)
    source, entry = 'SEN/SEN_DATA.DAT', 'CMD_DATA.DAT'
    for i in range(5): add(source, entry, f'menu-{i}', i*0x480, 64, 18, 8)
    for i in range(3): add(source, entry, f'hero-name-{i}', 0x1E00+i*0x300, 32, 16, 8)
    for i in range(6): add(source, entry, f'psychic-prefix-{i}', 0x2E20+i*0x280, 40, 16, 8)
    add(source, entry, 'psychic-suffix', 0x2BA0, 40, 16, 8)
    for i in range(3): add(source, entry, f'item-prefix-{i}', 0x4020+i*0x200, 32, 16, 8)
    add(source, entry, 'item-suffix', 0x3D20, 48, 16, 8)
    # Backup prompts are a 4bpp plane after an unrelated 160x240 8bpp picture.
    add('TITLE.BIN', 'TITL_WK1.DT', 'backup-prompts', 38400, 320, 963, 4)
    # VDP1 title sprites, matched byte-for-byte against paused menu/start frames.
    add('TITLE.BIN', 'TITL_WK.DT', 'title-copyright', 0x2F800, 320, 32, 8)
    add('TITLE.BIN', 'TITL_WK.DT', 'press-start', 0x32000, 192, 24, 8)
    add('TITLE.BIN', 'TITL_WK.DT', 'new-game-base', 0x33200, 112, 24, 4)
    add('TITLE.BIN', 'TITL_WK.DT', 'new-game-text', 0x33740, 96, 24, 4)
    add('TITLE.BIN', 'TITL_WK.DT', 'new-game-selected', 0x33BC0, 96, 24, 8)
    add('TITLE.BIN', 'TITL_WK.DT', 'continue-base', 0x344C0, 96, 24, 4)
    add('TITLE.BIN', 'TITL_WK.DT', 'continue-text', 0x34940, 96, 24, 8)
    add('TITLE.BIN', 'TITL_WK.DT', 'option-base', 0x35240, 96, 24, 4)
    add('TITLE.BIN', 'TITL_WK.DT', 'option-text', 0x356C0, 96, 24, 8)
    add('TITLE.BIN', 'TITL_WK.DT', 'title-logo-complete', 0x35FC0, 320, 128, 8)
    # Rows 192-255 of the 320x256 logo plate include the Victor publisher mark.
    add('TITLE.BIN', 'TITL_WK.DT', 'title-publisher', 0x46000, 320, 64, 8)
    for number in (7,14,21,28):
        entry = f'OP_{number:02}_WK.DT'
        blob = (ROOT / 'unpacked/japan/LAST/O01.D').read_bytes()
        raw = decompress(blob, find_entry(blob, entry))
        add('LAST/O01.D', entry, 'opening-name', len(raw)-3456, 144, 48, 4)
    add('LAST/O01.D', 'OP_02.CSB', 'opening-credits', 0, 320, 240, 8)
    add('LAST/O01.D', 'OP_30_WK.DT', 'secondary-title', 1200*320, 320, 240, 8)
    return result


def unpack(raw, bpp):
    return raw if bpp == 8 else bytes(v for b in raw for v in (b >> 4, b & 15))


def pack(pixels, bpp):
    if bpp == 8: return pixels
    if any(p > 15 for p in pixels): raise ValueError('4bpp image contains an index above 15')
    return bytes((pixels[i] << 4) | pixels[i+1] for i in range(0,len(pixels),2))


def palette(bpp, row=None):
    """Reference display colours; never interpret an index as brightness."""
    row=row or {};label=row.get('label','')
    colours=[(i,i,i) for i in range(256)]
    if bpp==4:
        words=(0x7fff,0x739c,0x6b5a,0x6318,0x5ad6,0x4e73,0x4631,
               0x3def,0x35ad,0x2d6b,0x2108,0x18c6,0x1084,0x0842)
        colours[:16]=[(40,40,40)]+[((v&31)*8,((v>>5)&31)*8,((v>>10)&31)*8) for v in words]+[(0,0,0)]
        if label=='backup-prompts':
            for i,v in {0:40,4:90,1:248,15:0,2:200,3:150}.items():colours[i]=(v,v,v)
    elif row.get('entry')=='CMD_DATA.DAT':
        for i,c in {0:(28,66,40),1:(248,248,248),13:(77,77,77),14:(144,152,152),
                    15:(40,40,40),31:(0,0,0),35:(248,248,152),62:(72,32,24)}.items():colours[i]=c
    elif label=='title-logo-complete':
        for i,c in {0:(35,45,55),1:(248,248,248),147:(255,160,180),251:(230,40,60)}.items():colours[i]=c
    elif label=='secondary-title':
        colours[0]=(0,0,0);colours[1]=(248,248,248);colours[2]=(128,128,128)
    elif label=='opening-credits':
        colours=[((max(0,64-i)*4,)*3 if i<65 else (255,255,255)) for i in range(256)]
        colours[0]=colours[1]=colours[255]=(255,255,255)
    return [v for colour in colours for v in colour]


def preview_image(image, row, source_blob):
    """Render title VDP1 sprites with their on-disc CRAM; keep P data unchanged."""
    if row['source'] == 'TITLE.BIN' and row['entry'] == 'TITL_WK.DT':
        colours = bgr555_palette(source_blob, offset=0x38200)
        display = image.copy()
        display.putpalette([v for colour in colours for v in colour])
        result = display.convert('RGBA')
        result.putalpha(Image.frombytes('L', image.size,
                                        bytes(0 if v == 0 else 255 for v in image.tobytes())))
        return result, 'preview_original_title_cram; indexed_reference_palette'
    return image.convert('RGB'), 'reference_display_colours_not_live_cram'


def export():
    records = []
    for row in layouts():
        blob = (ROOT / 'unpacked/japan' / row['source']).read_bytes()
        raw = decompress(blob, find_entry(blob,row['entry'])) if row['entry'] else blob
        size = row['width']*row['height']*row['bpp']//8
        window = raw[row['offset']:row['offset']+size]
        if len(window) != size: raise ValueError(f'Image exceeds source: {row}')
        pixels = unpack(window,row['bpp'])
        image = Image.frombytes('P',(row['width'],row['height']),pixels)
        image.putpalette(palette(row['bpp'],row))
        rel = Path('supplemental') / row['source'] / (((row['entry']+'-') if row['entry'] else '')+row['label'])
        target = ROOT / 'work/imageori' / rel
        target.parent.mkdir(parents=True,exist_ok=True)
        indexed = target.with_name(target.name+'-indexed.png')
        image.save(indexed)
        preview, palette_status = preview_image(image, row, blob)
        preview.save(target.with_name(target.name+'.png'))
        records.append(dict(**row,indexed=str(indexed.relative_to(ROOT)).replace('\\','/'),
                            source_window_sha256=hashlib.sha256(window).hexdigest(),
                            palette_status=palette_status))
    MANIFEST.parent.mkdir(parents=True,exist_ok=True)
    with MANIFEST.open('w',encoding='utf-8',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=list(records[0]))
        writer.writeheader(); writer.writerows(records)
    print(f'Exported {len(records)} supplemental indexed pictures: {MANIFEST}')


def import_edits(output):
    with MANIFEST.open(encoding='utf-8-sig',newline='') as handle:
        records=list(csv.DictReader(handle))
    modules, raw_entries, modified = {}, {}, set()
    count=0
    for row in records:
        original=ROOT / row['indexed']
        edited=ROOT / 'work/imageedit' / original.relative_to(ROOT / 'work/imageori')
        if not edited.exists(): continue
        source,entry=row['source'],row['entry']
        pristine=(ROOT / 'unpacked/japan' / source).read_bytes()
        pristine_raw=decompress(pristine,find_entry(pristine,entry)) if entry else pristine
        window_offset=int(row['offset'])
        window_size=int(row['width'])*int(row['height'])*int(row['bpp'])//8
        if hashlib.sha256(pristine_raw[window_offset:window_offset+window_size]).hexdigest() != row['source_window_sha256']:
            raise ValueError(f'Original image layout changed: {source}:{entry}')
        if source not in modules:
            built=output / source
            modules[source]=built.read_bytes() if built.exists() else (ROOT / 'unpacked/japan' / source).read_bytes()
        key=(source,entry)
        if key not in raw_entries:
            blob=modules[source]
            raw_entries[key]=bytearray(decompress(blob,find_entry(blob,entry)) if entry else blob)
        with Image.open(edited) as image, Image.open(original) as old:
            if image.mode != 'P' or image.size != old.size or image.getpalette() != old.getpalette():
                raise ValueError(f'Keep original P mode, size and palette: {edited}')
            patch=pack(image.tobytes(),int(row['bpp']))
        offset=int(row['offset'])
        raw_entries[key][offset:offset+len(patch)]=patch
        modified.add(key); count+=1
    for source,entry in sorted(modified):
        blob=modules[source]
        raw=bytes(raw_entries[source,entry])
        if entry:
            ent=find_entry(blob,entry)
            new,packed=rebuild_with_size(blob,ent,raw)
            if decompress(new,find_entry(new,entry)) != raw: raise ValueError('Image round-trip failed')
            if not unchanged_outside_entry(blob,new,ent):
                raise ValueError('Bytes outside compressed image changed')
        else: new=raw
        if len(new) != len(blob): raise ValueError('Module length changed')
        modules[source]=new
    for source in sorted({source for source,entry in modified}):
        target=output/source; target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(modules[source])
    print(f'Imported {count} edited windows into {len(modules)} modules at {output}')


if __name__ == '__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=('export','import'))
    ap.add_argument('--out',type=Path,default=ROOT / 'work/build/japan')
    args=ap.parse_args()
    export() if args.action == 'export' else import_edits(args.out)
