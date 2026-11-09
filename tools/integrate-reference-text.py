"""Freeze verified missing reference spans into the project's extraction layout."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    report = json.loads((ROOT / 'work/reference-comparison/text-coverage.json').read_text(encoding='utf-8'))
    rows = {}
    for row in report['uncovered']:
        if not row['has_korean_translation']:
            continue
        source, offset, text = row['source'], int(row['offset'], 0), row['text']
        raw = text.encode('cp932')
        data = (ROOT / 'unpacked/japan' / source).read_bytes()
        if data[offset:offset+len(raw)] != raw:
            raise ValueError(f'Changed source: {source}@{offset:x}')
        rows[source, offset] = dict(source=source, offset=hex(offset), length=len(raw), original=text,
                                    reference_row=row['number'])
    # Three fixed-width default-name fields have no string terminators.
    data = (ROOT / 'unpacked/japan/SEN.BIN').read_bytes()
    for i in range(3):
        offset = 0x654B4 + i*6
        rows['SEN.BIN', offset] = dict(source='SEN.BIN', offset=hex(offset), length=6,
                                      original=data[offset:offset+6].decode('cp932'),
                                      reference_row='default_name_table')
    output = ROOT / 'analysis/text-supplement-layout.csv'
    # Keep previously frozen rows on repeated integration after a fresh comparison.
    if output.exists():
        with output.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                rows.setdefault((row['source'], int(row['offset'], 0)), row)
    with output.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=['source','offset','length','original','reference_row'])
        writer.writeheader()
        writer.writerows(rows[key] for key in sorted(rows))
    print(f'Frozen {len(rows)} source-verified supplemental text slots')


if __name__ == '__main__':
    main()
