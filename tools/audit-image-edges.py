"""Read-only edge/palette diagnostic; does not alter imageori or imageedit."""
from __future__ import annotations
import csv
import hashlib
import json
import struct
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.lha_codec import decompress,find_entry,crc16


def independent_decode(data,size,fill=None):
    if fill is None:
        ring=bytearray(b''.join(bytes([i])*13 for i in range(256)))
        ring+=bytes(range(256))+bytes(range(255,-1,-1))+bytes(128)+b' '*110+bytes(18)
    else:ring=bytearray([fill])*4096
    written=bytearray(4096);cursor=4078;p=0;out=bytearray();unwritten=0
    while len(out)<size:
        flags=data[p];p+=1
        for bit in range(8):
            if flags&(1<<bit):values=[data[p]];p+=1
            else:
                lo,hi=data[p:p+2];p+=2;start=lo|((hi&240)<<4)
                values=None
            for k in range(1 if values is not None else (hi&15)+3):
                if values is not None:v=values[0]
                else:
                    at=(start+k)&4095;unwritten+=not written[at];v=ring[at]
                out.append(v);ring[cursor]=v;written[cursor]=1;cursor=(cursor+1)&4095
            if len(out)>=size:break
    return bytes(out[:size]),unwritten


def main():
    report=json.loads((ROOT/'work/build/image-localization/report.json').read_text(encoding='utf-8'))
    checks=[]
    for group in report['groups']:
        if not group['entry']:continue
        item=dict(source=group['source'],entry=group['entry'])
        for label,root in [('original',ROOT/'unpacked/japan'),('repacked',ROOT/'work/build/image-localization/modules')]:
            blob=(root/group['source']).read_bytes();e=find_entry(blob,group['entry'])
            # LHA level-0 header size excludes its size/checksum bytes. The
            # Korean parser starts at h0+h+2 and reads compressed_size bytes.
            # Calculate from header bytes independently of LhaEntry offsets.
            dp=e.offset+blob[e.offset]+2
            packed=blob[dp:dp+e.compressed_size]
            standard,reads=independent_decode(packed,e.uncompressed_size)
            local=decompress(blob,e)
            zeros,_=independent_decode(packed,e.uncompressed_size,0)
            item[label]=dict(independent_decode_equal=standard==local,
                              header_checksum_valid=e.checksum_ok,
                              crc16_valid=struct.unpack_from('<H',blob,e.offset+22+blob[e.offset+21])[0]==crc16(standard),
                              bytes_differ_from_current_decoder=sum(a!=b for a,b in zip(standard,local)),
                              reads_from_unwritten_ring=reads,
                              bytes_differ_with_zero_seed=sum(a!=b for a,b in zip(standard,zeros)))
        checks.append(item)
    key='OP_07_WK.DT-opening-name-indexed.png'
    paths=[ROOT/'work/imageori/supplemental/LAST/O01.D'/key,
           ROOT/'work/imageedit/supplemental/LAST/O01.D'/key]
    # Exact grayscale values from the Korean reference opening.py PAL table.
    words=(0x7fff,0x739c,0x6b5a,0x6318,0x5ad6,0x4e73,0x4631,0x3def,
           0x35ad,0x2d6b,0x2108,0x18c6,0x1084,0x0842)
    pal=[(55,40,70)]+[((w&31)*8,((w>>5)&31)*8,((w>>10)&31)*8) for w in words]+[(0,0,0)]
    titles=('原日文：PNG 自带索引预览色','原日文：参考姓名牌配色',
            '中文：PNG 自带索引预览色','中文：参考姓名牌配色')
    sheet=Image.new('RGB',(1200,480),'#202832');d=ImageDraw.Draw(sheet)
    f=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',18)
    for i,path in enumerate(paths):
        with Image.open(path) as image:
            direct=image.convert('RGB');semantic=Image.new('RGB',image.size)
            semantic.putdata([pal[v] for v in image.tobytes()])
            for j,view in enumerate((direct,semantic)):
                x,y=j*600,i*240;d.text((x+12,y+10),titles[i*2+j],font=f,fill='white')
                sheet.paste(view.resize((576,192),Image.Resampling.NEAREST),(x+12,y+40))
    out=ROOT/'work/build/reports/image-edge-audit';out.mkdir(parents=True,exist_ok=True)
    sheet.save(out/'palette-comparison.png')
    result=dict(compressed_entries_checked=len(checks),entries=checks,
                indexed_palette_issue='fixed by supplemental reference display palettes; runtime CRAM not captured',
                image_files_modified=False)
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(entries=len(checks),
        original_decode_mismatches=[c for c in checks if not c['original']['independent_decode_equal']],
        original_seed_dependent=sum(bool(c['original']['bytes_differ_with_zero_seed']) for c in checks),
        repacked_seed_dependent=sum(bool(c['repacked']['bytes_differ_with_zero_seed']) for c in checks)),indent=2))
    if any(not c[label]['independent_decode_equal'] or c[label]['reads_from_unwritten_ring']
           or not c[label]['crc16_valid'] or not c[label]['header_checksum_valid']
           for c in checks for label in ('original','repacked')):
        raise SystemExit('Image codec audit failed; inspect report.json')


if __name__=='__main__':main()
