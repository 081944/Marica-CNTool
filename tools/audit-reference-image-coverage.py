"""Compare retained image windows with the locally pinned Korean scripts.

Reads source with AST, never imports or executes reference build scripts.
Counts writable windows, rather than preview files or rendered combinations.
Run check-localization-images.py separately for original-byte verification.
"""
from __future__ import annotations

import ast
from collections import Counter
import csv
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.lha_codec import decompress, find_entry

REF = ROOT/'work/audio/reference/hospi0-marica-kr'


def literal(script, name):
    tree = ast.parse((REF/'tools'/script).read_text(encoding='utf-8-sig'))
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == name:
                if isinstance(node.value, ast.Dict):
                    return {ast.literal_eval(k): None for k in node.value.keys}
                if isinstance(node.value, ast.BinOp) and isinstance(node.value.op, ast.Mult):
                    return ast.literal_eval(node.value.left)*ast.literal_eval(node.value.right)
                return ast.literal_eval(node.value)
    raise ValueError(f'No literal assignment: {script}:{name}')


def read(path):
    with (ROOT/path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def main():
    current = []
    for r in read('work/imageori/manifests/image-manifest.csv'):
        current.append(dict(source=r['File'], entry=r['Entry'], offset=int(r['PixelOffset'],0),
                            width=int(r['Width']), height=int(r['Height']), bpp=int(r['BitsPerPixel']),
                            indexed=r['IndexedPng'], manifest='normal'))
    for r in read('work/imageori/manifests/supplemental-image-manifest.csv'):
        current.append(dict(source=r['source'], entry=r['entry'], offset=int(r['offset']),
                            width=int(r['width']), height=int(r['height']), bpp=int(r['bpp']),
                            indexed=r['indexed'], manifest='supplemental'))
    key = lambda r: tuple(r[n] for n in ('source','entry','offset','width','height','bpp'))
    bykey = {key(r):r for r in current}
    assert len(bykey) == len(current), 'Duplicate local pixel windows'
    expected = []

    def add(group, script, source, entry, offset, w, h, bpp):
        expected.append(dict(group=group, script=script, source=source, entry=entry,
                             offset=offset, width=w, height=h, bpp=bpp))

    add('title','title_logo.py','TITLE.BIN','TITL_WK.DT',literal('title_logo.py','LOGO'),320,128,8)
    backup = decompress((ROOT/'unpacked/japan/TITLE.BIN').read_bytes(),
                        find_entry((ROOT/'unpacked/japan/TITLE.BIN').read_bytes(),'TITL_WK1.DT'))
    add('backup','backup_msg.py','TITLE.BIN','TITL_WK1.DT',38400,320,(len(backup)-38400)*2//320,4)
    names = sorted((ROOT/'unpacked/japan/SEN').glob('B*/B*_01.DAT'))
    for path in names:
        add('enemy_names','battle_names.py',path.relative_to(ROOT/'unpacked/japan').as_posix(),'',0,72,16,4)
    for i in range(len(literal('battle_ui.py','MENU'))):
        add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',i*0x480,64,18,8)
    for i in range(len(literal('battle_ui.py','NAMES'))):
        add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',0x1e00+i*0x300,32,16,8)
    for i in range(len(literal('battle_ui.py','PSI_PRE'))):
        add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',0x2e20+i*0x280,40,16,8)
    add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',0x2ba0,40,16,8)
    for i in range(len(literal('battle_ui.py','ITEM_PRE'))):
        add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',0x4020+i*0x200,32,16,8)
    add('battle_ui','battle_ui.py','SEN/SEN_DATA.DAT','CMD_DATA.DAT',0x3d20,48,16,8)
    opening = (ROOT/'unpacked/japan/LAST/O01.D').read_bytes()
    for entry in literal('opening.py','NAMES'):
        raw = decompress(opening,find_entry(opening,entry))
        add('opening_names','opening.py','LAST/O01.D',entry,len(raw)-3456,144,48,4)
    for entry in literal('opening.py','CREDITS'):
        add('opening_credits','opening.py','LAST/O01.D',entry,0,320,240,8)
    add('secondary_title','opening.py','LAST/O01.D','OP_30_WK.DT',literal('opening.py','T_OFF'),320,240,8)
    for row in expected:
        match = bykey.get(key(row))
        row['covered'] = match is not None
        row['indexed'] = match['indexed'] if match else None
        row['file_exists'] = bool(match and (ROOT/match['indexed']).is_file())
    reference_keys = {key(r) for r in expected}
    assert len(reference_keys) == len(expected)
    extra = [r for r in current if key(r) not in reference_keys]
    missing = [r for r in expected if not r['covered'] or not r['file_exists']]
    manifest = json.loads((REF/'manifest.json').read_text(encoding='utf-8'))
    summary = dict(local_windows=len(current), normal_windows=sum(r['manifest']=='normal' for r in current),
                   supplemental_windows=sum(r['manifest']=='supplemental' for r in current),
                   reference_windows=len(expected), reference_covered=len(expected)-len(missing),
                   missing=len(missing), additional_local_windows=len(extra),
                   reference_groups=dict(Counter(r['group'] for r in expected)))
    report = dict(reference_repository=manifest['repository'],reference_commit=manifest['commit'],
                  counting_unit='writable pixel window, not PNG file or display combination',
                  reference_scripts_executed=False,summary=summary,reference_windows=expected,
                  additional_local_windows=extra,missing=missing)
    out = ROOT/'work/reference-comparison'
    out.mkdir(parents=True,exist_ok=True)
    (out/'image-coverage-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    if missing:
        raise SystemExit('Missing reference windows; see image-coverage-audit.json')


if __name__ == '__main__':
    main()
