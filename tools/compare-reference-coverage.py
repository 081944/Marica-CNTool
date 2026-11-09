"""Compare Korean reference text spans with local catalog; never modify assets."""
import csv
from collections import defaultdict
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path, delimiter=','):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle, delimiter=delimiter,
                                   quoting=csv.QUOTE_NONE if delimiter == '\t' else csv.QUOTE_MINIMAL))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ref = ROOT / 'work/audio/reference/hospi0-marica-kr/data'
    out = ROOT / 'work/reference-comparison'
    out.mkdir(parents=True, exist_ok=True)
    local = read(ROOT / 'work/text/catalog/text-catalog.csv')
    ranges = defaultdict(list)
    for row in local:
        start = int(row['data_offset'], 0)
        ranges[row['source']].append((start, start + int(row['length'])))
    originals = {}
    first_locations = {}
    translated = {}
    for path in sorted((ref / '번역할것').glob('텍스트_*.tsv')):
        for row in read(path, '\t'):
            originals[row['번호']] = row['원문']
            first_locations[row['번호']] = row['위치']
    # Later additions are published only with their translations.
    for path in sorted((ref / '번역').glob('텍스트_*.tsv')):
        for row in read(path, '\t'):
            originals.setdefault(row['번호'], row['원문'])
            first_locations.setdefault(row['번호'], row['위치'])
            translated[row['번호']] = row['번역']
    for row in read(ref / '고침.tsv', '\t'):
        if row['종류'] == '텍스트':
            translated[row['번호']] = row['번역']
    locations = {r['번호']: r['위치'].split() for r in read(ref / '번역할것/_텍스트위치.tsv', '\t')}
    cache = {}
    uncovered, mismatch = [], []
    checked = 0
    for number, original in originals.items():
        for location in locations.get(number, [first_locations[number]]):
            source, raw_offset = location.rsplit(':', 1)
            offset = int(raw_offset, 16)
            if source not in cache:
                cache[source] = (ROOT / 'unpacked/japan' / source).read_bytes()
            data = cache[source]
            for part in original.split('{n}'):
                try:
                    encoded = part.encode('cp932')
                except UnicodeEncodeError:
                    mismatch.append(dict(number=number, source=source, offset=hex(offset), text=part,
                                         reason='reference_original_not_cp932'))
                    break
                start = offset
                if source.startswith('FLD/') and '/MAC' in source:
                    start += 4
                if data[start:start + len(encoded)] != encoded:
                    # External plain-string scanner strips leading full-width spaces.
                    found = data.find(encoded, start, start + len(encoded) + 16)
                    if found < 0:
                        mismatch.append(dict(number=number, source=source, offset=hex(start), text=part))
                        offset = start + len(encoded)
                        continue
                    start = found
                checked += 1
                missing = [p for p in range(start, start + len(encoded))
                           if not any(a <= p < b for a, b in ranges[source])]
                if missing:
                    uncovered.append(dict(number=number, source=source, offset=hex(start), text=part,
                                          has_korean_translation=bool(translated.get(number, '').strip()),
                                          uncovered_bytes=len(missing)))
                offset = start + len(encoded)
    summary = dict(local_catalog_rows=len(local), reference_unique_texts=len(originals),
                   verified_source_spans=checked, uncovered_spans=len(uncovered),
                   reference_source_mismatches=len(mismatch))
    summary['uncovered_translated_spans_by_source'] = {
        source: sum(r['source'] == source and r['has_korean_translation'] for r in uncovered)
        for source in sorted({r['source'] for r in uncovered})}
    (out / 'text-coverage.json').write_text(json.dumps(dict(summary=summary, uncovered=uncovered,
                                                          mismatches=mismatch), ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(uncovered[:15], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
