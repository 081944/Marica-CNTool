"""Discover mapped image edits and verify their pixels with independent LZ5."""
from collections import defaultdict
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.lha_codec import find_entry,crc16


def discover_edits():
    edits=[];claimed=set()
    with (ROOT/'work/imageori/manifests/image-manifest.csv').open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            candidates=[ROOT/'work/imageedit'/Path(row[k]).relative_to('work/imageori')
                        for k in ('Png','IndexedPng') if row.get(k)]
            found=[p for p in candidates if p.is_file()]
            if len(found)>1:raise ValueError(f'Multiple edits for one image window: {found}')
            if found:
                p=found[0];claimed.add(p.resolve())
                edits.append(dict(source=row['File'],entry=row['Entry'],offset=int(row['PixelOffset'],0),
                    width=int(row['Width']),height=int(row['Height']),bpp=int(row['BitsPerPixel']),path=str(p)))
    with (ROOT/'work/imageori/manifests/supplemental-image-manifest.csv').open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            p=ROOT/'work/imageedit'/Path(row['indexed']).relative_to('work/imageori')
            if p.is_file():
                claimed.add(p.resolve())
                edits.append(dict(source=row['source'],entry=row['entry'],offset=int(row['offset']),
                    width=int(row['width']),height=int(row['height']),bpp=int(row['bpp']),path=str(p)))
    actual={p.resolve() for p in (ROOT/'work/imageedit').rglob('*.png')}
    if actual!=claimed:raise ValueError(f'Unmapped image edits: {actual-claimed}')
    return edits


def verify_images(read_module,report_path):
    from PIL import Image
    spec=importlib.util.spec_from_file_location('independent_image_audit',ROOT/'tools/audit-image-edges.py')
    audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)
    edits=discover_edits();modules={};decoded={};entries=[];files=[]
    for row in edits:
        source,entry=row['source'],row['entry'];key=(source,entry)
        if source not in modules:modules[source]=read_module(source)
        blob=modules[source]
        if key not in decoded:
            if entry:
                e=find_entry(blob,entry)
                dp=e.offset+blob[e.offset]+2
                packed_len,raw_len=struct.unpack_from('<II',blob,e.offset+7)
                data,unwritten=audit.independent_decode(blob[dp:dp+packed_len],raw_len,0)
                assert not unwritten,f'Unsafe initial-ring reference: {source}:{entry}'
                assert sum(blob[e.offset+2:dp])&255==blob[e.offset+1],f'Header checksum: {source}:{entry}'
                assert crc16(data)==struct.unpack_from('<H',blob,e.offset+22+blob[e.offset+21])[0],f'CRC: {source}:{entry}'
                decoded[key]=data;entries.append(dict(source=source,entry=entry,crc16_valid=True,initial_ring_reads=0))
            else:decoded[key]=blob
        with Image.open(row['path']) as image:
            assert image.mode=='P',f'Release readback expects an indexed image: {row["path"]}'
            pixels=image.tobytes();assert image.size==(row['width'],row['height'])
        if row['bpp']==4:
            assert max(pixels,default=0)<=15
            expected=bytes((pixels[i]<<4)|pixels[i+1] for i in range(0,len(pixels),2))
        else:expected=pixels
        actual=decoded[key][row['offset']:row['offset']+len(expected)]
        assert actual==expected,f'Image pixels differ: {row["path"]}'
        files.append(dict(**row,pixel_sha256=hashlib.sha256(pixels).hexdigest(),verified=True))
    report=dict(images_verified=len(files),source_modules=len(modules),compressed_entries_verified=len(entries),
                entries=entries,files=files)
    report_path=Path(report_path);report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Image readback: {len(files)} PNGs, {len(modules)} modules, {len(entries)} independent LZ5/CRC checks',flush=True)
    return report
