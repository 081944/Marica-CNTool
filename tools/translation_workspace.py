"""Shared rules for the editable translation workspace and generated metadata."""
import csv
from pathlib import Path

from text_codec import SEN_GRAPHIC_ISLAND_HI, SEN_GRAPHIC_ISLAND_LO

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ROOT / 'analysis/translation-sentence-groups.csv'


def excluded_record(source: str, record: dict) -> bool:
    return (source == 'SEN/SEN_DATA.DAT' and
            SEN_GRAPHIC_ISLAND_LO <= int(record['offset'], 0) < SEN_GRAPHIC_ISLAND_HI)


def sentence_groups() -> list[dict]:
    with GROUPS.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def active_segments(data: dict) -> list[dict]:
    return [s for s in data['segments'] if s['status'] != 'suppressed_by_upstream_table']
