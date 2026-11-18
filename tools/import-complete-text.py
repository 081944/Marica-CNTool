"""Write all translations; relocate MAC entries and conditional branches.

Uses the Korean project's instruction walker (SEN interpreter semantics),
preserves every instruction and rebuilds only individual text operands.
The original per-record import remains responsible for fixed UI strings.
"""
import bisect
import csv
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from text_codec import encode_translation


def rows(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def rebuild(source, edits, walker, code_map):
    walker.seen_set = set()
    ins = walker.walk(source)
    chunks = []
    for off, row, text in edits:
        r = off - walker.BASE
        if r not in ins or ins[r][1] not in (1, 2) or ins[r][0] not in (1, 2):
            raise ValueError(f'{row["id"]}: translation is not a reachable text operand')
        body = encode_translation(text, code_map)
        if len(body) > 240:
            raise ValueError(f'{row["id"]}: line exceeds 240-byte renderer budget')
        original_length = struct.unpack_from('>H', source, off + 2)[0]
        assert ins[r][2] == 4 + original_length + (original_length & 1)
        data = struct.pack('>HH', ins[r][1], len(body)) + body + bytes(len(body) & 1)
        chunks.append((r, r + ins[r][2], data, row, body))
    chunks.sort()
    end = max(r + v[2] for r, v in ins.items())
    shifts, accumulated, buf, p = [], 0, bytearray(), 0
    for start, stop, data, row, body in chunks:
        if start < p:
            raise ValueError('Overlapping MAC operands')
        buf += source[walker.BASE + p:walker.BASE + start] + data
        accumulated += len(data) - (stop - start)
        shifts.append((stop, accumulated))
        p = stop
    buf += source[walker.BASE + p:walker.BASE + end]
    if len(buf) > 0x10000:
        raise ValueError(f'MAC script exceeds 64 KiB: {len(buf)}')
    stops = [s for s, delta in shifts]

    def pos(old):
        i = bisect.bisect_right(stops, old)
        return old + (shifts[i-1][1] if i else 0)

    out = bytearray(source)
    out[walker.BASE:walker.BASE + 0x10000] = buf + bytes(0x10000 - len(buf))
    for i, entry in enumerate(walker.entries(source)):
        struct.pack_into('>I', out, walker.BASE + i*4, pos(entry))
    jumps = 0
    for r, (mode, op, size, fields) in ins.items():
        for field in fields:
            target = struct.unpack_from('>H', source, walker.BASE + field)[0]
            if target:
                struct.pack_into('>H', out, walker.BASE + pos(field), pos(target))
                jumps += 1
    walker.seen_set = set()
    newins = walker.walk(out)
    assert len(newins) == len(ins), 'MAC instruction count changed'
    for r, old in ins.items():
        new = newins.get(pos(r))
        assert new and new[:2] == old[:2], f'MAC control flow differs at {r:X}'
        if old[1] not in (1, 2) or old[0] not in (1, 2):
            assert new[2] == old[2]
    written = []
    for start, stop, data, row, body in chunks:
        off = walker.BASE + pos(start)
        assert bytes(out[off:off+len(data)]) == data
        written.append(dict(id=row['id'], source=row['source'], offset=off,
                            data_offset=off+4, length=len(body), sha256=__import__('hashlib').sha256(body).hexdigest()))
    assert len(out) == len(source)
    assert out[walker.BASE+0x10000:] == source[walker.BASE+0x10000:]
    return bytes(out), written, jumps


def main():
    result = subprocess.run([sys.executable, 'tools/import-text.py', '--code-map',
                             'work/fonts/chinese/code-map.csv'], cwd=ROOT)
    if result.returncode:
        # Slot-mode import is only responsible for fixed UI.  Every FLD/MAC row
        # is rebuilt below with variable-length operands, so its slot-mode
        # "error" / "overflow" notes are expected noise, not a failure.  Only
        # abort when a genuine fixed-UI row did not get written.
        wb = rows(ROOT / 'work/build/data/text-writeback.csv')
        bad = [r['id'] for r in wb
               if not r['source'].startswith('FLD/') and r['status'] != 'written']
        if bad:
            raise SystemExit(f"fixed UI writeback failed for {len(bad)} rows: {bad[:5]}")
    spec = importlib.util.spec_from_file_location('kr_mac', ROOT / 'work/audio/reference/hospi0-marica-kr/tools/macscript.py')
    walker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(walker)
    code_map = {r['char']: r['reuse'] for r in rows(ROOT / 'work/fonts/chinese/code-map.csv')}
    translations = {r['id']: r['translation'] for r in rows(ROOT / 'work/build/data/translations.csv')}
    grouped = defaultdict(list)
    catalog = rows(ROOT / 'work/text/catalog/text-catalog.csv')
    for r in catalog:
        if translations.get(r['id']) and r['source'].startswith('FLD/'):
            grouped[r['source']].append((int(r['offset'], 16), r, translations[r['id']]))
    report, jumps = [], 0
    for rel, edits in sorted(grouped.items()):
        data, records, count = rebuild((ROOT / 'unpacked/japan' / rel).read_bytes(), edits, walker, code_map)
        (ROOT / 'work/build/japan' / rel).write_bytes(data)
        report.extend(records)
        jumps += count
    fixed = {r['id']: r for r in rows(ROOT / 'work/build/data/text-writeback.csv')
             if not r['source'].startswith('FLD/')}
    for r in catalog:
        if translations.get(r['id']) and not r['source'].startswith('FLD/'):
            if fixed[r['id']]['status'] != 'written':
                raise ValueError(f'Fixed text was not written: {r["id"]}')
            body = encode_translation(translations[r['id']], code_map)
            report.append(dict(id=r['id'], source=r['source'], offset=int(r['offset'],16),
                               data_offset=int(r['data_offset'],16), length=len(body),
                               sha256=__import__('hashlib').sha256(body).hexdigest()))
    assert len(report) == len([t for t in translations.values() if t])
    output = dict(records=report, translated=len(report), pending=0, overflows=0,
                  relocated_branches=jumps, mac_files=len(grouped))
    data = ROOT / 'work/build/data'; data.mkdir(parents=True, exist_ok=True)
    (data / 'complete-text-writeback.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    csv_path = data / 'text-writeback.csv'
    csv_rows = rows(csv_path)
    fields = list(csv_rows[0]) + ['original_offset', 'original_data_offset']
    complete = {r['id']: r for r in report}
    for row in csv_rows:
        row['original_offset'], row['original_data_offset'] = row['offset'], row['data_offset']
        if row['id'] in complete and row['source'].startswith('FLD/'):
            written = complete[row['id']]
            row.update(offset=f'0x{written["offset"]:06x}',data_offset=f'0x{written["data_offset"]:06x}',
                       new_bytes=str(written['length']),delta_bytes=str(written['length']-int(row['slot_bytes'])),
                       padded_bytes='0',status='written',note='MAC operand rebuilt; branches relocated')
    with csv_path.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        writer.writeheader();writer.writerows(csv_rows)
    print(f'Complete writeback: {len(report)} translations, 0 skipped; {jumps} MAC branches relocated')


if __name__ == '__main__':
    main()
