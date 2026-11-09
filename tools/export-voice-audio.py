"""Export original AIFF voices to lossless PCM16 WAV for external ASR.

Keeps resource directories and prefixes filenames with the full resource path,
so a recognition website can return unambiguous filenames. Never edits ROMs,
source audio, or hand-written transcripts. No normalization/resampling/denoise.
"""
from __future__ import annotations

import argparse
from array import array
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[1]


def parse_aiff(data: bytes):
    if data[:4] != b"FORM" or data[8:12] != b"AIFF":
        raise ValueError("expected uncompressed FORM AIFF")
    end = int.from_bytes(data[4:8], "big") + 8
    if end != len(data):
        raise ValueError("AIFF FORM size mismatch")
    chunks = {}
    notes = []
    offset = 12
    while offset + 8 <= end:
        tag = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "big")
        if offset + 8 + size > end:
            if b"COMM" in chunks and b"SSND" in chunks:
                notes.append(f"ignored {end - offset} trailing non-chunk container bytes after complete audio")
                offset = end
                break
            raise ValueError("truncated AIFF chunk before complete audio")
        if tag in (b"COMM", b"SSND"):
            if tag in chunks:
                raise ValueError("duplicate AIFF audio chunk")
            chunks[tag] = data[offset + 8:offset + 8 + size]
        offset += 8 + size + (size & 1)
    if offset != end:
        raise ValueError("trailing partial AIFF chunk")
    comm, sound = chunks[b"COMM"], chunks[b"SSND"]
    channels, frames, bits = struct.unpack_from(">HIH", comm)
    sign_exp, mantissa = struct.unpack_from(">HQ", comm, 8)
    if sign_exp & 0x8000 or sign_exp & 0x7FFF in (0, 0x7FFF):
        raise ValueError("unsupported AIFF sample rate")
    rate_float = math.ldexp(mantissa, (sign_exp & 0x7FFF) - 16383 - 63)
    rate = round(rate_float)
    if rate <= 0:
        raise ValueError("invalid AIFF sample rate")
    if abs(rate - rate_float) > 0.001:
        notes.append(f"WAV requires integer rate: {rate_float:.10g} rounded to {rate}; PCM samples unchanged")
    if channels != 1 or bits != 8:
        raise ValueError(f"unexpected source format: {channels} channels, {bits} bits")
    sound_offset, block_size = struct.unpack_from(">II", sound)
    start = 8 + sound_offset
    pcm = sound[start:start + frames * channels]
    if len(pcm) != frames * channels or len(sound) != start + len(pcm):
        raise ValueError("AIFF sample count/SSND size mismatch")
    return {"channels": channels, "frames": frames, "source_bits": bits,
            "sample_rate": rate, "source_sample_rate": rate_float,
            "block_size": block_size, "notes": notes}, pcm


def pcm16(pcm):
    samples = array("h", ((v if v < 128 else v - 256) << 8 for v in pcm))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=ROOT / "unpacked/japan")
    ap.add_argument("--output", type=Path, default=ROOT / "work/audio")
    args = ap.parse_args()
    sources = sorted(p for p in args.source.rglob("*") if p.is_file() and p.suffix.lower() in (".aif", ".aiff"))
    if not sources:
        raise SystemExit("No AIFF voices found")
    args.output.mkdir(parents=True, exist_ok=True)
    records = []
    groups = Counter()
    for number, source in enumerate(sources, 1):
        relative = source.relative_to(args.source)
        original = source.read_bytes()
        try:
            info, raw = parse_aiff(original)
        except (ValueError, KeyError, struct.error) as exc:
            raise ValueError(f"{source}: {exc}") from exc
        converted = pcm16(raw)
        filename = "_".join(relative.with_suffix("").parts) + ".wav"
        destination = args.output / "wav" / relative.parent / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            with wave.open(str(destination), "rb") as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()) != (1, 2, info["sample_rate"], info["frames"]) or wav.readframes(info["frames"]) != converted:
                    raise ValueError(f"existing WAV differs: {destination}")
        else:
            with wave.open(str(destination), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(info["sample_rate"])
                wav.writeframes(converted)
        # Independent readback of both container metadata and every PCM sample.
        with wave.open(str(destination), "rb") as wav:
            decoded = wav.readframes(wav.getnframes())
            if wav.getnframes() != info["frames"] or wav.getframerate() != info["sample_rate"]:
                raise ValueError(f"WAV header verification failed: {destination}")
        if decoded[::2] != bytes(len(raw)) or decoded[1::2] != raw:
            raise ValueError(f"lossless PCM verification failed: {destination}")
        group = relative.parent.as_posix()
        groups[group] += 1
        records.append({"audio_id": filename[:-4], "resource_path": relative.as_posix(),
                        "voice_number": relative.stem.removeprefix("PCM"), "group": group,
                        "duration_seconds": round(info["frames"] / info["sample_rate"], 6),
                        "sample_rate": info["sample_rate"], "channels": 1,
                        "source_sample_rate": info["source_sample_rate"],
                        "format_notes": "; ".join(info["notes"]),
                        "source_bits": 8, "wav_bits": 16, "frames": info["frames"],
                        "wav_path": destination.relative_to(args.output).as_posix(),
                        "source_sha256": hashlib.sha256(original).hexdigest(),
                        "pcm16_sha256": hashlib.sha256(converted).hexdigest()})
        if number % 100 == 0 or number == len(sources):
            print(f"Exported and verified {number}/{len(sources)}", flush=True)
    with (args.output / "manifest.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    summary = {"files": len(records), "groups": dict(groups),
               "total_duration_seconds": sum(r["frames"] / r["sample_rate"] for r in records),
               "wav_bytes": sum((args.output / r["wav_path"]).stat().st_size for r in records),
               "longest": sorted(records, key=lambda r: r["duration_seconds"], reverse=True)[:10],
               "format_exceptions": [{"resource_path": r["resource_path"], "notes": r["format_notes"]}
                                     for r in records if r["format_notes"]],
               "verification": "every output read back; original signed PCM8 recovered exactly from PCM16"}
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    readme = """# 语音识别用 WAV

所有 WAV 均从原盘 AIFF 转换为 16-bit PCM，保留全部原始样本和声道。
整数采样率原样保留；PCM0224.AIF 的非整数采样率采用最接近的整数 22255 Hz，
没有重采样，约 21 秒音频的时长变化不足 0.5 毫秒。异常信息见 manifest 和 summary。
PCM5312.AIF 在完整音频后有 116 字节非标准尾数据，导出时不把它当作声音。
没有降噪、音量归一化或有损压缩；16-bit 容器不会增加原录音的信息量。

文件按原资源目录分组，同时在文件名中保留目录前缀，例如
`wav/FLD/M00/FLD_M00_PCM0101.wav`，避免网站返回同名结果时无法对应。
`manifest.csv` 记录来源、编号、时长、音频哈希与 WAV 路径。

上传识别时选择“日语转写/日语原文”，先不要直接翻译成中文。
网站若能输出 SRT/JSON，可同时保留；纯 TXT 也可以，后续可在本地对齐音频生成时间戳。
请保留完整文件名。后续按原文校对、统一专有名词后再翻译。
识别结果请单独放到 `work/audio/asr-results/`，不要修改 WAV 或 manifest。

建议先试 `FLD/M00` 中编号 0101–0104 的几条，再批量处理其余语音。
`SEN/P00`、`SEN/P01`、`SEN/P02` 为另一组资源，同编号不代表同一段音频，不能混并。
本清单没有宣称模拟器中的每个编号已经唯一映射到实际资源目录。
"""
    (args.output / "README.md").write_text(readme, encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("files", "total_duration_seconds", "wav_bytes", "verification")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
