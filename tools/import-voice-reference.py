"""Adopt the corrected Korean voice table as subtitle translation source.

No game files, images, Chinese translations, or existing ASR outputs are changed.
"""
import json
import csv
from collections import Counter, defaultdict
from pathlib import Path

from translation_workspace import active_segments

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = ROOT / 'work/audio/reference-audit/segments.json'
    rows = json.loads(source.read_text(encoding='utf-8'))
    issues = json.loads((source.parent / 'issues.json').read_text(encoding='utf-8'))
    flagged = defaultdict(list)
    for issue in issues:
        if issue.get('row_id'):
            flagged[issue['row_id']].append(issue['kind'])
    output = ROOT / 'work/audio/subtitle-source'
    output.mkdir(parents=True, exist_ok=True)
    grouped = defaultdict(list)
    counts = Counter()
    for row in rows:
        # The upstream checker takes the last correction for an ID, even if empty.
        # An empty effective Korean subtitle is intentionally not sent for translation.
        active = bool(row['korean_reference'].strip())
        status = 'needs_chinese_translation' if active else 'suppressed_by_upstream_table'
        counts[status] += 1
        grouped[row['voice']].append(dict(
            source_row_id=row['row_id'], start=row['start'], end=row['end'],
            japanese_asr_original=row['text'], korean_reference=row['korean_reference'],
            upstream_correction_note=row['correction_note'], chinese='', status=status,
            timing_review_required=active and any(x in flagged[row['row_id']] for x in
                                                 ('beyond_audio_end', 'invalid_times', 'overlap_or_disordered')),
            japanese_not_independently_corrected=True))
    written = []
    workspace = ROOT / 'work/translation/voice'
    workspace.mkdir(parents=True, exist_ok=True)
    for voice, segments in sorted(grouped.items()):
        target = output / (voice.replace('/', '_') + '.json')
        value = dict(audio_id=voice.replace('/', '_'), resource=voice + '.AIF',
                     source_repository='https://github.com/hospi0/marica-kr-patch',
                     source_commit='7e2a849eeaca3c380553f50dd91b10d12afc7783',
                     adopted_as='corrected_korean_translation_reference', segments=segments)
        if target.exists():
            existing = json.loads(target.read_text(encoding='utf-8'))
            if existing != value:
                raise SystemExit(f'Refusing to overwrite edited source: {target}')
        else:
            target.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        written.append(target.name)
        editable = workspace / (target.stem + '.txt')
        active = active_segments(value)
        if active and not editable.exists():
            fields = ['source_row_id','start','end','japanese_asr_original','korean_reference',
                      'upstream_correction_note','chinese','status','timing_review_required']
            with editable.open('w', encoding='utf-8', newline='') as handle:
                writer = csv.DictWriter(handle, fieldnames=fields, delimiter='\t', extrasaction='ignore')
                writer.writeheader()
                writer.writerows(active)
    summary = dict(adopted=True, voice_files=len(grouped), total_rows=len(rows),
                   statuses=dict(counts),
                   active_rows_requiring_timing_review=sum(s['timing_review_required']
                                                          for v in grouped.values() for s in v),
                   source_commit='7e2a849eeaca3c380553f50dd91b10d12afc7783',
                   files=written)
    (output / 'manifest.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k != 'files'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
