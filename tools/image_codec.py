#!/usr/bin/env python3
"""Saturn VDP pixel codec used by the VRAM-dump image exporter.

The disc files themselves are custom-compressed and cannot be decoded yet
(see docs/image-export.md).  Once an emulator dumps VDP1 VRAM and VDP2 CRAM,
the *runtime* pixels are plain standard Saturn formats, so this module turns
them into PNGs and back without guessing.

Supported texture formats (matching Yabause's "Color mode" readout):
    4 BPP (16 color bank)   two pixels per byte, high nibble first
    8 BPP (128/256 color)   one byte per pixel
    16 BPP (RGB555)         two bytes per pixel, no palette

Palette words are 0BBBBBGGGGGRRRRR (BGR555).  Byte order and channel order
are configurable because emulator dumps differ; verify with the palette
preview PNG before trusting a dump.

Design rule learned the hard way in this project: a decode->encode round trip
that only reuses its own decoder is worthless.  `encode_indexed()` therefore
looks pixels up in an exact RGB->index table built from the *palette*, and
`self_test()` also runs negative cases (wrong byte order / wrong bpp) that
must fail.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PIL import Image

WORD_ORDER = ("big", "little")
CHANNEL_ORDER = ("bgr", "rgb")


def bgr555_palette(raw: bytes, *, offset: int = 0, count: int = 256,
                   word_order: str = "big", channel_order: str = "bgr") -> list[tuple[int, int, int]]:
    """Parse `count` 16-bit CRAM words into RGB triples."""
    if word_order not in WORD_ORDER or channel_order not in CHANNEL_ORDER:
        raise ValueError("invalid word/channel order")
    if offset < 0 or offset + count * 2 > len(raw):
        raise ValueError(f"palette window {offset}+{count * 2} exceeds {len(raw)} bytes")
    fmt = ">H" if word_order == "big" else "<H"
    out = []
    for i in range(count):
        word = int.from_bytes(raw[offset + i * 2: offset + i * 2 + 2],
                              "big" if word_order == "big" else "little")
        low, mid, high = word & 0x1F, (word >> 5) & 0x1F, (word >> 10) & 0x1F
        r, b = (low, high) if channel_order == "bgr" else (high, low)
        out.append((r * 255 // 31, mid * 255 // 31, b * 255 // 31))
    return out


def grayscale_palette(count: int = 256) -> list[tuple[int, int, int]]:
    return [(i * 255 // max(count - 1, 1),) * 3 for i in range(count)]


def _indices(raw: bytes, width: int, height: int, bpp: int,
             index_mask: int, index_or: int) -> list[int]:
    if bpp == 8:
        if len(raw) < width * height:
            raise ValueError("8bpp texture is shorter than width*height")
        return [index_or | (b & index_mask) for b in raw[:width * height]]
    if bpp == 4:
        need = (width * height + 1) // 2
        if len(raw) < need:
            raise ValueError("4bpp texture is shorter than width*height/2")
        out = []
        for byte in raw[:need]:
            out.append(index_or | ((byte >> 4) & index_mask))
            out.append(index_or | (byte & index_mask))
        return out[:width * height]
    raise ValueError(f"unsupported bpp: {bpp}")


def render_indexed(raw: bytes, width: int, height: int, bpp: int,
                   palette: list[tuple[int, int, int]], *,
                   index_mask: int = 0xFF, index_or: int = 0,
                   transparent_index: int | None = 0) -> Image.Image:
    """Render a VDP1 texture to RGBA PNG. Index 0 is transparent by default."""
    if width <= 0 or height <= 0:
        raise ValueError("invalid dimensions")
    indices = _indices(raw, width, height, bpp, index_mask, index_or)
    if not palette:
        raise ValueError("empty palette")
    image = Image.new("RGBA", (width, height))
    pixels = []
    for idx in indices:
        if not 0 <= idx < len(palette):
            raise ValueError(f"palette index {idx} out of range (palette has {len(palette)} entries)")
        r, g, b = palette[idx]
        alpha = 0 if transparent_index is not None and idx == transparent_index else 255
        pixels.append((r, g, b, alpha))
    image.putdata(pixels)
    return image


def render_16bpp(raw: bytes, width: int, height: int, *,
                 word_order: str = "big", channel_order: str = "bgr") -> Image.Image:
    if len(raw) < width * height * 2:
        raise ValueError("16bpp texture is too short")
    colors = bgr555_palette(raw, offset=0, count=width * height,
                            word_order=word_order, channel_order=channel_order)
    image = Image.new("RGBA", (width, height))
    image.putdata([(r, g, b, 255) for r, g, b in colors])
    return image


def encode_indexed(png_path: Path, width: int, height: int, bpp: int,
                   palette: list[tuple[int, int, int]], *,
                   index_mask: int = 0xFF, index_or: int = 0,
                   base_raw: bytes | None = None) -> bytes:
    """Re-encode an edited PNG into the original indexed byte stream.

    Every pixel colour must map to exactly one palette entry.  When several
    entries share a colour (common in CRAM), `base_raw` disambiguates by
    preserving the original index at that pixel.  A colour outside the
    palette is an error instead of being silently quantised.
    """
    with Image.open(png_path) as im:
        if im.size != (width, height):
            raise ValueError(f"{png_path.name}: expected {width}x{height}, got {im.size}")
        rgba = im.convert("RGBA").tobytes()
    pixels = [tuple(rgba[i:i + 4]) for i in range(0, len(rgba), 4)]
    lookup: dict[tuple[int, int, int], list[int]] = {}
    for i, rgb in enumerate(palette):
        lookup.setdefault(rgb, []).append(i)
    base_indices = (_indices(base_raw, width, height, bpp, index_mask, index_or)
                    if base_raw is not None else None)

    indices: list[int] = []
    for pos, (r, g, b, _a) in enumerate(pixels):
        candidates = lookup.get((r, g, b))
        if not candidates:
            raise ValueError(f"{png_path.name}: pixel {pos} colour {(r, g, b)} "
                             "is not in the source palette")
        if len(candidates) == 1:
            idx = candidates[0]
        elif base_indices is not None and base_indices[pos] in candidates:
            idx = base_indices[pos]
        else:
            raise ValueError(f"{png_path.name}: ambiguous palette colour at pixel {pos}")
        if bpp == 4 and not (0 <= idx - index_or <= 0x0F):
            raise ValueError(f"{png_path.name}: index {idx} does not fit 4bpp bank {index_or}")
        if bpp == 8 and not 0 <= idx < len(palette):
            raise ValueError(f"{png_path.name}: index {idx} outside palette")
        indices.append(idx)

    if bpp == 8:
        return bytes(indices)
    out = bytearray()
    for i in range(0, len(indices), 2):
        hi = (indices[i] - index_or) & 0x0F
        lo = (indices[i + 1] - index_or) & 0x0F if i + 1 < len(indices) else 0
        out.append((hi << 4) | lo)
    return bytes(out)


def _unique_palette() -> list[tuple[int, int, int]]:
    """256 pairwise-distinct RGB colours for unambiguous round-trip tests."""
    return [(i, 0 if i < 128 else 255, 255 - i) for i in range(256)]


def self_test(tmp_dir: Path) -> dict:
    """Positive + negative tests; wrong bpp / byte order / colours must fail."""
    tmp_dir.mkdir(parents=True, exist_ok=True)
    palette = _unique_palette()
    w = h = 16

    raw8 = bytes((i * 37 + 11) & 0xFF for i in range(w * h))
    p8 = tmp_dir / "selftest-8bpp.png"
    render_indexed(raw8, w, h, 8, palette, transparent_index=None).save(p8)
    back8 = encode_indexed(p8, w, h, 8, palette)
    assert back8 == raw8, "8bpp round trip failed"

    raw4 = bytes((i * 29 + 5) & 0xFF for i in range(w * h // 2))
    p4 = tmp_dir / "selftest-4bpp.png"
    render_indexed(raw4, w, h, 4, palette, index_mask=0x0F, transparent_index=None).save(p4)
    back4 = encode_indexed(p4, w, h, 4, palette, index_mask=0x0F)
    assert back4 == raw4, "4bpp round trip failed"

    # Negative 1: a colour outside the palette must be rejected, not quantised.
    bad = tmp_dir / "selftest-bad-colour.png"
    im = Image.open(p8).convert("RGBA")
    im.putpixel((0, 0), (1, 2, 3, 255))
    im.save(bad)
    rejected_bad_colour = False
    try:
        encode_indexed(bad, w, h, 8, palette)
    except ValueError:
        rejected_bad_colour = True
    assert rejected_bad_colour, "out-of-palette colour was silently accepted"

    # Negative 2: an 8bpp image must be rejected when read back as 4bpp,
    # and decoding the same bytes with the wrong bpp must change the pixels.
    rejected_wrong_bpp = False
    try:
        encode_indexed(p8, w, h, 4, palette, index_mask=0x0F)
    except ValueError:
        rejected_wrong_bpp = True
    assert rejected_wrong_bpp, "8bpp image was accepted as 4bpp"
    im_wrong = render_indexed(raw8, w, h, 4, palette, index_mask=0x0F,
                              transparent_index=None)
    im_right = render_indexed(raw8, w, h, 8, palette, transparent_index=None)
    assert im_wrong.tobytes() != im_right.tobytes(), "wrong bpp produced identical pixels"

    # Negative 3: a palette with the wrong byte order must change the colours.
    ramp = b"".join(int.to_bytes(i, 2, "little") for i in range(256))
    pal_le = bgr555_palette(ramp, word_order="little")
    pal_be = bgr555_palette(ramp, word_order="big")
    assert pal_le != pal_be, "byte-order change was not detected"

    # 16bpp render is deterministic and opaque.
    raw16 = bytes((i * 13) & 0xFF for i in range(w * h * 2))
    im16 = render_16bpp(raw16, w, h)
    assert im16.size == (w, h) and im16.getpixel((0, 0))[3] == 255

    return {
        "8bpp_roundtrip": back8 == raw8,
        "4bpp_roundtrip": back4 == raw4,
        "negative_out_of_palette_rejected": rejected_bad_colour,
        "negative_wrong_bpp_rejected": rejected_wrong_bpp,
        "negative_byteorder_rejected": pal_le != pal_be,
        "16bpp_render": list(im16.size),
    }


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--tmp", type=Path, default=Path("temp/image-codec"))
    args = ap.parse_args()
    if args.self_test:
        print(json.dumps(self_test(args.tmp), ensure_ascii=False, indent=2))
    else:
        ap.print_help()
