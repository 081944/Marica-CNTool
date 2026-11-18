"""Verify the extraction and image-export outputs against the original disc.

    python tools/check-assets.py

Step 1: unpacked file count/sizes and a sampled MD5 against the disc, font bank
and contact sheets, text catalog and a sampled record round-trip.
Step 2: re-derive the image classification evidence from the CSV, split/rebuild
every PAC container from the disc, and run the pixel-codec + VDP-export
self-tests.  Nothing is trusted from the stored JSON summary alone.
Step 3: verify header forensics (strict magic, 944 B-containers, 4,188 blocks),
re-hash sampled blocks against the disc, and confirm the official Sega SDK
codecs were correctly excluded.
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from container_codec import self_test as container_self_test  # noqa: E402
from font_codec import (  # noqa: E402
    GLYPH_BYTES, code_to_char, infer_step, read_code_table, verify_bank,
)
from image_codec import self_test as codec_self_test  # noqa: E402
from pac_codec import verify_round_trip  # noqa: E402
from saturn_cmp import self_test as cmp_self_test  # noqa: E402
from saturn_iso import SaturnDisc  # noqa: E402
from text_codec import (  # noqa: E402
    FULLWIDTH_SPACE, SEN_GRAPHIC_ISLAND_HI, SEN_GRAPHIC_ISLAND_LO,
    SEN_LITERAL_HI, SEN_LITERAL_LO, SEN_LITERAL_SCAN_HI, control_tags,
    encode_translation, fit_to_slot, parse_choices, parse_literal_runs,
    parse_records, parse_ui_labels,
)


def check_image_pipeline(errors: list[str]) -> bool:
    """Step 4: the picture export/write-back chain (LHA + LZ5 + palette).

    Re-derives everything from the disc rather than trusting the CSVs: the
    manifest is checked against the scan table, every exported indexed PNG is
    re-decoded from ``unpacked/japan`` and compared byte for byte, and a real
    write-back is exercised on an in-memory copy of one module.
    """
    from PIL import Image

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lha_codec import decompress, find_entry, rebuild
    from larc_lz5 import self_test as lz5_self_test
    from image_scan import smoothness_from_pairs, neighbour_pairs, word_to_rgb, bgr555_words

    before = len(errors)
    unpacked = ROOT / "unpacked" / "japan"
    scan_csv = ROOT / "analysis" / "image-scan.csv"
    manifest_csv = ROOT / "work" / "imageori" / "manifests" / "image-manifest.csv"

    tests = lz5_self_test()
    if not all(v is True for v in tests.values() if isinstance(v, bool)):
        errors.append(f"larc_lz5 self-test failed: {tests}")

    if not scan_csv.exists():
        errors.append("image scan missing; run analysis/scan-images.py")
        return False
    with scan_csv.open(encoding="utf-8-sig", newline="") as fh:
        scan_rows = list(csv.DictReader(fh))
    entries_total = len(scan_rows)
    images = [r for r in scan_rows if r["kind"].startswith("image-")]
    ok_images = [r for r in images if r.get("quality") == "ok"]
    if entries_total < 5000:
        errors.append(f"scan table holds only {entries_total} entries")

    if not manifest_csv.exists():
        errors.append("image manifest missing; run tools/export-images.py")
        return False
    with manifest_csv.open(encoding="utf-8-sig", newline="") as fh:
        manifest = list(csv.DictReader(fh))
    # Rows sourced from analysis/image-layout.csv are windows the scan cannot
    # size on its own (multi-picture containers); they are checked separately.
    scanned = [r for r in manifest if (r.get("Source") or "scan") == "scan"]
    from_layout = [r for r in manifest if (r.get("Source") or "scan") == "layout"]
    layout_keys = {(r["File"], r["Entry"]) for r in from_layout}
    # A layout row takes precedence over the scan row for the same entry, so the
    # covered set is scan rows plus the quality=ok images a layout row replaced.
    ok_keys = {(r["file"], r["entry_name"]) for r in ok_images}
    replaced = ok_keys & layout_keys
    selection = ROOT / "analysis/localization-images.csv"
    with selection.open(encoding="utf-8-sig", newline="") as fh:
        selected = list(csv.DictReader(fh))
    def window_key(row):
        return row["File"], row["Entry"], int(row["PixelOffset"], 0)
    selected_keys = {window_key(r) for r in selected}
    actual_keys = {window_key(r) for r in manifest}
    curated = actual_keys == selected_keys and len(manifest) == len(selected)
    if not curated and len(scanned) + len(replaced) != len(ok_images):
        errors.append("manifest scan rows %d + layout-replaced %d != quality=ok images %d"
                      % (len(scanned), len(replaced), len(ok_images)))

    palette_index = {(r["file"], r["entry_name"]): r for r in scan_rows}
    checked = 0
    for row in (manifest if curated else manifest[:: max(1, len(manifest) // 12)]):
        key = (row["File"], row["Entry"])
        scan = palette_index.get(key)
        if scan is None:
            errors.append(f"manifest row not present in scan: {key}")
            continue
        if scan["quality"] != "ok" and key not in layout_keys:
            errors.append(f"manifest exported a non-ok row: {key}")
        blob = (unpacked / row["File"]).read_bytes()
        entry = find_entry(blob, row["Entry"], int(row["EntryOffset"], 0))
        raw = decompress(blob, entry)
        width, height = int(row["Width"]), int(row["Height"])
        offset = int(row["PixelOffset"], 0)
        bpp = int(row["BitsPerPixel"])
        packed = raw[offset:offset + width * height * bpp // 8]
        pixels = packed if bpp == 8 else bytes(v for b in packed for v in (b >> 4, b & 15))
        if hashlib.sha256(pixels).hexdigest().upper() != row["IndexedSha256"]:
            errors.append(f"indexed digest mismatch: {key}")
        indexed = Image.open(ROOT / row["IndexedPng"])
        if indexed.size != (width, height):
            errors.append(f"indexed PNG size wrong: {key}")
        if indexed.tobytes() != pixels:
            errors.append(f"indexed PNG pixels != disc payload: {key}")
        # The chosen palette must be the most coherent one the scan could find.
        pal_offset = int(row["PaletteOffset"], 0) if row["PaletteOffset"] else -1
        if pal_offset >= 0:
            chosen = [word_to_rgb(w) for w in bgr555_words(blob[pal_offset:pal_offset + 512])]
            pairs = neighbour_pairs(pixels, width, height)
            chosen_score = smoothness_from_pairs(pairs, chosen)
            # Layout rows come from the palette-in-front rule, which was
            # calibrated at 80 (a verified correct picture scores 69.99).
            gate = 80.0 if key in layout_keys else 60.0
            if chosen_score > gate:
                errors.append(f"palette coherence above gate: {key} = {chosen_score:.1f} > {gate}")
        checked += 1

    # Exercise a real write-back on the first manifest row, in memory only.
    writeback_ok = False
    if manifest:
        row = manifest[0]
        blob = (unpacked / row["File"]).read_bytes()
        entry = find_entry(blob, row["Entry"], int(row["EntryOffset"], 0))
        raw = decompress(blob, entry)
        patched_raw = bytearray(raw)
        offset = int(row["PixelOffset"], 0)
        width, height = int(row["Width"]), int(row["Height"])
        patched_raw[offset:offset + width * height] = raw[offset:offset + width * height]
        rebuilt = rebuild(blob, entry, bytes(patched_raw))
        again = decompress(rebuilt, find_entry(rebuilt, row["Entry"], int(row["EntryOffset"], 0)))
        writeback_ok = (again == raw and len(rebuilt) == len(blob))
        if not writeback_ok:
            errors.append("LZ5 rebuild is not byte-identical for an unchanged picture")

    print(f"Pictures      : {len(images)} shaped like pixels ({len(ok_images)} passed the "
          f"coherence gate), {len(manifest)} exported, {checked} re-decoded from the disc")
    print("Image pipeline: LZ5 self-test OK, indexed PNGs == disc payload, "
          f"LZ5 rebuild byte-identical: {writeback_ok}")
    return len(errors) == before


def main() -> int:
    errors: list[str] = []
    cues = sorted((ROOT / "rom").glob("*.cue"))
    if not cues:
        raise SystemExit("no CUE in rom/")
    unpacked = ROOT / "unpacked" / "japan"
    manifest = ROOT / "analysis" / "file-manifest.csv"
    if not manifest.exists():
        raise SystemExit("run analysis/extract-iso.py first")

    with manifest.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    missing = [r for r in rows if not (unpacked / r["output"]).exists()]
    if missing:
        errors.append(f"{len(missing)} manifest files missing on disk")

    with SaturnDisc(cues[0]) as disc:
        by_path = {e.path: e for e in disc.files()}
        for r in rows[::max(1, len(rows) // 40)]:
            entry = by_path.get(r["path"])
            if entry is None:
                errors.append(f"manifest path not on disc: {r['path']}")
                continue
            data = disc.read(entry)
            if len(data) != int(r["size"]) and not r["note"]:
                errors.append(f"size mismatch: {r['path']}")
            if hashlib.md5(data).hexdigest() != r["md5"]:
                errors.append(f"MD5 mismatch: {r['path']}")
    print(f"Disc readback : {len(rows)} manifest rows, {max(1, len(rows) // 40)}-row sample checked")

    font_dir = ROOT / "work" / "fonts" / "original"
    bank = font_dir / "font-16x14.bin"
    meta_path = font_dir / "font-meta.json"
    if (font_dir / "font-16x16.bin").exists():
        errors.append("stale font-16x16.bin present - wrong 32-byte stride artifact")
    if not bank.exists() or not meta_path.exists():
        errors.append("font extraction missing; run tools/extract-font.py")
    else:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("glyph_bytes") != GLYPH_BYTES or meta.get("glyph_height") != 14:
            errors.append("font-meta.json describes a stale 16x16 font bank")
        stride_meta = meta.get("stride_check", {})
        if not stride_meta.get("confirmed"):
            errors.append("font-meta.json stride_check missing/failed - rerun extract-font.py")
        with (font_dir / "font-map.csv").open(encoding="utf-8-sig", newline="") as fh:
            font_rows = list(csv.DictReader(fh))
        sheets = sorted(font_dir.glob("font-sheet-*.png"))
        if bank.stat().st_size != meta["bank_size"]:
            errors.append("font bank size != meta")
        if bank.stat().st_size % GLYPH_BYTES:
            errors.append("font bank size is not a multiple of 28 bytes")
        if len(font_rows) != meta["count"]:
            errors.append("font-map.csv row count != meta")
        if len(sheets) != meta["sheets"]:
            errors.append("contact sheet count != meta")
        if not (font_dir / "font-verify.png").exists():
            errors.append("font-verify.png missing - rerun tools/extract-font.py")
        # Byte-for-byte: the bank must equal the exact slice of SEN_DATA.DAT.
        source = unpacked / meta["source"].replace("unpacked/japan/", "")
        raw_bank = bank.read_bytes()
        if source.exists():
            src = source.read_bytes()
            off = int(meta["offset"], 16)
            if src[off:off + meta["bank_size"]] != raw_bank:
                errors.append("font bank != source slice (reinsertion would corrupt)")
            # Independently re-derive the stride from the disc: a 32-byte
            # bank would pass the decode/encode round-trip but fail here.
            live = infer_step(src, off)
            if not live["confirmed"]:
                errors.append(f"stride re-check failed against disc: {live['scores']}")
        else:
            errors.append(f"font source missing: {meta['source']}")
        # Reversible codec + blank-edge alignment signature.
        codec = verify_bank(raw_bank)
        if not codec["roundtrip_ok"]:
            errors.append(f"font codec round-trip failed: {codec['roundtrip_failures'][:8]}")
        if not codec["alignment_ok"]:
            errors.append(f"font alignment failed (wrong stride/phase?): "
                          f"edge_blank_ratio={codec['edge_blank_ratio']}, "
                          f"multi_run={codec['multi_ink_run_glyphs']}")
        if not meta.get("codec_check", {}).get("roundtrip_ok"):
            errors.append("font-meta.json codec_check missing - rerun extract-font.py")
        # The disc ships its own SJIS -> glyph-index table. Re-read it and
        # compare both CSVs so a stale extract-font.py run (or a hand edit)
        # can never silently revert the resolved mapping.
        try:
            words = read_code_table(unpacked)
        except (OSError, ValueError) as exc:
            errors.append(f"font code table unreadable: {exc}")
            words = []
        if words:
            by_index = {int(r["index"]): r for r in font_rows}
            bad_map = [i for i in range(len(words))
                       if i not in by_index
                       or by_index[i].get("char") != code_to_char(words[i])
                       or by_index[i].get("note") != f"sjis=0x{words[i]:04X}"]
            if bad_map:
                errors.append(f"font-map.csv code mapping mismatch at "
                              f"{len(bad_map)} rows (first {bad_map[:5]}) - "
                              "run tools/build-font-map.py")
            tpl_path = font_dir / "font-code-template.csv"
            if not tpl_path.exists():
                errors.append("font-code-template.csv missing - run tools/build-font-map.py")
            else:
                with tpl_path.open(encoding="utf-8-sig", newline="") as fh:
                    tpl = {int(r["index"]): r for r in csv.DictReader(fh)}
                if len(tpl) != len(font_rows):
                    errors.append("font-code-template.csv row count != font-map.csv")
                bad_tpl = [i for i in range(len(words))
                           if i not in tpl
                           or tpl[i].get("char") != code_to_char(words[i])
                           or tpl[i].get("sjis", "").lower() != f"0x{words[i]:04x}"]
                if bad_tpl:
                    errors.append(f"font-code-template.csv mismatch at "
                                  f"{len(bad_tpl)} rows (first {bad_tpl[:5]})")
            if not meta.get("code_mapping", "").startswith("RESOLVED"):
                errors.append("font-meta.json code_mapping is not RESOLVED - "
                              "run tools/build-font-map.py")
        print(f"Font          : {len(font_rows)} glyphs, {len(sheets)} sheets, "
              f"{meta['quality']}")
        print(f"Font code map : {len(words)} SJIS codes re-read from disc, "
              f"font-map.csv + font-code-template.csv verified")
        print(f"Font codec    : round-trip OK for {codec['glyphs']} glyphs, "
              f"source slice verified, edge-blank ratio {codec['edge_blank_ratio']}, "
              f"stride {stride_meta.get('best_step')} independently confirmed")

    catalog = ROOT / "work" / "text" / "catalog" / "text-catalog.csv"
    if not catalog.exists():
        errors.append("text extraction missing; run tools/extract-text.py")
    else:
        with catalog.open(encoding="utf-8-sig", newline="") as fh:
            text_rows = list(csv.DictReader(fh))
        kinds = Counter(r["kind"] for r in text_rows)
        for kind, parser in (("dialogue", parse_records),
                             ("choice", parse_choices)):
            sample = next((r for r in text_rows if r["kind"] == kind), None)
            if sample:
                src = unpacked / sample["source"]
                if src.exists():
                    off = int(sample["offset"], 16)
                    for rec in parser(src.read_bytes()):
                        if rec["offset"] == off:
                            if rec["original"] != sample["original"]:
                                errors.append(f"{kind} round-trip mismatch: {sample['id']}")
                            break
                    else:
                        errors.append(f"catalog record not reproducible: {sample['id']}")
        # Every structured row is byte-for-byte decodable at its recorded offset.
        for kind in ("ui_label", "literal", "choice", "fixed_text"):
            for r in [x for x in text_rows if x["kind"] == kind][:25]:
                src = unpacked / r["source"]
                if not src.exists():
                    errors.append(f"missing source: {r['source']}")
                    continue
                off, ln = int(r["data_offset"], 16), int(r["length"])
                raw = src.read_bytes()[off:off + ln]
                try:
                    if raw.decode("cp932") != r["original"]:
                        errors.append(f"{kind} round-trip mismatch: {r['id']}")
                except UnicodeDecodeError:
                    errors.append(f"{kind} undecodable at recorded offset: {r['id']}")
        # The literal text region must stop at the measured boundary. Scanning
        # past it picks up packed graphics whose bytes decode as CP932, which
        # is exactly the "all gibberish after [0419]" failure this guards.
        sen = unpacked / "SEN" / "SEN_DATA.DAT"
        if not sen.exists():
            errors.append("SEN/SEN_DATA.DAT missing - cannot verify literal region")
        else:
            blob = sen.read_bytes()
            if blob[SEN_LITERAL_HI - 3:SEN_LITERAL_HI] != b"\x00\x1b\x01":
                errors.append("SEN_DATA literal-region delimiter moved; "
                              "re-measure SEN_LITERAL_HI before extracting")
            if not all(b == 0 for b in blob[SEN_LITERAL_HI:SEN_LITERAL_HI + 0x6C0]):
                errors.append("SEN_DATA zero pad after text region changed; "
                              "re-measure SEN_LITERAL_HI")
            outside = [r for r in text_rows
                       if r["source"] == "SEN/SEN_DATA.DAT"
                       and r["kind"] == "literal"
                       and int(r["offset"], 16) >= SEN_LITERAL_HI]
            if outside:
                errors.append(f"{len(outside)} literal rows outside the text "
                              "region (graphics noise) - rerun extract-text.py")
            # The graphics island sits INSIDE the text region. Its 4 false
            # positives are archived alongside the 74 out-of-region ones.
            if not all(b == 0 for b in blob[SEN_GRAPHIC_ISLAND_LO:0x4800]):
                errors.append("SEN_DATA graphics-island zero pad changed; "
                              "re-measure SEN_GRAPHIC_ISLAND_LO")
            if (blob[SEN_GRAPHIC_ISLAND_HI:SEN_GRAPHIC_ISLAND_HI + 6]
                    != bytes.fromhex("91e3815896d8")):  # 代々木
                errors.append("SEN_DATA location table start moved; "
                              "re-measure SEN_GRAPHIC_ISLAND_HI")
            labels = parse_ui_labels(blob)
            spans = [(r["offset"], r["offset"] + 3 + r["length"]) for r in labels]
            expected = (parse_literal_runs(blob, lo=SEN_LITERAL_HI,
                                           hi=SEN_LITERAL_SCAN_HI,
                                           exclude=spans)
                        + parse_literal_runs(blob, lo=SEN_GRAPHIC_ISLAND_LO,
                                             hi=SEN_GRAPHIC_ISLAND_HI,
                                             exclude=spans, skip_island=False))
            archive = ROOT / "work" / "text" / "catalog" / "excluded-noise.csv"
            if not archive.exists():
                errors.append("excluded-noise.csv missing - rerun extract-text.py")
            else:
                with archive.open(encoding="utf-8-sig", newline="") as fh:
                    archived = list(csv.DictReader(fh))
                if len(archived) != len(expected):
                    errors.append(f"excluded-noise.csv has {len(archived)} rows, "
                                  f"disc yields {len(expected)} - rerun extract-text.py")
            # Short-literal regression: 2-3 character records must be catalogued.
            in_region = parse_literal_runs(blob, lo=SEN_LITERAL_LO,
                                           hi=SEN_LITERAL_HI, exclude=spans,
                                           include_short=True)
            have = {int(r["offset"], 16) for r in text_rows
                    if r["source"] == "SEN/SEN_DATA.DAT"
                    and r["kind"] == "literal"}
            missing = [r["offset"] for r in in_region if r["offset"] not in have]
            if missing:
                errors.append(f"{len(missing)} short literal rows missing from "
                              "catalog - rerun extract-text.py --preserve-ids")
            # Legacy island rows are kept for id stability, never translated.
            noise_ids = {r["id"] for r in text_rows
                         if r["source"] == "SEN/SEN_DATA.DAT"
                         and (SEN_GRAPHIC_ISLAND_LO <= int(r["offset"], 16)
                              < SEN_GRAPHIC_ISLAND_HI)}
            if len(noise_ids) != 4:
                errors.append(f"expected 4 archived graphics-island rows, "
                              f"got {len(noise_ids)}")
            tr_path = ROOT / "work" / "build" / "data" / "translations.csv"
            if tr_path.exists():
                with tr_path.open(encoding="utf-8", newline="") as fh:
                    tr = {r["id"]: r["translation"] for r in csv.DictReader(fh)}
                if any(tr.get(i) for i in noise_ids):
                    errors.append("graphics-island noise rows have translations")
        # Writeback codec self-test: shorter translations pad, overlong ones
        # are refused, and the Chinese code-map produces the reused SJIS codes.
        padded = fit_to_slot("Ａ".encode("cp932"), 20)
        if (padded is None or len(padded) != 20
                or not padded.endswith(FULLWIDTH_SPACE)):
            errors.append("text writeback padding self-test failed")
        if fit_to_slot(b"A" * 21, 20) is not None:
            errors.append("text writeback overflow self-test failed")
        try:
            cn = encode_translation("欢迎光临", {"欢": "軽", "迎": "頚",
                                              "光": "劇", "临": "撃"})
            if cn != bytes.fromhex("8C798C7A8C808C82"):
                errors.append("text writeback code-map self-test failed")
        except ValueError as exc:
            errors.append(f"text writeback code-map self-test failed: {exc}")
        if control_tags("まりかは#1牛肉#0") != {"#1", "#0"}:
            errors.append("text writeback control-tag self-test failed")
        print(f"Text          : {len(text_rows)} catalog rows {dict(kinds)}, "
              "dialogue/choice reproducible + 25x3 rows round-trip checked")
        print(f"Text region   : literal 0x4000-0x{SEN_LITERAL_HI:06X}, "
              "74 out-of-region + 4 in-region island noise rows archived, "
              "short literals catalogued")
        print("Text writeback: pad/overflow/code-map/control-tag self-tests OK")

    # Step 2: image-export stage.  Every figure below is re-derived from the
    # disc files / CSV, so a stale or hand-edited JSON report cannot pass.
    probe_path = ROOT / "work" / "extracted" / "image-probe.json"
    candidates_path = ROOT / "analysis" / "image-candidates.csv"
    if not probe_path.exists() or not candidates_path.exists():
        errors.append("image probe missing; run analysis/probe-images.py")
    else:
        with candidates_path.open(encoding="utf-8-sig", newline="") as fh:
            image_rows = list(csv.DictReader(fh))
        report = json.loads(probe_path.read_text(encoding="utf-8"))
        if report.get("files_scanned") != len(rows):
            errors.append("image-probe files_scanned != file-manifest row count")
        if len(image_rows) != report.get("files_scanned"):
            errors.append("image-candidates.csv row count != probe files_scanned")
        if report.get("selfcontained_bitmaps_confirmed") != 0:
            errors.append("probe claims a decodable ISO bitmap; verify before exporting")

        graphics = [r for r in image_rows if r["class"] == "compressed_graphics"]
        entropy = [float(r["body_entropy"]) for r in graphics if r["body_entropy"]]
        bit15 = [float(r["be16_bit15_ratio"]) for r in graphics if r["be16_bit15_ratio"]]
        ent_lo, ent_hi = (min(entropy), max(entropy)) if entropy else (0.0, 0.0)
        bit_lo, bit_hi = (min(bit15), max(bit15)) if bit15 else (0.0, 0.0)
        if not graphics or len(entropy) != len(graphics) or ent_lo < 6.5:
            errors.append("graphics bodies no longer high-entropy; rerun the probe")
        if not bit15 or len(bit15) != len(graphics) or bit_lo < 0.1:
            errors.append("BE16 bit15 ratio collapsed; uncompressed 16bpp may be present")
        ent_range = report.get("graphics_body_entropy_range", [])
        bit_range = report.get("graphics_be16_bit15_range", [])
        if (len(ent_range) != 2 or abs(ent_range[0] - ent_lo) > 0.01
                or abs(ent_range[1] - ent_hi) > 0.01):
            errors.append("image-probe entropy range does not match the CSV")
        if (len(bit_range) != 2 or abs(bit_range[0] - bit_lo) > 0.01
                or abs(bit_range[1] - bit_hi) > 0.01):
            errors.append("image-probe BE16 bit15 range does not match the CSV")

        pac_paths = sorted(unpacked.rglob("*.PAC"))
        pac_bad = []
        for p in pac_paths:
            try:
                if not verify_round_trip(p.read_bytes())["byte_exact"]:
                    pac_bad.append(p.name)
            except ValueError as exc:
                pac_bad.append(f"{p.name}: {exc}")
        if not pac_paths:
            errors.append("no PAC containers found in unpacked/japan")
        if pac_bad:
            errors.append(f"PAC split/rebuild not byte-exact: {pac_bad[:5]}")
        if len(pac_paths) != report.get("pac_containers_total"):
            errors.append("live PAC count != image-probe report")
        csv_exact = sum(1 for r in image_rows if r["pac_byte_exact"] == "yes")
        if csv_exact != len(pac_paths):
            errors.append("image-candidates.csv PAC byte_exact tally != live check")

        codec = codec_self_test(ROOT / "temp" / "image-codec")
        required = ("8bpp_roundtrip", "4bpp_roundtrip",
                    "negative_out_of_palette_rejected",
                    "negative_wrong_bpp_rejected",
                    "negative_byteorder_rejected")
        if not all(codec.get(k) is True for k in required):
            errors.append(f"image codec self-test failed: {codec}")
        # export-vdp.py has a hyphen in its name, so load it by path.
        spec = importlib.util.spec_from_file_location(
            "export_vdp", ROOT / "tools" / "export-vdp.py")
        export_vdp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(export_vdp)
        pipeline = export_vdp.synthetic_self_test()
        if pipeline["pipeline"]["roundtrip_ok"] != "yes":
            errors.append("VDP export pipeline PNG->raw round-trip failed")
        template = ROOT / "work" / "imageori" / "sprites-template.csv"
        if not template.exists():
            errors.append("sprites-template.csv missing; run python tools/export-vdp.py")
        else:
            with template.open(encoding="utf-8-sig", newline="") as fh:
                fields = csv.DictReader(fh).fieldnames
            if fields != export_vdp.SPRITE_FIELDS:
                errors.append("sprites-template.csv columns != exporter fields")

        print(f"Image probe   : {len(image_rows)} files classified, {len(graphics)} "
              f"compressed graphics, entropy {ent_lo:.3f}-{ent_hi:.3f}, "
              f"BE16 bit15 {bit_lo:.3f}-{bit_hi:.3f}, "
              "0 decodable ISO bitmaps")
        print(f"PAC           : {len(pac_paths)} containers split+rebuilt byte-exactly")
        print("Image codec   : 2 round-trips + 3 negative cases OK, "
              "VDP export pipeline byte-exact")

    # Step 3: header forensics.  Re-verify the block table against the disc
    # instead of trusting the exported CSV, and confirm the SDK formats were
    # really excluded (a loose "size matched" test would give false positives).
    header_json = ROOT / "work" / "extracted" / "header-probe.json"
    signature_csv = ROOT / "analysis" / "header-signatures.csv"
    blocks_csv = ROOT / "analysis" / "container-blocks.csv"
    if not (header_json.exists() and signature_csv.exists() and blocks_csv.exists()):
        errors.append("header forensics missing; run analysis/probe-headers.py")
    else:
        report = json.loads(header_json.read_text(encoding="utf-8"))
        with signature_csv.open(encoding="utf-8-sig", newline="") as fh:
            signatures = list(csv.DictReader(fh))
        with blocks_csv.open(encoding="utf-8-sig", newline="") as fh:
            blocks = list(csv.DictReader(fh))
        if report.get("files_scanned") != len(rows) or len(signatures) != len(rows):
            errors.append("header-probe files_scanned / CSV rows != manifest")
        magic = report.get("strict_magic_hits_first_32_bytes", {})
        if set(magic) != {"FORM"} or magic.get("FORM") != 1214:
            errors.append(f"unexpected strict magic hits: {magic}")
        containers = report.get("b_containers", {})
        b_rows = [r for r in signatures if r["class"] == "b_image_container"]
        if (containers.get("total") != 944 or containers.get("valid") != 944
                or len(b_rows) != 944 or containers.get("blocks_exported") != 4188
                or len(blocks) != 4188):
            errors.append("B-container counts differ between report and CSVs")
        if report.get("pac_containers", {}).get("byte_exact") != 34:
            errors.append("PAC byte-exact count != 34 in header report")
        official = report.get("official_cmp", {})
        dehuff = report.get("official_dehuff", {})
        if (official.get("file_start_strict_hits") != 0
                or official.get("container_block_strict_hits") != 0
                or any(dehuff.get(k) != 0 for k in
                       ("file_start_hits", "container_block_hits", "first_64k_window_hits"))):
            errors.append("an official SDK format unexpectedly matched; re-check decoders")
        cmp_tests = cmp_self_test()
        if not all(v is True for v in cmp_tests.values()):
            errors.append(f"saturn_cmp self-test failed: {cmp_tests}")
        container_tests = container_self_test()
        if not all(v is True for v in container_tests.values()):
            errors.append(f"container_codec self-test failed: {container_tests}")
        # Independent check: 25 exported block digests re-read from the disc.
        checked = 0
        for row in blocks[::max(1, len(blocks) // 25)]:
            src = unpacked / row["source"]
            if not src.exists():
                errors.append(f"block source missing: {row['source']}")
                continue
            raw = src.read_bytes()
            off, size = int(row["offset"], 16), int(row["size"])
            if hashlib.sha256(raw[off:off + size]).hexdigest().upper() != row["sha256"]:
                errors.append(f"block digest mismatch: {row['source']}#{row['index']}")
            checked += 1
        print(f"Headers       : {len(signatures)} files classified, "
              f"{len(b_rows)} B-containers, {len(blocks)} image blocks "
              f"({checked} digests re-read from disc)")
        print("SDK formats   : CMP 0/1010 + 0/4188, DEHUFF 0 hits; "
              "codec + container self-tests OK")

    if errors:
        print("\nFAILED:")
        for e in errors:
            print("  -", e)
        return 1
    if not check_image_pipeline(errors):
        print("\nFAILED:")
        for e in errors:
            print("  -", e)
        return 1
    print("\nOK: step-1 extraction, step-2 image tooling and step-3 header "
          "forensics are consistent with the original disc.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
