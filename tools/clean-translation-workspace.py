"""Keep only active translation inputs; prove duplicate Chinese is redundant first."""
import argparse
import csv
import importlib.util
import io
import json
import re
from pathlib import Path

from translation_workspace import ROOT, GROUPS, active_segments, excluded_record

WORKSPACE = ROOT / 'work/translation'


def read_rows(path, delimiter=','):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle, delimiter=delimiter))


def table(rows, fields, delimiter=','):
    out = io.StringIO(newline='')
    writer = csv.DictWriter(out, fieldnames=fields, delimiter=delimiter, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def normalized(text):
    return re.sub(r'\s+', '', text.replace('\\n', ''))


def event_inventory():
    spec = importlib.util.spec_from_file_location('catalog', ROOT / 'tools/build-translation-catalog.py')
    cb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cb)
    records, planned, removed = {}, {}, 0
    for path in sorted((WORKSPACE / 'events').glob('*.txt')):
        meta = json.loads((ROOT / 'work/text/catalog/japan' / path.with_suffix('.json').name).read_text(encoding='utf-8'))
        parsed = cb.parse_events(path)
        keep_ids = set()
        for record in meta['records']:
            lid = record['local_id']
            if excluded_record(meta['source'], record):
                if lid in parsed:
                    if parsed[lid][-1]:
                        raise ValueError(f'Excluded row contains Chinese: {path}:{lid}')
                    removed += 1
                continue
            value = parsed.pop(lid)
            if (value[0] != record['offset'] or int(value[1]) != record['length'] or
                    value[2] != record['kind'] or value[3] != record['original']):
                raise ValueError(f'Changed event source: {path}:{lid}')
            records[record['catalog_id']] = dict(record, translation=value[-1])
            keep_ids.add(lid)
        for lid in parsed:
            if not any(r['local_id'] == lid and excluded_record(meta['source'], r) for r in meta['records']):
                raise ValueError(f'Unknown record: {path}:{lid}')
        lines = [line for line in path.read_text(encoding='utf-8').splitlines()
                 if not line.startswith('[') or re.match(r'\[(\d+)\]', line)[1] in keep_ids]
        value = '\n'.join(lines) + '\n'
        if value != path.read_text(encoding='utf-8'):
            planned[path] = value
    return records, planned, removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    records, planned, removed_noise = event_inventory()
    deletes = []
    unit_files = sorted((WORKSPACE / 'units').glob('*.txt'))
    units = [r for path in unit_files for r in read_rows(path)]
    groups = []
    fields = ['unit_id', 'source', 'unit_type', 'ids', 'slots', 'context_prev', 'context_next', 'note']
    catalog = {r['id']: r for r in read_rows(ROOT / 'work/text/catalog/text-catalog.csv')}
    for row in units:
        ids = row['ids'].split('|')
        if any(cid not in catalog for cid in ids):
            raise ValueError(f'Unknown sentence-group IDs: {row["unit_id"]}')
        if all(excluded_record(catalog[cid]['source'], catalog[cid]) for cid in ids):
            if row['translation'].strip():
                raise ValueError(f'Translated noise group: {row["unit_id"]}')
            continue
        if normalized(row['translation']) != normalized(''.join(records[cid]['translation'] for cid in ids)):
            raise ValueError(f'Independent sentence-group Chinese must be merged first: {row["unit_id"]}')
        groups.append({k: row[k] for k in fields})
    if units:
        groups.sort(key=lambda r: int(r['unit_id'][1:]))
        new_groups = table(groups, fields)
        if GROUPS.exists() and GROUPS.read_text(encoding='utf-8-sig') != new_groups:
            raise ValueError('Existing sentence-group metadata differs; refusing to overwrite')
        planned[GROUPS] = new_groups
        deletes.extend(unit_files)
    elif not GROUPS.is_file():
        raise ValueError('No sentence grouping metadata available')

    lexicon = WORKSPACE / '译文字典.txt'
    if lexicon.exists():
        lookup = {r['unit_id']: r for r in units}
        for line in lexicon.read_text(encoding='utf-8').splitlines():
            if not line.strip() or line.startswith('#'):
                continue
            uid, chinese = line.split('\t', 1)
            if uid not in lookup or normalized(chinese) != normalized(lookup[uid]['translation']):
                raise ValueError(f'Independent dictionary translation must be merged first: {uid}')
        deletes.append(lexicon)

    exceptions = WORKSPACE / 'context-exceptions.txt'
    if exceptions.exists():
        rows = []
        for line in exceptions.read_text(encoding='utf-8').splitlines():
            if not line.strip() or line.startswith('#'):
                continue
            cid, reason = line.split(' | ', 1)
            if cid not in records:
                raise ValueError(f'Unknown context exception: {cid}')
            rows.append(dict(catalog_id=cid, reason=reason))
        destination = ROOT / 'analysis/translation-context-exceptions.csv'
        value = table(rows, ['catalog_id', 'reason'])
        if destination.exists() and destination.read_text(encoding='utf-8-sig') != value:
            raise ValueError('Context-exception metadata already differs')
        planned[destination] = value
        deletes.append(exceptions)

    voice_rows, suppressed_rows, suppressed_files = 0, 0, 0
    active_chinese = {}
    expected_voice_paths = set()
    for source in sorted((ROOT / 'work/audio/subtitle-source').glob('*.json')):
        if source.name == 'manifest.json':
            continue
        data = json.loads(source.read_text(encoding='utf-8'))
        path = WORKSPACE / 'voice' / (source.stem + '.txt')
        active = active_segments(data)
        if active:
            expected_voice_paths.add(path)
        if not path.exists():
            if active:
                raise ValueError(f'Missing active voice worksheet: {path}')
            continue
        rows = read_rows(path, '\t')
        originals = {r['source_row_id']: r for r in data['segments']}
        retained = []
        seen = set()
        for row in rows:
            rid = row['source_row_id']
            if rid in seen or rid not in originals:
                raise ValueError(f'Unknown/duplicate voice row: {path}:{rid}')
            seen.add(rid)
            original = originals[rid]
            for k in ('japanese_asr_original', 'korean_reference', 'upstream_correction_note'):
                if row[k] != original[k]:
                    raise ValueError(f'Changed voice reference: {path}:{rid}:{k}')
            if any(float(row[k]) != original[k] for k in ('start', 'end')):
                raise ValueError(f'Changed voice timing: {path}:{rid}')
            if original['status'] == 'suppressed_by_upstream_table':
                if row['chinese'].strip():
                    raise ValueError(f'Suppressed row contains Chinese: {path}:{rid}')
                suppressed_rows += 1
            else:
                retained.append(row)
                active_chinese[(path.name, rid)] = row['chinese']
        if {r['source_row_id'] for r in retained} != {r['source_row_id'] for r in active}:
            raise ValueError(f'Missing active voice rows: {path}')
        voice_rows += len(retained)
        if not retained:
            deletes.append(path)
            suppressed_files += 1
        elif retained != rows:
            planned[path] = table(retained, list(rows[0]), '\t')
    if set((WORKSPACE / 'voice').glob('*.txt')) - expected_voice_paths - set(deletes):
        raise ValueError('Unmapped voice worksheets found')

    glossary = WORKSPACE / '专用名词表.txt'
    lines = glossary.read_text(encoding='utf-8').splitlines()
    removed_terms = 0
    term_rows = []
    for line in lines:
        parts = line.split(' | ')
        if len(parts) == 5 and parts[-1] in catalog and excluded_record(catalog[parts[-1]]['source'], catalog[parts[-1]]):
            removed_terms += 1
            continue
        if len(parts) == 5 and not line.startswith('#'):
            term_rows.append(parts)
    # The historical table appends later human decisions. Keep the last named
    # translation for each term; an older 'undecided' row cannot override it.
    by_term = {}
    for row in term_rows:
        previous = by_term.get(row[0])
        if previous is None or row[1] != '待定' or previous[1] == '待定':
            by_term[row[0]] = row
    term_lines = []
    for term, row in by_term.items():
        hits = [cid for cid, rec in records.items() if term in rec['original']]
        chosen = list(row)
        chosen[3] = str(len(hits))
        if hits:
            chosen[4] = hits[0]
        term_lines.append(' | '.join(chosen))
    pending_terms = sum(row[1] == '待定' for row in by_term.values())
    glossary_text = '\n'.join([
        '# Marica 中文翻译专用名词表',
        '# 格式：原文 | 译名 | 类别 | 当前文本命中行数 | 出处 catalog id',
        '# 待定表示仍需定名；同一原文只保留一条，以后续人工补录的有效定名为准。',
        f'# 当前 {len(by_term)} 条独立词条，其中 {pending_terms} 条待定；图形噪声已排除。',
        '', *term_lines, ''])
    if glossary_text != glossary.read_text(encoding='utf-8'):
        planned[glossary] = glossary_text

    result = dict(event_rows=len(records), translated_rows=sum(bool(r['translation']) for r in records.values()),
                  pending_rows=sum(not r['translation'] for r in records.values()), removed_noise_rows=removed_noise,
                  redundant_unit_files=len(unit_files), sentence_groups=len(groups) if units else len(read_rows(GROUPS)),
                  voice_files=len(expected_voice_paths), voice_rows=voice_rows, removed_suppressed_rows=suppressed_rows,
                  removed_suppressed_files=suppressed_files, removed_noise_terms=removed_terms,
                  glossary_terms=len(by_term), glossary_pending_terms=pending_terms,
                  removed_duplicate_terms=len(term_rows)-len(by_term),
                  removed_files=len(deletes), rewritten_files=len(planned))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not args.apply:
        print('Preview only; use --apply to clean.')
        return
    # Resolve every deletion before modifying anything; never traverse links.
    for path in deletes:
        if path.is_symlink() or not path.resolve().is_relative_to(WORKSPACE.resolve()):
            raise ValueError(f'Unsafe deletion target: {path}')
    for path, value in planned.items():
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError(f'Unsafe write target: {path}')
    for path, value in planned.items():
        path.write_text(value, encoding='utf-8')
    for path in deletes:
        path.unlink()
    unit_dir = WORKSPACE / 'units'
    if unit_dir.exists() and not any(unit_dir.iterdir()):
        unit_dir.rmdir()
    # Check all effective Chinese again after cleanup.
    after, _, _ = event_inventory()
    if {cid:r['translation'] for cid,r in records.items()} != {cid:r['translation'] for cid,r in after.items()}:
        raise ValueError('Event Chinese changed during cleanup')
    after_voice = {(path.name, r['source_row_id']):r['chinese']
                   for path in (WORKSPACE / 'voice').glob('*.txt') for r in read_rows(path, '\t')}
    if active_chinese != after_voice:
        raise ValueError('Voice Chinese changed during cleanup')
    result['chinese_preserved'] = True
    (ROOT / 'work/extracted/translation-workspace-cleanup.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
