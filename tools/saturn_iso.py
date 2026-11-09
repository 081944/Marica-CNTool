"""Sega Saturn MODE1/2352 disc reader.

Shared by the unpack / font / text extraction tools. Only the data track
(Track 01, MODE1/2352) is interpreted as an ISO9660 volume; audio tracks are
listed but never touched.
"""
from __future__ import annotations

import csv
import hashlib
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

SECTOR_RAW = 2352
SECTOR_DATA = 2048
USER_DATA_OFFSET = 16


@dataclass
class Track:
    number: int
    mode: str
    file_name: str
    path: Path
    size: int = 0

    @property
    def sectors(self) -> int:
        return self.size // SECTOR_RAW if self.mode.startswith("MODE1") else 0


@dataclass
class Entry:
    path: str                  # ISO path, e.g. /FLD/M01/MAC004.DAT;1
    lba: int
    size: int
    is_dir: bool
    flags: int
    raw_name: str
    sectors: int = 0
    note: str = ""


@dataclass
class DiscInfo:
    system_id: str = ""
    volume_id: str = ""
    publisher: str = ""
    volume_space: int = 0
    block_size: int = 0
    ip: dict = field(default_factory=dict)


def parse_cue(cue_path: Path) -> list[Track]:
    """Parse a BIN/CUE sheet and resolve each FILE relative to the CUE."""
    text = cue_path.read_text(encoding="utf-8-sig", errors="replace")
    tracks: list[Track] = []
    current_file: str | None = None
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r'FILE\s+"([^"]+)"\s+(\S+)', line, re.I)
        if m:
            current_file = m.group(1)
            continue
        m = re.match(r"TRACK\s+(\d+)\s+(\S+)", line, re.I)
        if m and current_file:
            num, mode = int(m.group(1)), m.group(2).upper()
            path = cue_path.parent / current_file
            tracks.append(Track(num, mode, current_file, path,
                                path.stat().st_size if path.exists() else 0))
    return tracks


def clean_name(raw: str) -> str:
    """Strip the ISO9660 ;1 version suffix for the on-disk filename."""
    return re.sub(r";\d+$", "", raw)


class SaturnDisc:
    def __init__(self, cue_path: str | Path | None = None,
                 track_path: str | Path | None = None):
        """Read a disc through its CUE, or through a bare data track.

        ``track_path`` reads a single MODE1/2352 track directly (used by the
        build step to inspect its own patched output before a CUE exists).
        """
        if (cue_path is None) == (track_path is None):
            raise ValueError("pass exactly one of cue_path or track_path")
        if track_path is not None:
            self.track = Track(1, "MODE1/2352", Path(track_path).name,
                               Path(track_path).resolve(),
                               Path(track_path).stat().st_size)
            self.cue_path = self.track.path
            self.tracks = [self.track]
        else:
            self.cue_path = Path(cue_path).resolve()
            self.tracks = parse_cue(self.cue_path)
            data_tracks = [t for t in self.tracks if t.mode.startswith("MODE1")]
            if not data_tracks:
                raise ValueError("CUE has no MODE1 data track")
            self.track = data_tracks[0]
        if not self.track.path.exists():
            raise FileNotFoundError(self.track.path)
        self._fh = open(self.track.path, "rb")
        self.data_sectors = self.track.sectors
        self.info = self._read_info()
        self._entries: list[Entry] | None = None

    def close(self) -> None:
        self._fh.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def read_sector(self, lba: int) -> bytes:
        if lba < 0 or lba >= self.data_sectors:
            return b""
        self._fh.seek(lba * SECTOR_RAW + USER_DATA_OFFSET)
        return self._fh.read(SECTOR_DATA)

    def read_raw_sector(self, lba: int) -> bytes:
        if lba < 0 or lba >= self.data_sectors:
            return b""
        self._fh.seek(lba * SECTOR_RAW)
        return self._fh.read(SECTOR_RAW)

    def _read_info(self) -> DiscInfo:
        pvd = self.read_sector(16)
        if pvd[1:6] != b"CD001":
            raise ValueError("sector 16 is not an ISO9660 primary volume descriptor")
        ip = self.read_raw_sector(0)[16:0x100]
        # Saturn IP.BIN field layout (offsets are relative to the start of IP.BIN).
        def field(a: int, b: int) -> str:
            return ip[a:b].decode("latin1").strip()

        return DiscInfo(
            system_id=pvd[8:40].decode("latin1").strip(),
            volume_id=pvd[40:72].decode("latin1").strip(),
            publisher=pvd[318:446].decode("latin1").strip(),
            volume_space=struct.unpack_from("<I", pvd, 80)[0],
            block_size=struct.unpack_from("<H", pvd, 128)[0],
            ip={
                "signature": field(0x00, 0x10),
                "maker": field(0x10, 0x20),
                "product": field(0x20, 0x2a),
                "version": field(0x2a, 0x30),
                "date": field(0x30, 0x38),
                "device": field(0x38, 0x40),
                "area": field(0x40, 0x4a),
                "title": field(0x60, 0xd0),
                "ip_size": struct.unpack_from(">I", ip, 0xe0)[0],
            },
        )

    def _parse_dir(self, lba: int, size: int) -> list[tuple[str, int, int, int]]:
        out: list[tuple[str, int, int, int]] = []
        off = 0
        while off < size:
            blk = self.read_sector(lba + off // SECTOR_DATA)
            i = off % SECTOR_DATA
            if not blk:
                break
            rec_len = blk[i]
            if rec_len == 0:                      # padding to next sector
                off = (off // SECTOR_DATA + 1) * SECTOR_DATA
                continue
            rec = blk[i:i + rec_len]
            if len(rec) < 34:
                break
            ext = struct.unpack_from("<I", rec, 2)[0]
            ext_size = struct.unpack_from("<I", rec, 10)[0]
            flags = rec[25]
            name_len = rec[32]
            name = rec[33:33 + name_len].decode("latin1")
            out.append((name, ext, ext_size, flags))
            off += rec_len
        return out

    @property
    def entries(self) -> list[Entry]:
        if self._entries is None:
            root = self.read_sector(16)[156:190]
            root_lba = struct.unpack_from("<I", root, 2)[0]
            root_size = struct.unpack_from("<I", root, 10)[0]
            found: list[Entry] = []

            def walk(prefix: str, lba: int, size: int, depth: int = 0) -> None:
                for name, ext, ext_size, flags in self._parse_dir(lba, size):
                    if name in ("\x00", "\x01"):
                        continue
                    path = f"{prefix}/{name}"
                    is_dir = bool(flags & 2)
                    sectors = (ext_size + SECTOR_DATA - 1) // SECTOR_DATA
                    entry = Entry(path, ext, ext_size, is_dir, flags, name, sectors)
                    if ext + sectors > self.data_sectors:
                        entry.note = "cross_track_unavailable"
                    found.append(entry)
                    if is_dir and depth < 8:
                        walk(path, ext, ext_size, depth + 1)

            walk("", root_lba, root_size)
            self._entries = found
        return self._entries

    def files(self) -> list[Entry]:
        return [e for e in self.entries if not e.is_dir]

    def read(self, entry: Entry) -> bytes:
        """Read a file's user data. Cross-track placeholders return b''."""
        available = max(0, min(entry.sectors, self.data_sectors - entry.lba))
        if available == 0:
            return b""
        chunks = [self.read_sector(entry.lba + i) for i in range(available)]
        return b"".join(chunks)[:entry.size]

    def export(self, dest: str | Path, manifest: str | Path | None = None,
               progress_every: int = 250) -> dict:
        """Write all files to dest preserving the ISO directory layout."""
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        rows: list[dict] = []
        total = 0
        for idx, e in enumerate(self.files(), 1):
            rel = clean_name(e.path.lstrip("/"))
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            data = self.read(e)
            out.write_bytes(data)
            total += len(data)
            rows.append({
                "path": e.path,
                "output": rel.replace("\\", "/"),
                "lba": e.lba,
                "size": e.size,
                "sectors": e.sectors,
                "md5": hashlib.md5(data).hexdigest() if data else "",
                "note": e.note,
            })
            if progress_every and idx % progress_every == 0:
                print(f"  exported {idx} files ...", flush=True)
        if manifest:
            mp = Path(manifest)
            mp.parent.mkdir(parents=True, exist_ok=True)
            with mp.open("w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)
        return {
            "files": len(rows),
            "dirs": sum(1 for e in self.entries if e.is_dir),
            "bytes": total,
            "cross_track": [r["path"] for r in rows if r["note"]],
            "rows": rows,
        }
