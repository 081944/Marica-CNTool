"""Explicit, source-verified text slots outside the original script scanner."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = ROOT / 'analysis/text-supplement-layout.csv'


def records(source_root):
    if not LAYOUT.exists():
        return []
    result, cache = [], {}
    with LAYOUT.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            source = row['source']
            if source not in cache:
                cache[source] = (source_root / source).read_bytes()
            offset, length = int(row['offset'], 0), int(row['length'])
            raw = cache[source][offset:offset+length]
            if raw != row['original'].encode('cp932'):
                raise ValueError(f'Supplemental source mismatch: {source}@{offset:x}')
            result.append(dict(source=source, offset=offset, length=length, original=row['original']))
    return result
