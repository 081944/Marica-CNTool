"""Audit external voice drafts against this project's original audio inventory.

Read-only with respect to game assets and external references. Outputs remain drafts.
"""
from __future__ import annotations

import csv
from collections import defaultdict
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    reference = ROOT / 'work/audio/reference/hospi0-marica-kr'
    output = ROOT / 'work/audio/reference-audit'
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    translations = {}
    for path in sorted((reference / 'data/번역').glob('음성자막_*.tsv')):
        with path.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle, delimiter='\t', quoting=csv.QUOTE_NONE):
                translations[row['번호']] = row['번역']
    fixes = {}
    with (reference / 'data/고침.tsv').open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle, delimiter='\t', quoting=csv.QUOTE_NONE):
            if row['종류'] == '음성':
                fixes[row['번호']] = row
    for path in sorted((reference / 'data/번역할것').glob('음성자막_*.tsv')):
        with path.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle, delimiter='\t', quoting=csv.QUOTE_NONE):
                fix = fixes.get(row['번호'])
                rows.append(dict(row_id=row['번호'], voice=row['음성'],
                                 start=float(row['시작']), end=float(row['끝']),
                                 text=row['받아쓰기'], source_file=path.name,
                                 korean_reference=fix['번역'] if fix else translations.get(row['번호'], ''),
                                 correction_note=fix['이유'] if fix else '',
                                 has_correction=fix is not None))
    with (ROOT / 'work/audio/manifest.csv').open(encoding='utf-8-sig', newline='') as handle:
        inventory = {r['resource_path'].removesuffix('.AIF'): r for r in csv.DictReader(handle)}
    grouped = defaultdict(list)
    ids = set()
    issues = []
    for row in rows:
        grouped[row['voice']].append(row)
        if row['row_id'] in ids:
            issues.append(dict(kind='duplicate_row_id', row=row))
        ids.add(row['row_id'])
    for voice, segments in grouped.items():
        if voice not in inventory:
            issues.append(dict(kind='unknown_voice', voice=voice))
            continue
        duration = float(inventory[voice]['duration_seconds'])
        previous_end = 0.0
        for row in segments:
            if not row['text'].strip() or '받아쓰기 없음' in row['text']:
                issues.append(dict(kind='no_japanese_transcript', **row))
            if row['start'] < 0 or row['end'] <= row['start']:
                issues.append(dict(kind='invalid_times', **row))
            if row['end'] > duration + 0.05:
                issues.append(dict(kind='beyond_audio_end', duration=duration, **row))
            if row['start'] < previous_end - 0.05:
                issues.append(dict(kind='overlap_or_disordered', previous_end=previous_end, **row))
            if row['start'] - previous_end >= 2:
                issues.append(dict(kind='uncovered_interval_not_proven_missing_speech', voice=voice,
                                   start=previous_end, end=row['start']))
            previous_end = max(previous_end, row['end'])
        if duration - previous_end >= 2:
            issues.append(dict(kind='uncovered_tail_not_proven_missing_speech', voice=voice,
                               start=previous_end, end=duration))
    for voice in inventory.keys() - grouped.keys():
        issues.append(dict(kind='missing_voice', voice=voice))
    counts = defaultdict(int)
    for issue in issues:
        counts[issue['kind']] += 1
    summary = dict(status='external_machine_draft_not_listening_verified',
                   voices_in_game=len(inventory), voices_in_reference=len(grouped), rows=len(rows),
                   source='https://github.com/hospi0/marica-kr-patch',
                   corrected_korean_rows=len(fixes),
                   blank_japanese_with_korean_reference=sum('받아쓰기 없음' in r['text'] and
                                                           bool(r['korean_reference'].strip()) for r in rows),
                   empty_final_korean_rows=sum(not r['korean_reference'].strip() for r in rows),
                   issue_counts=dict(counts))
    for name, value in [('summary.json', summary), ('issues.json', issues), ('segments.json', rows)]:
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
