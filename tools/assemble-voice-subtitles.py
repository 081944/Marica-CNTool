"""Validate per-audio Chinese worksheets and collect timestamped subtitle data."""
import csv
import json
from pathlib import Path

from translation_workspace import active_segments

ROOT = Path(__file__).resolve().parents[1]


def main():
    sources = ROOT / 'work/audio/subtitle-source'
    inventory = {}
    with (ROOT / 'work/audio/manifest.csv').open(encoding='utf-8-sig', newline='') as h:
        inventory = {r['audio_id']:r for r in csv.DictReader(h)}
    voices, translated, pending, suppressed = {}, 0, 0, 0
    expected_worksheets = set()
    for source in sorted(sources.glob('*.json')):
        if source.name == 'manifest.json': continue
        data = json.loads(source.read_text(encoding='utf-8'))
        worksheet = ROOT / 'work/translation/voice' / (source.stem+'.txt')
        active = active_segments(data)
        suppressed += len(data['segments']) - len(active)
        if active:
            expected_worksheets.add(worksheet.name)
            with worksheet.open(encoding='utf-8-sig', newline='') as h:
                rows = list(csv.DictReader(h, delimiter='\t'))
        else:
            rows = []
        if len(rows) != len(active): raise ValueError(f'Changed active row count: {worksheet}')
        cues = []
        duration = float(inventory[source.stem]['duration_seconds'])
        for row, original in zip(rows, active):
            if (row['source_row_id'] != original['source_row_id'] or
                    float(row['start']) != original['start'] or float(row['end']) != original['end'] or
                    row['korean_reference'] != original['korean_reference']):
                raise ValueError(f'Changed source fields: {worksheet}:{row["source_row_id"]}')
            text = row['chinese'].strip()
            if not text:
                pending += 1; continue
            start,end=original['start'],min(original['end'],duration)
            if start < 0 or end <= start: raise ValueError(f'Invalid active cue: {worksheet}:{row["source_row_id"]}')
            cues.append(dict(source_row_id=row['source_row_id'],start=start,end=end,text=text,
                             end_clipped=original['end']>duration))
            translated += 1
        voices[source.stem] = dict(resource=data['resource'],duration=duration,cues=cues)
    actual = {p.name for p in (ROOT / 'work/translation/voice').glob('*.txt')}
    if actual != expected_worksheets:
        raise ValueError(f'Unexpected/missing voice worksheets: {sorted(actual ^ expected_worksheets)[:10]}')
    report = dict(format='marica-voice-subtitles-v1', voices=voices,
                  summary=dict(voice_files=len(voices),worksheet_files=len(expected_worksheets),translated_cues=translated,pending_cues=pending,
                               suppressed_cues=suppressed,ready=translated>0 and pending==0))
    target=ROOT / 'work/build/data/voice-subtitles.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report['summary'],ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
