#!/usr/bin/env python3
"""Build shared-font voice subtitle assets without changing translation files.

The editor keeps one worksheet per audio resource.  This command converts the
validated ``voice-subtitles.json`` into:

* a shared 1,377-glyph bitmap/advance table copied from the Chinese font bank;
* one compact ``MSUB`` chunk per AIF resource, containing timing and glyph slot
  indices only;
* a manifest that maps each chunk to its complete ISO resource path.

It deliberately does not patch the disc or inject runtime code.  The output
is the deterministic data layer consumed by the DRAM subtitle runtime.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import struct
import zlib
from pathlib import Path
from marica_subtitle_runtime import build as build_runtime

ROOT = Path(__file__).resolve().parents[1]
FONT = ROOT / "work/fonts/chinese/font-16x14-cn.bin"
FONT_MAP = ROOT / "work/fonts/original/font-map.csv"
PLAN = ROOT / "work/fonts/chinese/charset-plan.csv"
SOURCE = ROOT / "work/build/voice-subtitles.json"
OUT = ROOT / "work/build/voice-subtitle-assets"
GLYPHS = 1377
GLYPH_BYTES = 28
FPS = 60
MAX_WIDTH = 300


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def load_slot_map() -> dict[str, int]:
    result: dict[str, int] = {}
    for row in read_rows(PLAN):
        ch = row.get("char", "")
        if ch:
            result[ch] = int(row["slot_index"])
    # Prefix characters retain their original slots and are not necessarily in
    # charset-plan.csv.  Include the complete original table as a fallback.
    for row in read_rows(FONT_MAP):
        ch = row.get("char", "")
        if ch and ch not in result:
            result[ch] = int(row["index"])
    if " " not in result and "　" in result:
        result[" "] = result["　"]
    return result


def glyph_width(block: bytes) -> int:
    width = 0
    for row in range(14):
        value = struct.unpack_from(">H", block, row * 2)[0]
        if value:
            # Rightmost ink column, including its left bearing.
            width = max(width, 16 - ((value & -value).bit_length() - 1))
    return max(1, min(16, width))


def load_font_assets() -> tuple[bytes, bytes]:
    bank = FONT.read_bytes()
    if not bank or len(bank) % GLYPH_BYTES:
        raise SystemExit(f"unexpected Chinese font size: {len(bank)}")
    advances = bytearray()
    for slot in range(len(bank) // GLYPH_BYTES):
        advances.append(4 if slot == 0 else glyph_width(bank[slot * GLYPH_BYTES:(slot + 1) * GLYPH_BYTES]))
    return bank, bytes(advances)


def split_pages(text: str, slots: dict[str, int], advances: bytes) -> list[tuple[str, int]]:
    def width(value: str) -> int:
        return sum(advances[slots[ch]] for ch in value)

    pages: list[tuple[str, int]] = []
    current = ""
    for word in text.replace("　", " ").split(" "):
        candidate = word if not current else current + " " + word
        if current and width(candidate) > MAX_WIDTH:
            pages.append((current, width(current)))
            current = ""
            candidate = word
        while candidate and width(candidate) > MAX_WIDTH:
            cut = len(candidate)
            while cut > 1 and width(candidate[:cut]) > MAX_WIDTH:
                cut -= 1
            pages.append((candidate[:cut], width(candidate[:cut])))
            candidate = candidate[cut:]
        current = candidate
    if current:
        pages.append((current, width(current)))
    return pages


def make_chunk(voice_number: int, cues: list[dict], slots: dict[str, int], advances: bytes) -> tuple[bytes, int]:
    pages: list[tuple[int, int, int, int, list[int]]] = []
    for index, cue in enumerate(cues):
        text = cue["text"].replace("|", " ").replace("\n", " ").strip()
        if not text:
            continue
        missing = sorted(set(text) - set(slots))
        if missing:
            raise SystemExit(f"{cue['source_row_id']}: missing shared glyphs: {''.join(missing)}")
        split = split_pages(text, slots, advances)
        total = max(1, sum(len(page) for page, _ in split))
        start = float(cue["start"])
        end = float(cue["end"])
        for page, width in split:
            next_start = start + (end - float(cue["start"])) * len(page) / total
            glyphs = [slots[ch] for ch in page]
            pages.append((int(round(start * FPS)), max(int(round(next_start * FPS)), int(round(start * FPS)) + 1),
                          max(0, (320 - width) // 2), width, glyphs))
            start = next_start
    body = bytearray(struct.pack(">2H", voice_number, len(pages)))
    for start, end, x0, width, glyphs in pages:
        body += struct.pack(">5H", start, end, x0, width, len(glyphs))
        body += b"".join(struct.pack(">H", slot) for slot in glyphs)
    chunk = b"MSUB" + struct.pack(">I", len(body)) + body
    if len(chunk) & 1:
        chunk += b"\0"
    return chunk, len(pages)


def resource_hash(resource: str) -> int:
    """Stable FNV-1a key for the complete ISO resource path."""
    value = 0x811C9DC5
    for byte in resource.upper().encode("ascii"):
        value ^= byte
        value = (value * 0x01000193) & 0xFFFFFFFF
    return value


def audio_key(resource: str) -> int:
    """FNV-1a of immutable AIFF header; combined with voice ID at runtime."""
    with (ROOT / 'unpacked/japan' / resource).open('rb') as f:
        header = f.read(54)
    if len(header) != 54 or header[:4] != b'FORM':
        raise ValueError(f'Unsupported audio header: {resource}')
    value = 0x811C9DC5
    for byte in header:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return value


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=SOURCE)
    ap.add_argument("--out-dir", type=Path, default=OUT)
    ap.add_argument("--require-complete", action="store_true",
                    help="fail while any active subtitle cue is untranslated")
    args = ap.parse_args()
    if not args.source.exists():
        raise SystemExit(f"missing assembled subtitle data: {args.source}")
    report = json.loads(args.source.read_text(encoding="utf-8"))
    summary = report.get("summary", {})
    if args.require_complete and summary.get("pending_cues", 0):
        raise SystemExit(f"voice subtitle translation is incomplete: {summary['pending_cues']} pending cues")

    bank, advances = load_font_assets()
    slots = load_slot_map()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "shared-font.bin").write_bytes(bank)
    (args.out_dir / "shared-advances.bin").write_bytes(advances)
    chunks_dir = args.out_dir / "chunks"
    chunks_dir.mkdir(exist_ok=True)
    entries = []
    packed_chunks: list[tuple[dict, bytes]] = []
    for audio_id, item in sorted(report.get("voices", {}).items()):
        resource = item["resource"].replace("\\", "/").lstrip("/")
        chunk, pages = make_chunk(int(audio_id.rsplit("PCM", 1)[-1]), item.get("cues", []), slots, advances)
        name = audio_id + ".msub"
        (chunks_dir / name).write_bytes(chunk)
        entry = {"audio_id": audio_id, "resource": resource, "chunk": f"chunks/{name}",
                 "sha256": hashlib.sha256(chunk).hexdigest(), "pages": pages,
                 "cues": len(item.get("cues", [])), "resource_hash": f"0x{resource_hash(resource):08X}",
                 "audio_key": audio_key(resource)}
        entries.append(entry)
        packed_chunks.append((entry, chunk))

    # One contiguous payload for the DRAM loader.  The runtime can locate a
    # chunk with the complete resource hash; the voice number alone is not a
    # safe key because different directories may reuse PCM numbers.
    header_size = 64
    font_off = header_size
    advance_off = font_off + len(bank)
    index_off = (advance_off + len(advances) + 15) & ~15
    index_size = len(entries) * 16
    codes = (ROOT / 'work/fonts/chinese/shared-codes.bin').read_bytes()
    buckets = (ROOT / 'work/fonts/chinese/shared-buckets.bin').read_bytes()
    code_off = (index_off + index_size + 15) & ~15
    bucket_off = (code_off + len(codes) + 15) & ~15
    runtime_off = (bucket_off + len(buckets) + 15) & ~15
    runtime, runtime_meta = build_runtime(0x22400000 + runtime_off,
                                        0x22400000 + font_off, 0x22400000 + advance_off,
                                        0x22400000 + index_off, len(entries))
    data_off = runtime_off + len(runtime)
    payload = bytearray(data_off)
    payload[font_off:font_off + len(bank)] = bank
    payload[advance_off:advance_off + len(advances)] = advances
    payload[code_off:code_off + len(codes)] = codes
    payload[bucket_off:bucket_off + len(buckets)] = buckets
    payload[runtime_off:runtime_off + len(runtime)] = runtime
    cursor = data_off
    identities = {}
    for item_index, (entry, chunk) in enumerate(packed_chunks):
        entry["payload_offset"] = cursor
        entry["payload_length"] = len(chunk)
        entry["payload_index"] = item_index
        struct.pack_into(">IIII", payload, index_off + item_index * 16,
                         entry['audio_key'], int(entry["audio_id"].rsplit("PCM", 1)[-1]), cursor, len(chunk))
        identity = (entry['audio_key'], int(entry['audio_id'].rsplit('PCM',1)[-1]))
        if identity in identities and identities[identity] != chunk:
            raise ValueError(f'Ambiguous audio identity: {entry["resource"]}')
        identities[identity] = chunk
        payload.extend(chunk)
        cursor += len(chunk)
    if cursor > 150 * 2048:
        raise SystemExit(f"subtitle payload exceeds reserved 300 KiB data-track tail: {cursor} bytes")
    crc = zlib.crc32(payload[header_size:cursor]) & 0xFFFFFFFF
    struct.pack_into(">4sHHIIIIIIII", payload, 0, b"MDRS", 2, header_size,
                     font_off, len(bank), advance_off, len(advances), index_off,
                     len(entries), data_off, cursor - data_off)
    struct.pack_into(">I", payload, 40, crc)
    struct.pack_into('>5I',payload,44,code_off,bucket_off,runtime_off,len(runtime),runtime_meta['labels']['ssnd'])
    (args.out_dir / "payload.bin").write_bytes(payload)
    output = {"format": "marica-shared-font-msub-v2", "payload": "payload.bin",
              "payload_sha256": hashlib.sha256(payload).hexdigest(), "glyph_count": len(advances),
              "glyph_bytes": GLYPH_BYTES, "fps": FPS, "font_sha256": hashlib.sha256(bank).hexdigest(),
              "entries": entries, "summary": summary, 'runtime': runtime_meta,
              'codes_offset':code_off,'buckets_offset':bucket_off,'runtime_offset':runtime_off}
    (args.out_dir / "manifest.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"voices": len(entries), "pages": sum(e["pages"] for e in entries),
                      "pending_cues": summary.get("pending_cues", 0), "out_dir": str(args.out_dir)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
