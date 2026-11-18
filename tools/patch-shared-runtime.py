"""Point native TITLE/SEN glyph lookup and SEN subtitles at the shared DRAM payload."""
import json
from pathlib import Path
import struct
from dram_cd_loader import validate_payload

ROOT = Path(__file__).resolve().parents[1]


def patch_files():
    directory = ROOT / 'work/build/voice-subtitle-assets'
    data = (directory / 'payload.bin').read_bytes()
    info = validate_payload(data)
    meta = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    base = 0x22400000
    count = info['glyphs']
    font = base + struct.unpack_from('>I', data, 8)[0]
    codes = base + meta['codes_offset']
    buckets = base + meta['buckets_offset']
    labels = meta['runtime']['labels']
    report = {}
    for rel, anchors in {
        'SEN.BIN': [(0x2AD2,2,1377,count),(0x2ADC,4,0x06065BAA,buckets),
                    (0x2AE0,4,0x060650E8,codes),(0x2AE4,4,0x060CE000,font)],
        'TITLE.BIN':[(0x442A,2,1377,count),(0x4434,4,0x0600AD7E,buckets),
                     (0x4438,4,0x0600A2BC,codes),(0x443C,4,0x0606A800,font)]
    }.items():
        target = ROOT / 'work/build/japan' / rel
        original = (ROOT / 'unpacked/japan' / rel).read_bytes()
        result = bytearray(target.read_bytes())
        patched = []
        if rel == 'SEN.BIN':
            anchors += [(0x217B0-0x2000,4,0x06003BE4,labels['vwrap']),
                        (0x2BC24-0x2000,4,0x06003BE4,labels['vwrap']),
                        (0x6A20-0x2000,4,0x06003E2C,labels['vwrap2']),
                        (0x2318-0x2000,4,0x060020F8,labels['vbo'])]
        for off, width, old, new in anchors:
            assert int.from_bytes(original[off:off+width],'big') == old, f'{rel}@{off:X} original anchor'
            assert int.from_bytes(result[off:off+width],'big') in (old,new), f'{rel}@{off:X} conflicting patch'
            result[off:off+width] = new.to_bytes(width,'big')
            patched.append(dict(offset=off,bytes=width,before=old,after=new))
        if rel == 'SEN.BIN':
            off = 0x79DDA-0x2000
            expected = bytes.fromhex('e050644266435361743035387510000b0456')
            assert original[off:off+18] == expected
            # Entry is 2 mod 4: PC-relative literal lies at entry + 6.
            jump = bytes.fromhex('d001402b0009') + labels['ssnd'].to_bytes(4,'big')
            assert result[off:off+10] in (expected[:10], jump)
            result[off:off+10] = jump
            patched.append(dict(offset=off,bytes=10,after=jump.hex()))
        assert len(result) == len(original)
        target.write_bytes(result)
        report[rel] = patched
    reports = ROOT / 'work/build/reports'; reports.mkdir(parents=True, exist_ok=True)
    (reports / 'shared-runtime-patches.json').write_text(json.dumps(dict(
        payload=info,files=report,runtime=meta['runtime']),indent=2)+'\n',encoding='utf-8')
    print(f'Shared runtime: {count} glyphs, native TITLE/SEN pointers, 2 voice constructors, SSND readiness, VBlank rendering')


if __name__ == '__main__':
    patch_files()
