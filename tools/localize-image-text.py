"""Generate Korean-reference image localizations into work/imageedit.

Uses exact indexed windows and existing Chinese worksheets, validates complete
compressed entries before publishing PNGs, and writes module checks to an
isolated directory. Does not update release modules or build a disc.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.lha_codec import decompress, find_entry, rebuild_with_size, unchanged_outside_entry

REPORT = ROOT/'work/build/image-localization'
SIMSUN = 'C:/Windows/Fonts/simsun.ttc'
HEI = 'C:/Windows/Fonts/simhei.ttf'
KAI = 'C:/Windows/Fonts/simkai.ttf'


def name_card(text,actor):
    """Keep a common 8x canvas through emboldening, outline and downsampling."""
    scale=8
    hi=Image.new('L',(144*scale,48*scale))
    for value,y,size in ((text,2,19),('配音  '+actor,27,16)):
        font=ImageFont.truetype(SIMSUN,size*scale)
        box=font.getbbox(value)
        width,height=box[2]-box[0],box[3]-box[1]
        assert width<=140*scale and height<=20*scale
        # Anchor once on the final canvas, not to separately cropped and
        # independently rescaled character boxes.
        x=((144*scale-width)//(2*scale))*scale
        ImageDraw.Draw(hi).text((x-box[0],y*scale-box[1]),value,font=font,fill=255)
    body=hi.point(lambda v:255 if v>=128 else 0).filter(ImageFilter.MaxFilter(7))
    outer=body.filter(ImageFilter.MaxFilter(25))
    cov=body.resize((144,48),Image.Resampling.BOX).tobytes()
    edge=outer.resize((144,48),Image.Resampling.BOX).tobytes()
    return bytes(1 if v>=217 else max(2,min(14,round(15-v/217*14))) if v>=21 and e>=128
                 else 15 if e>=128 else 0 for v,e in zip(cov,edge))


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ink(text, size, font=SIMSUN, bold=False, gap=0, smooth=False):
    s = 8 if smooth else 1
    f = ImageFont.truetype(font, size*s)
    parts = []
    for ch in text:
        if ch == ' ':
            parts.append(Image.new('L', (max(1,size//2)*s, size*s)))
            continue
        im = Image.new('L', (size*s*3, size*s*3))
        ImageDraw.Draw(im).text((0,0), ch, font=f, fill=255)
        if not smooth: im = im.point(lambda v: 255 if v>=110 else 0)
        if bold:
            sh = Image.new('L',im.size); sh.paste(im,(s,0))
            im = ImageChops.lighter(im,sh)
        box = im.getbbox()
        if not box: raise ValueError(f'Empty glyph: {ch}')
        parts.append(im.crop(box))
    w = sum(p.width for p in parts)+gap*s*(len(parts)-1)
    h = max(p.height for p in parts)
    assert w>0
    out = Image.new('L',(w,h));x=0
    for p in parts:
        out.paste(p,(x,h-p.height));x+=p.width+gap*s
    if smooth: out=out.resize((max(1,(w+4)//8),max(1,(h+4)//8)),Image.Resampling.BOX)
    return out


def mask_at(text, w, h, size, font=SIMSUN, bold=False, gap=0, smooth=False, x=None, y=None):
    shape = ink(text,size,font,bold,gap,smooth)
    if shape.width>w-2 or shape.height>h-2:
        raise ValueError(f'Text does not fit {w}x{h}: {text} ({shape.size})')
    x=(w-shape.width)//2 if x is None else x
    y=(h-shape.height)//2 if y is None else y
    if min(x,y)<0 or x+shape.width>w or y+shape.height>h:
        raise ValueError(f'Text outside canvas: {text}')
    out=Image.new('L',(w,h));out.paste(shape,(x,y));return out


def outline(mask, body=1, edge=31):
    expanded=mask.filter(ImageFilter.MaxFilter(3))
    return bytes(body if v>=110 else edge if e>=110 else 0
                 for v,e in zip(mask.tobytes(),expanded.tobytes()))


def title_label_pixels(text, w, h, style, size):
    """Draw a title-menu VDP1 label in its native index scheme.

    Dark 4bpp labels use one solid ink index; selected 8bpp labels keep the
    original white body / grey edge / black outline; the start prompt reuses
    the sprite's yellow-to-orange strike with a red outline.
    """
    smooth=style=='selected'
    while size>8:
        shape=ink(text,size,HEI,bold=True,gap=1,smooth=smooth)
        if shape.width<=w-4 and shape.height<=h-4: break
        size-=1
    else: raise ValueError(f'Title label does not fit {w}x{h}: {text}')
    canvas=Image.new('L',(w,h))
    x=(w-shape.width)//2;y=(h-shape.height)//2
    canvas.paste(shape,(x,y))
    values=canvas.tobytes()
    if style=='dark':
        return bytes(15 if v>=128 else 0 for v in values)
    body=bytes(255 if v>=(60 if smooth else 128) else 0 for v in values)
    ring=Image.frombytes('L',(w,h),body).filter(ImageFilter.MaxFilter(3)).tobytes()
    if style=='selected':
        return bytes(1 if v>=170 else 28 if v>=60 else 255 if r else 0
                     for v,r in zip(values,ring))
    gradient=(48,48,51,51,52,52,56,64,92)
    result=bytearray(w*h)
    for row in range(h):
        t=min(1,max(0,(row-y)/max(1,shape.height-1)))
        ink_index=gradient[round(t*(len(gradient)-1))]
        for col in range(w):
            i=row*w+col
            result[i]=ink_index if values[i]>=128 else 132 if ring[i] else 0
    return bytes(result)


def main():
    global REPORT
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--imageedit',type=Path,default=ROOT/'work/imageedit')
    ap.add_argument('--refresh-generated',action='store_true',
                    help='refresh only unchanged PNGs recorded by the previous report')
    ap.add_argument('--only-credits',action='store_true',
                    help='refresh the five opening-credits captions without touching other artwork')
    ap.add_argument('--only-title',action='store_true',
                    help='write only the title-menu VDP1 labels, leaving existing artwork untouched')
    args=ap.parse_args()
    if args.only_credits:
        REPORT=REPORT/'credits-font-refresh'
    if args.only_title:
        REPORT=REPORT/'title-menu'
    output=args.imageedit.resolve(); REPORT.mkdir(parents=True,exist_ok=True)
    prior={}
    if (REPORT/'report.json').exists():
        prior={str(Path(p['target']).resolve()):p['sha256'] for p in
               json.loads((REPORT/'report.json').read_text(encoding='utf-8'))['files']}
    supp=load_module('cn_supp',ROOT/'tools/supplemental-images.py')
    preview=load_module('cn_menu',ROOT/'tools/preview-battle-menu-cn.py')
    items={}
    for r in rows(ROOT/'work/imageori/manifests/supplemental-image-manifest.csv'):
        items[(r['source'],r['entry'],r['label'])]=dict(r,offset=int(r['offset']),width=int(r['width']),
                   height=int(r['height']),bpp=int(r['bpp']))
    for r in rows(ROOT/'work/imageori/manifests/image-manifest.csv'):
        if r['File']=='LAST/O01.D':
            items[(r['File'],r['Entry'],'credits')]=dict(source=r['File'],entry=r['Entry'],
                label='credits',offset=int(r['PixelOffset'],0),width=int(r['Width']),height=int(r['Height']),
                bpp=int(r['BitsPerPixel']),indexed=r['IndexedPng'])
    planned=[]; pending=[]
    def add(key,pixels,text,settings):
        r=items[key]; assert len(pixels)==r['width']*r['height']
        assert max(pixels)<(1<<r['bpp'])
        planned.append(dict(row=r,pixels=pixels,text=text,settings=settings))
    def old(key):
        with Image.open(ROOT/items[key]['indexed']) as im:return im.tobytes()
    translations={}
    for line in (ROOT/'work/translation/events/SEN_SEN_DATA.DAT.txt').read_text(encoding='utf-8-sig').splitlines():
        m=re.match(r'\[\d+\] @0x([0-9a-fA-F]+).*?\|([^|]*)\|([^|]*)$',line)
        if m:translations[int(m[1],16)]=(m[2].strip(),m[3].strip())
    # Enemy records are sparse: use the native record offset, never enumerate
    # the 52 file names as consecutive enemy IDs.
    for key,r in items.items():
        if r['label']!='enemy-name':continue
        number=int(re.search(r'B(\d+)_01',r['source'])[1])
        offset=0x19030+(number-1)*0x50
        source,text=translations[offset]
        if not text:raise ValueError(f'Missing enemy translation at {offset:x}')
        size=12;shape=ink(text,size);native_width=shape.width
        if native_width>84:raise ValueError(f'Enemy needs a separate layout decision: {text}')
        if shape.width>70:
            shape=shape.resize((70,shape.height),Image.Resampling.BOX).point(lambda v:255 if v>=96 else 0)
        assert shape.height<=13
        m=Image.new('L',(72,16));m.paste(shape,(1,2))
        add(key,bytes(1 if p else 0 for p in m.tobytes()),dict(source=source,chinese=text,
            worksheet='work/translation/events/SEN_SEN_DATA.DAT.txt',offset=f'0x{offset:06x}'),
            dict(font=SIMSUN,size=size,native_ink_width=native_width,fitted_ink_width=shape.width))
    ui_source='SEN/SEN_DATA.DAT';ui_entry='CMD_DATA.DAT'
    for i,(jp,cn) in enumerate(preview.LABELS):
        add((ui_source,ui_entry,f'menu-{i}'),preview.draw_shaded_label(cn,HEI),
            dict(source=jp,chinese=cn),dict(font=HEI,size=15,style='grey-transition'))
    for i,text in enumerate(('玛丽卡','明','卡娜美')):
        # Use the same 12px bitmap strike as the main Chinese font. Three
        # characters need a narrow form to fit the original 32px HUD cell.
        shape=ink(text,12)
        native_width=shape.width
        if shape.width>30:
            shape=shape.resize((30,shape.height),Image.Resampling.BOX).point(lambda v:255 if v>=96 else 0)
        assert shape.height<=14
        m=Image.new('L',(32,16));m.paste(shape,((32-shape.width)//2,(16-shape.height)//2))
        add((ui_source,ui_entry,f'hero-name-{i}'),outline(m,35,62),text,
            dict(font=SIMSUN,size=12,native_ink_width=native_width,fitted_ink_width=shape.width))
    # Each common suffix is laid out at the same absolute x for every prefix.
    for category,prefixes,suffix,cut in [('psychic',('攻击','恢复','上升','下降','吸收','反射'),'超能力',40),
                                          ('item',('攻击','恢复','上升'),'道具',32)]:
        shared=None
        for i,text in enumerate(prefixes):
            canvas=Image.new('L',(80,16))
            left=ink(text,12);right=ink(suffix,12)
            assert left.width<=cut-2 and right.width<=80-cut-2
            canvas.paste(left,(cut-2-left.width,(16-left.height)//2))
            canvas.paste(right,(cut+(80-cut-right.width)//2,(16-right.height)//2))
            full=Image.frombytes('L',(80,16),outline(canvas))
            a=full.crop((0,0,cut,16)).tobytes();b=full.crop((cut,0,80,16)).tobytes()
            if shared is not None:assert b==shared,'Shared suffix differs'
            shared=b
            add((ui_source,ui_entry,f'{category}-prefix-{i}'),a,text,dict(font=SIMSUN,size=12))
        add((ui_source,ui_entry,f'{category}-suffix'),shared,suffix,dict(font=SIMSUN,size=12))
    # Original character and actor strings were checked on the native cards.
    cards=[(7,'神崎まりか','神崎玛丽卡','宮村優子','宫村优子'),
           (14,'金本あきら','金本明','永島由子','永岛由子'),
           (21,'東堂かなめ','东堂卡娜美','渡辺久美子','渡边久美子'),
           (28,'真実の人','真实之人','堀秀行','堀秀行')]
    for n,jp,text,actor_jp,actor in cards:
        pixels=name_card(text,actor)
        add(('LAST/O01.D',f'OP_{n:02}_WK.DT','opening-name'),pixels,
            dict(source=[jp,actor_jp],chinese=[text,'配音',actor]),
            dict(font=SIMSUN,sizes=[19,16],sampling=8,embolden_radius=0.375,outline_radius=1.5))
    # RAM prompts: 11 blocks in one plane. Preserve icons, grid, MARICA_ lines.
    key=('TITLE.BIN','TITL_WK1.DT','backup-prompts');r=items[key]
    plane=bytearray(old(key));original_plane=bytes(plane)
    A=['扩展卡内存尚未初始化。','请初始化扩展卡内存后','重试。']
    B=['主机内存及扩展卡内存','存储空间不足。','请整理存档数据后','重试。']
    C=['主机内存存储空间不足。','请整理存档数据后重试。']
    D=['主机内存尚未初始化。','请初始化主机内存后重试。']
    E=['扩展卡内存存储空间','不足。','请整理存档数据后重试。']
    F=['主机内存及扩展卡内存','尚未初始化。','请初始化主机内存及','扩展卡内存后重试。']
    G1=['主机内存中的数据',None,'数据已损坏，','无法使用。','请删除数据后重试。']
    G2=['扩展卡内存中的数据',None,'数据已损坏，','无法使用。','请删除数据后重试。']
    blocks=[(7,52,A),(104,163,B),(194,225,C),(236,281,A),(294,325,D),(386,417,D),
            (428,473,E),(485,544,F),(583,614,C),(772,853,G1),(868,949,G2)]
    for y0,y1,lines in blocks:
        icons=[x for x in range(320) if any(plane[y*320+x] in (2,3) for y in range(y0,y1+1))]
        icx=max(icons)+2 if icons else 0
        active=[y for y in range(y0,y1+1) if any(plane[y*320+x] in (1,15) for x in range(icx,320))]
        segs=[]
        for y in active:
            if not segs or y>segs[-1][-1]+1:segs.append([y])
            else:segs[-1].append(y)
        if len(segs)==len(lines):ranges=[(s[0],s[-1]) for s in segs]
        else:
            h=(y1-y0+1)/len(lines)
            ranges=[(y0+round(k*h),y0+round((k+1)*h)-1) for k in range(len(lines))]
        for (top,bottom),text in zip(ranges,lines):
            if text is None:continue
            xs=[x for x in range(icx,320) if any(plane[y*320+x]==1 for y in range(top,bottom+1))]
            x0=min(xs)
            for y in range(top,bottom+1):
                for x in range(max(icx,x0-1),320):plane[y*320+x]=0 if y0>=700 else (4 if x%2==0 else 0)
            shape=ink(text,12);assert shape.width+x0+1<=320
            canvas=Image.new('L',(320,bottom-top+1));assert shape.height<=canvas.height-2
            canvas.paste(shape,(x0,(canvas.height-shape.height)//2))
            pixels=outline(canvas,1,15)
            for y in range(canvas.height):
                for x in range(max(icx,x0-1),320):
                    v=pixels[y*320+x]
                    if v:plane[(top+y)*320+x]=v
    # Icons and the untouched filename line must survive byte-for-byte.
    for i,v in enumerate(original_plane):
        if v in (2,3):assert plane[i]==v
    add(key,bytes(plane),[lines for _,_,lines in blocks],dict(font=SIMSUN,size=12,blocks=11))
    # Shared subtitle shape; preserve the main MARICA logo and wave ornaments.
    text='真实世界';glyph=ink(text,22,HEI,bold=True,gap=4,smooth=True)
    for label,entry,bounds,colours in [('title-logo-complete','TITL_WK.DT',(94,79,236,103),(1,147,251)),
                                      ('secondary-title','OP_30_WK.DT',(89,134,230,160),(1,2,0))]:
        source='TITLE.BIN' if entry=='TITL_WK.DT' else 'LAST/O01.D'
        key=(source,entry,label);r=items[key];im=Image.frombytes('L',(r['width'],r['height']),old(key))
        x0,y0,x1,y1=bounds;canvas=Image.new('L',(x1-x0,y1-y0))
        assert glyph.width<=canvas.width-2 and glyph.height<=canvas.height-2
        canvas.paste(glyph,((canvas.width-glyph.width)//2,(canvas.height-glyph.height)//2))
        white,grey,edge=colours;out=canvas.filter(ImageFilter.MaxFilter(3))
        bg=0 if source=='TITLE.BIN' else 1
        pixels=bytes(white if v>=176 else grey if v>=64 else edge if e>=64 else bg
                     for v,e in zip(canvas.tobytes(),out.tobytes()))
        im.paste(Image.frombytes('L',canvas.size,pixels),(x0,y0))
        add(key,im.tobytes(),dict(source='真実の世界',chinese=text),dict(font=HEI,size=22,
            palette_note='reference indices; secondary title requires runtime colour review'))
    # Preserve official staff-name pixels. Localize role captions only, avoiding
    # guessed kanji or new pronunciations for names already legible in Chinese.
    credits={
        'OP_02.CSB':[((50,46,140,79),'企划',25)],
        'OP_08.CSB':[((30,56,144,105),'角色设计',22),((56,146,145,178),'音乐',25)],
        'OP_15.CSB':[((25,98,145,131),'程序',18)],
        'OP_22.CSB':[((25,99,160,133),'CG设计',18)],
        'OP_29.CSB':[((48,119,140,148),'导演',25)]}
    for entry,changes in credits.items():
        key=('LAST/O01.D',entry,'opening-credits' if entry=='OP_02.CSB' else 'credits')
        im=Image.frombytes('L',(320,240),old(key))
        for (x0,y0,x1,y1),text,size in changes:
            # Native role captions are a square, heavy bitmap strike, unlike
            # the thin Song type used by the first generated draft.
            mask=mask_at(text,x1-x0,y1-y0,size,HEI,bold=True)
            pixels=bytes(64 if v else 255 for v in mask.tobytes())
            im.paste(Image.frombytes('L',mask.size,pixels),(x0,y0))
        add(key,im.tobytes(),dict(chinese=[c[1] for c in changes],staff_names='original pixels retained'),
            dict(font=HEI,ink_index=64,background_index=255))
    # Title menu sprites: VDP1 windows added by supplemental-images.py.
    # The copyright line and Victor publisher mark stay in their original form.
    title_labels=[('new-game-text','新游戏','dark',16),
                  ('new-game-selected','新游戏','selected',16),
                  ('continue-base','继续游戏','dark',16),
                  ('continue-text','继续游戏','selected',16),
                  ('option-base','选项','dark',16),
                  ('option-text','选项','selected',16),
                  ('press-start','按START键开始','gradient',20)]
    for label,text,style,size in title_labels:
        key=('TITLE.BIN','TITL_WK.DT',label);r=items[key]
        add(key,title_label_pixels(text,r['width'],r['height'],style,size),
            dict(chinese=text,source={'new-game-text':'New Game','new-game-selected':'New Game',
                                      'continue-base':'Continue','continue-text':'Continue',
                                      'option-base':'Option','option-text':'Option',
                                      'press-start':'Press Start Button'}[label]),
            dict(font=HEI,size=size,style=style,palette='native title VDP1 indices'))
    if args.only_credits:
        planned=[p for p in planned if p['row']['label'] in ('credits','opening-credits')]
    # Verify whole entries, including every edit sharing a compressed slot.
    groups=defaultdict(list)
    for p in planned:groups[(p['row']['source'],p['row']['entry'])].append(p)
    checked_modules={};group_reports=[];accepted=[]
    for (source,entry_name),edits in groups.items():
        if source not in checked_modules:
            built=ROOT/'work/build/japan'/source
            checked_modules[source]=built.read_bytes() if built.exists() else (ROOT/'unpacked/japan'/source).read_bytes()
        base=checked_modules[source]
        ent=find_entry(base,entry_name) if entry_name else None
        raw=decompress(base,ent) if ent else base
        changed=bytearray(raw);windows=[]
        for p in edits:
            r=p['row'];data=supp.pack(p['pixels'],r['bpp']);start=r['offset']
            assert len(data)==r['width']*r['height']*r['bpp']//8
            changed[start:start+len(data)]=data;windows.append((start,start+len(data)))
        assert len(changed)==len(raw)
        assert all(a==b or any(lo<=i<hi for lo,hi in windows) for i,(a,b) in enumerate(zip(raw,changed)))
        try:
            if ent:
                patched,used=rebuild_with_size(base,ent,bytes(changed))
                assert decompress(patched,find_entry(patched,entry_name))==changed
                assert unchanged_outside_entry(base,patched,ent)
                assert patched[ent.end_offset:]==base[ent.end_offset:]
            else:patched,used=bytes(changed),len(changed)
        except ValueError as exc:
            pending.append(dict(source=source,entry=entry_name,windows=len(edits),reason=str(exc)))
            continue
        assert len(patched)==len(base)
        checked_modules[source]=patched;accepted.extend(edits)
        if entry_name: print(f'Validated {source}:{entry_name}: {used}/{ent.compressed_size} bytes',flush=True)
        group_reports.append(dict(source=source,entry=entry_name,windows=len(edits),packed_bytes=used,
                                  slot_bytes=ent.compressed_size if ent else None,roundtrip_equal=True,
                                  outside_windows_unchanged=True,
                                  base_sha256=hashlib.sha256(base).hexdigest(),
                                  patched_sha256=hashlib.sha256(patched).hexdigest()))
    if args.only_title:
        labels={row[0] for row in title_labels}
        accepted=[p for p in accepted if p['row']['label'] in labels]
    # Existing different artwork is protected. Re-running identical output is safe.
    for p in accepted:
        r=p['row'];original=ROOT/r['indexed'];relative=original.relative_to(ROOT/'work/imageori')
        target=output/relative
        with Image.open(original) as template:
            image=Image.frombytes('P',(r['width'],r['height']),p['pixels']);image.putpalette(template.getpalette())
        if target.exists():
            with Image.open(target) as current:
                if current.mode!='P' or current.size!=image.size or current.tobytes()!=image.tobytes() or current.getpalette()!=image.getpalette():
                    generated_hash=hashlib.sha256(current.tobytes()).hexdigest()
                    refresh_ok=(args.refresh_generated and current.mode=='P' and current.size==image.size
                                and current.getpalette()==image.getpalette()
                                and generated_hash==prior.get(str(target.resolve())))
                    if not refresh_ok and args.refresh_generated and r['label'] in ('credits','opening-credits'):
                        # The previous report can point at an isolated sample.
                        # A clean tracked PNG is still a safe refresh baseline.
                        rel=target.relative_to(ROOT).as_posix()
                        committed=subprocess.run(['git','show',f'HEAD:{rel}'],cwd=ROOT,
                                                 capture_output=True,check=False)
                        refresh_ok=(committed.returncode==0 and current.mode=='P'
                                    and current.size==image.size and current.getpalette()==image.getpalette()
                                    and target.read_bytes()==committed.stdout)
                    if not refresh_ok:raise ValueError(f'Existing artwork differs; preserving: {target}')
        p['target']=str(target);p['sha256']=hashlib.sha256(image.tobytes()).hexdigest()
        p['palette_sha256']=hashlib.sha256(bytes(image.getpalette())).hexdigest()
    for p in accepted:
        r=p['row'];target=Path(p['target']);target.parent.mkdir(parents=True,exist_ok=True)
        with Image.open(ROOT/r['indexed']) as template:
            image=Image.frombytes('P',(r['width'],r['height']),p['pixels']);image.putpalette(template.getpalette());image.save(target)
        with Image.open(target) as saved:assert saved.mode=='P' and saved.tobytes()==p['pixels']
    for source,data in checked_modules.items():
        path=REPORT/'modules'/source;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    report=dict(generated=len(accepted),planned=len(planned),pending=pending,groups=group_reports,
                files=[{k:v for k,v in p.items() if k!='pixels'} for p in accepted],
                disc_built=False,runtime_verified=False,
                fonts={path:hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in (SIMSUN,HEI,KAI)},
                not_processed='10 additional newspaper/ending windows outside the Korean scripts; removed test artwork not regenerated')
    (REPORT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    previews(accepted)
    print(json.dumps(dict(generated=len(accepted),planned=len(planned),pending=pending,output=str(output)),ensure_ascii=False,indent=2))


def previews(accepted):
    """Render correct semantic colours rather than the index-only PNG palette."""
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',15)
    buckets=defaultdict(list)
    for p in accepted:
        r=p['row'];label=r['label']
        group=('enemy-names' if label=='enemy-name' else 'battle-ui' if r['entry']=='CMD_DATA.DAT'
               else 'opening-names' if label=='opening-name' else 'backup' if label=='backup-prompts'
               else 'titles' if 'title' in label else 'credits')
        def rgb(pixels):
            image=Image.new('RGB',(r['width'],r['height']))
            if group=='enemy-names':pal={0:(35,45,55),1:(255,255,255)}
            elif group=='battle-ui':pal={0:(28,66,40),1:(248,248,248),13:(77,77,77),14:(144,152,152),15:(40,40,40),31:(0,0,0),35:(248,248,152),62:(72,32,24)}
            elif group=='opening-names':pal={0:(70,40,90),1:(255,255,255),15:(0,0,0),**{i:(max(0,255-i*16),)*3 for i in range(2,15)}}
            elif group=='backup':pal={0:(40,40,40),4:(90,90,90),1:(255,255,255),15:(0,0,0),2:(200,200,200),3:(150,150,150)}
            elif group=='credits':pal={255:(255,255,255),64:(0,0,0)}
            elif r['label']=='secondary-title':pal={1:(255,255,255),0:(0,0,0),2:(128,128,128)}
            else:pal={0:(35,45,55),1:(255,255,255),147:(255,160,180),251:(230,40,60)}
            image.putdata([pal.get(v,(v,v,v)) for v in pixels]);return image
        with Image.open(ROOT/r['indexed']) as original:before=rgb(original.tobytes())
        after=rgb(p['pixels']);scale=3 if r['width']<200 else 2 if r['height']<500 else 1
        w,h=r['width']*scale,r['height']*scale
        card=Image.new('RGB',(w*2+12,h+24),'#26303b');draw=ImageDraw.Draw(card)
        draw.text((0,0),f"{r['source']} / {r['entry'] or r['label']} / {label}",font=font,fill='white')
        card.paste(before.resize((w,h),Image.Resampling.NEAREST),(0,24))
        card.paste(after.resize((w,h),Image.Resampling.NEAREST),(w+12,24));buckets[group].append(card)
    for group,cards in buckets.items():
        # Paginate long lists for inspection, preserving legible pixel scales.
        for page in range((len(cards)+15)//16):
            block=cards[page*16:(page+1)*16]
            image=Image.new('RGB',(max(c.width for c in block),sum(c.height+8 for c in block)),'#26303b');y=0
            for card in block:image.paste(card,(0,y));y+=card.height+8
            image.save(REPORT/f'{group}-{page+1:02}.png')


if __name__=='__main__':main()
