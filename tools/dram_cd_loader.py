"""SH-2 absolute-FAD CD -> expansion DRAM loader.

The generated entry probe returns to its original entry breakpoint. It must
be restored there before the game resumes. This is not a disc patch.
"""
from __future__ import annotations

import struct
import hashlib
import zlib

PAYLOAD_LBA = 273234
PAYLOAD_MAX = 150 * 2048
BOOT_SIZE = 38008
BOOT_BASE = 0x060F0000
BOOT_MD5 = 'a50356b0be999be11a4a139243bdb581'


def validate_payload(payload):
    if not 64 < len(payload) <= PAYLOAD_MAX:
        raise ValueError('MDRS payload must fit the reserved 300 KiB tail')
    magic, version, header = struct.unpack_from('>4sHH', payload)
    if magic != b'MDRS' or version not in (1, 2) or header != 64:
        raise ValueError('Unsupported MDRS header')
    font, font_len, advances, advance_len, index, count, data, data_len, crc = struct.unpack_from('>9I', payload, 8)
    if not (font == 64 and font_len % 28 == 0 and font_len // 28 == advance_len
            and advances == font + font_len and advances + advance_len <= index
            and index % 16 == data % 16 == 0 and index + count * 16 <= data
            and data + data_len == len(payload)):
        raise ValueError('Invalid MDRS section bounds')
    if zlib.crc32(payload[64:]) & 0xFFFFFFFF != crc:
        raise ValueError('MDRS CRC32 mismatch')
    if version == 2:
        import bisect
        code, buckets, runtime, runtime_size, entry = struct.unpack_from('>5I',payload,44)
        if not (index+count*16 <= code and code+advance_len*2 <= buckets
                and buckets+127*2 <= runtime and runtime+runtime_size <= data
                and runtime_size == 0x2000 and payload[runtime:runtime+4] == b'MSCN'
                and 0x22400000+runtime+0x80 <= entry < 0x22400000+runtime+0x1000):
            raise ValueError('Invalid shared code/runtime section bounds')
        codes = struct.unpack_from(f'>{advance_len}H',payload,code)
        if any(a>=b for a,b in zip(codes,codes[1:])):
            raise ValueError('Shared code table is not strictly ascending')
        expected = tuple(bisect.bisect_left(codes, lead<<8) for lead in range(0x81,0x100))
        if struct.unpack_from('>127H',payload,buckets) != expected:
            raise ValueError('Native font lead-byte buckets differ from code table')
    hashes = {}
    cursor = data
    for i in range(count):
        key, voice, offset, size = struct.unpack_from('>4I', payload, index + i * 16)
        identity = key if version == 1 else (key, voice)
        if version == 1 and identity in hashes:
            raise ValueError('Duplicate resource path hash in MDRS index')
        if offset != cursor or size < 12 or offset + size > len(payload):
            raise ValueError('Invalid MSUB index extent')
        chunk = payload[offset:offset + size]
        if identity in hashes and hashes[identity] != chunk:
            raise ValueError('Ambiguous audio identity in MDRS index')
        hashes[identity] = chunk
        if chunk[:4] != b'MSUB' or struct.unpack_from('>I', chunk, 4)[0] + 8 != size:
            raise ValueError('Invalid MSUB block size')
        if struct.unpack_from('>H', chunk, 8)[0] != voice:
            raise ValueError('MSUB voice number differs from resource index')
        pages = struct.unpack_from('>H',chunk,10)[0]
        pos = 12
        for page in range(pages):
            if pos+10 > len(chunk):
                raise ValueError('Truncated subtitle page')
            start,end,x,width,n = struct.unpack_from('>5H',chunk,pos)
            pos += 10
            if not (start < end and x+width<=320 and pos+n*2<=len(chunk)):
                raise ValueError('Invalid subtitle page bounds')
            slots = struct.unpack_from(f'>{n}H',chunk,pos)
            if any(g>=advance_len for g in slots):
                raise ValueError('Subtitle references a missing shared glyph')
            pos += n*2
        if pos != len(chunk):
            raise ValueError('Unparsed bytes after subtitle pages')
        cursor += size
    if cursor != len(payload):
        raise ValueError('Unindexed bytes after MSUB blocks')
    return {'bytes': len(payload), 'sectors': (len(payload) + 2047) // 2048,
            'crc32': f'{crc:08x}', 'sha256': hashlib.sha256(payload).hexdigest(),
            'resources': count, 'glyphs': advance_len}


def patch_boot(source, payload, lba=PAYLOAD_LBA):
    info = validate_payload(payload)
    if lba < PAYLOAD_LBA or lba + info['sectors'] > PAYLOAD_LBA + 150:
        raise ValueError('Payload outside the verified empty data-track tail')
    if len(source) != BOOT_SIZE or hashlib.md5(source).hexdigest() != BOOT_MD5:
        raise ValueError('Original BOOT fingerprint mismatch')
    loader, meta = build_boot_loader(fad=lba + 150, sectors=info['sectors'], payload_size=len(payload),
                                    payload_version=struct.unpack_from('>H',payload,4)[0])
    result = bytearray(source)
    struct.pack_into('>I', result, 0xEC, meta['address'])
    result.extend(loader)
    if len(result) > 19 * 2048:
        raise ValueError('BOOT loader would cross its original allocated extent')
    return bytes(result), {'payload': info, 'loader': meta, 'boot_size': len(result),
                            'original_boot_size': BOOT_SIZE, 'payload_lba': lba,
                            'boot_sha256': hashlib.sha256(result).hexdigest()}


class Builder:
    def __init__(self, address):
        self.address, self.data, self.labels, self.fixups = address, bytearray(), {}, []

    def word(self, value):
        self.data += struct.pack('>H', value)

    def label(self, name):
        self.labels[name] = len(self.data)

    def branch(self, opcode, name):
        self.fixups.append((len(self.data), opcode, name))
        self.word(opcode)

    def constant(self, reg, value):
        # Local literal islands keep every PC-relative load in range.
        if (self.address + len(self.data)) & 3:
            self.word(0x0009)
        self.word(0xD001 | reg << 8)
        self.word(0xA003)
        self.word(0x0009)
        self.word(0x0009)
        self.data += struct.pack('>I', value & 0xFFFFFFFF)

    def finish(self):
        for offset, opcode, name in self.fixups:
            disp = (self.labels[name] - offset - 4) // 2
            bits = 12 if opcode in (0xA000, 0xB000) else 8
            if not -(1 << (bits - 1)) <= disp < (1 << (bits - 1)):
                raise ValueError(f'branch out of range: {name}')
            struct.pack_into('>H', self.data, offset, opcode | disp & ((1 << bits) - 1))
        return bytes(self.data)


def build_entry_probe(address=0x06002000, fad=650, sectors=2,
                      destination=0x22400000, return_address=None):
    if address & 3 or destination & 3 or not 1 <= sectors <= 150:
        raise ValueError('unaligned probe or unsupported sector count')
    b = Builder(address)
    state = address + 0xF00
    serial = 0

    def name(prefix):
        nonlocal serial
        serial += 1
        return f'{prefix}_{serial}'

    def stage(value):
        b.constant(0, value)
        b.word(0x2B02)  # mov.l r0,@r11

    def wait(mask):
        loop, ready = name('wait'), name('ready')
        b.constant(6, 0x00400000)
        b.label(loop)
        b.word(0x6041)  # mov.w @r4,r0
        b.word(0xC800 | mask)
        b.branch(0x8B00, ready)
        b.word(0x4610)
        b.branch(0x8F00, loop)
        b.word(0x0009)
        b.branch(0xA000, 'failed')
        b.word(0x0009)
        b.label(ready)

    def command(values):
        # Wait for the previous command before touching CR1..CR4.
        wait(1)
        b.constant(0, 0xC000)
        b.word(0x2401)
        for i, value in enumerate(values):
            b.constant(0, value)
            b.word(0x2801)
            b.word(0x7804 if i < 3 else 0x78F4)
        wait(1)
        b.word(0x8586)  # CR4 acknowledge; leaves returned sector count in r0
        b.word(0x600D)  # extu.w r0,r0

    b.label('entry')
    for r in range(15):
        b.word(0x2F06 | r << 4)
    b.word(0x4F03)  # stc.l sr,@-r15
    b.constant(0, 0xF0)
    b.word(0x400E)  # mask interrupts while owning the CD command interface
    b.constant(11, state)
    stage(1)
    b.constant(0, 0x24FFFFFF)
    b.word(0x6000)
    b.word(0x885A)
    b.branch(0x8900, 'card')
    b.word(0x885C)
    b.branch(0x8900, 'card')
    b.branch(0xA000, 'failed')
    b.word(0x0009)
    b.label('card')
    b.constant(4, 0x25890008)
    b.constant(8, 0x25890018)
    b.constant(3, 0x25818000)
    b.constant(5, destination)
    for step, values in enumerate(((0x7500, 0, 0, 0),
                                   (0x483C, 0, 0, 0),
                                   (0x4401, 0, 0, 0),
                                   (0x4601, 0, 0, 0),
                                   (0x6000, 0, 0, 0),
                                   (0x3000, 0, 0, 0)), 2):
        stage(step)
        command(values)
        if step == 3:
            wait(0x40)
    stage(8)
    command((0x1080 | (fad >> 16), fad & 0xFFFF, 0x0080, sectors))
    b.constant(9, sectors)
    b.label('sector')
    stage(9)
    b.constant(10, 0x10000)
    b.label('poll')
    command((0x5100, 0, 0, 0))
    b.word(0x2008)
    b.branch(0x8B00, 'available')
    b.word(0x4A10)
    b.branch(0x8900, 'poll_timeout')
    b.branch(0xA000, 'poll')
    b.word(0x0009)
    b.label('poll_timeout')
    b.branch(0xA000, 'failed')
    b.word(0x0009)
    b.label('available')
    stage(10)
    command((0x6300, 0, 0, 1))
    wait(2)
    b.constant(2, 512)
    b.label('copy')
    b.word(0x6032)
    b.word(0x2502)
    b.word(0x7504)
    b.word(0x4210)
    b.branch(0x8F00, 'copy')
    b.word(0x0009)
    stage(11)
    command((0x0600, 0, 0, 0))
    wait(0x80)
    b.word(0x4910)
    b.branch(0x8900, 'complete')
    b.branch(0xA000, 'sector')
    b.word(0x0009)
    b.label('complete')
    stage(12)
    b.constant(0, 0x4D44524F)  # MDRO = transport complete (not payload CRC)
    b.word(0x1B01)  # mov.l r0,@(4,r11)
    b.branch(0xA000, 'return')
    b.word(0x0009)
    b.label('failed')
    b.constant(0, 0x4641494C)
    b.word(0x1B01)
    b.label('return')
    b.word(0x4F07)
    for r in reversed(range(15)):
        b.word(0x60F6 | r << 8)
    if return_address is None:
        b.branch(0xA000, 'entry')
        b.word(0x0009)
    else:
        # BOOT loads r14 once, then repeatedly calls overlays through it.
        # Restore the native entry target before the first tail call: later
        # overlays follow the original path and cannot load this a second time.
        b.constant(14, return_address)
        b.word(0x4E2B)
        b.word(0x0009)
    blob = b.finish()
    if len(blob) >= 0xF00:
        raise ValueError('loader exceeds temporary entry window')
    return blob, {'state': state, 'labels': {k: address + v for k, v in b.labels.items()},
                  'fad': fad, 'sectors': sectors, 'destination': destination}


def build_boot_loader(address=0x060F9478, fad=650, sectors=2,
                      destination=0x22400000, payload_size=None, payload_version=1):
    """Compact one-shot BOOT wrapper; fits BOOT's last allocated sector.

    BOOT literal +0xEC initially puts this address in r14. After loading,
    the wrapper restores r14=0x06002000 and tail-calls that overlay. Future
    BOOT dispatches retain the native target, so no DRAM guard is required.
    State is stored in the appended loader, never in the game's BSS.
    """
    if address & 3 or destination & 3 or not 1 <= sectors <= 150:
        raise ValueError('unaligned loader or sector count outside reserved tail')
    if payload_size is not None and not 64 < payload_size <= sectors * 2048:
        raise ValueError('payload size must fit the transferred sectors')
    b = Builder(address)
    literals, pools = [], {}

    def literal(reg, value):
        literals.append((len(b.data), reg, value))
        b.word(0)

    def call(label):
        b.branch(0xB000, label)
        b.word(0x0009)

    def far_if_zero(label):
        b.word(0x2008)
        b.word(0x8B01)
        b.branch(0xA000, label)
        b.word(0x0009)

    def cmd(label):
        literal(1, label)
        call('command')
        far_if_zero('failed')

    def wait(mask):
        b.word(0xE700 | mask)
        call('wait')
        far_if_zero('failed')

    for r in range(14):
        b.word(0x2F06 | r << 4)
    b.word(0x4F22)
    b.word(0x4F03)
    literal(0, 0xF0)
    b.word(0x400E)
    literal(11, 'state')
    b.word(0xE001)
    b.word(0x2B02)
    literal(0, 0x24FFFFFF)
    b.word(0x6000)
    b.word(0x885A)
    b.branch(0x8900, 'card')
    b.word(0x885C)
    b.branch(0x8900, 'card')
    b.branch(0xA000, 'failed')
    b.word(0x0009)
    b.label('card')
    literal(4, 0x25890008)
    literal(8, 0x25890018)
    literal(3, 0x25818000)
    literal(5, destination)
    cmd('abort')
    cmd('reset')
    wait(0x40)
    literal(1, 'setup')
    b.word(0xEA05)
    b.label('setup_loop')
    call('command')
    far_if_zero('failed')
    b.word(0x4A10)
    b.branch(0x8F00, 'setup_loop')
    b.word(0x0009)
    literal(9, sectors)
    b.label('sector')
    b.word(0xE002)
    b.word(0x2B02)
    literal(10, 0x10000)
    b.label('poll')
    cmd('count')
    b.word(0x60C3)  # use the CR4 snapshot taken by command's single acknowledge
    b.word(0x2008)
    b.branch(0x8B00, 'available')
    b.word(0x4A10)
    b.branch(0x8900, 'failed')
    b.branch(0xA000, 'poll')
    b.word(0x0009)
    b.label('available')
    cmd('get')
    wait(2)
    literal(2, 512)
    b.label('copy')
    for w in (0x6032, 0x2502, 0x7504, 0x4210):
        b.word(w)
    b.branch(0x8F00, 'copy')
    b.word(0x0009)
    cmd('end')
    wait(0x80)
    b.word(0x4910)
    b.branch(0x8B00, 'sector')
    if payload_size is not None:
        b.label('validate_payload')
        b.word(0xE003)
        b.word(0x2B02)
        literal(1, destination)
        b.word(0x6012)
        literal(2, 0x4D445253)  # MDRS
        b.word(0x3020)
        b.branch(0x8B00, 'failed')
        b.word(0x5011)
        literal(2, (payload_version << 16) | 64)
        b.word(0x3020)
        b.branch(0x8B00, 'failed')
        b.word(0x5018)  # data offset
        b.word(0x5219)  # data length
        b.word(0x302C)
        literal(2, payload_size)
        b.word(0x3020)
        b.branch(0x8B00, 'failed')
        b.word(0x5D1A)  # expected CRC32 at +40
        b.word(0x7140)
        literal(4, payload_size - 64)
        literal(3, 0xEDB88320)
        b.word(0xE2FF)
        b.label('crc_byte')
        b.word(0x6014)
        b.word(0x600C)
        b.word(0x220A)
        b.word(0xE508)
        b.label('crc_bit')
        b.word(0x4201)
        b.branch(0x8B00, 'crc_no_xor')
        b.word(0x223A)
        b.label('crc_no_xor')
        b.word(0x4510)
        b.branch(0x8B00, 'crc_bit')
        b.word(0x4410)
        b.branch(0x8B00, 'crc_byte')
        b.word(0x6227)
        b.word(0x32D0)
        b.branch(0x8B00, 'failed')
    literal(0, 0x4D445256 if payload_size is not None else 0x4D44524F)
    b.word(0x1B01)
    b.word(0xE00C)
    b.word(0x2B02)
    b.branch(0xA000, 'return')
    b.word(0x0009)
    b.label('failed')
    literal(0, 0x4641494C)
    b.word(0x1B01)
    b.label('return')
    b.word(0x4F07)
    b.word(0x4F26)
    for r in reversed(range(14)):
        b.word(0x60F6 | r << 8)
    literal(14, 0x06002000)
    b.word(0x4E2B)
    b.word(0x0009)

    # wait(r7=HIRQ mask), r0=success. Does not modify PR or command pointer.
    b.label('wait')
    literal(6, 0x400000)
    b.label('wait_loop')
    for w in (0x6041, 0x2078):
        b.word(w)
    b.branch(0x8B00, 'wait_ok')
    b.word(0x4610)
    b.branch(0x8F00, 'wait_loop')
    b.word(0x0009)
    b.word(0x000B)
    b.word(0xE000)
    b.label('wait_ok')
    b.word(0x000B)
    b.word(0xE001)

    # command(r1=4 words), advances r1 by eight bytes; r0=success.
    b.label('command')
    b.word(0x4F22)
    b.word(0xE701)
    call('wait')
    b.word(0x2008)
    b.branch(0x8900, 'command_return')
    literal(0, 0xC000)
    b.word(0x2401)
    for i in range(4):
        b.word(0x6015)
        b.word(0x2801)
        b.word(0x7804 if i < 3 else 0x78F4)
    b.word(0xE701)
    call('wait')
    b.word(0x2008)
    b.branch(0x8900, 'command_return')
    b.word(0x8586)
    b.word(0x6C03)  # preserve CR4 response before reading another CD register
    b.word(0x8580)  # command reject is status byte FF, not pause status 01
    b.word(0x4019)
    b.word(0x600C)
    b.word(0x88FF)
    b.branch(0x8900, 'command_reject')
    b.word(0xE001)
    b.branch(0xA000, 'command_return')
    b.word(0x0009)
    b.label('command_reject')
    b.word(0xE000)
    b.label('command_return')
    b.word(0x4F26)
    b.word(0x000B)
    b.word(0x0009)

    while len(b.data) & 3:
        b.word(0x0009)
    for label, values in [('abort', (0x7500, 0, 0, 0)),
                          ('reset', (0x483C, 0, 0, 0)),
                          ('setup', (0x4401, 0, 0, 0, 0x4601, 0, 0, 0,
                                     0x6000, 0, 0, 0, 0x3000, 0, 0, 0,
                                     0x1080 | fad >> 16, fad & 0xFFFF, 0x0080, sectors)),
                          ('count', (0x5100, 0, 0, 0)),
                          ('get', (0x6300, 0, 0, 1)),
                          ('end', (0x0600, 0, 0, 0))]:
        b.label(label)
        for value in values:
            b.word(value)
    b.label('state')
    b.data += bytes(8)
    for off, reg, value in literals:
        key = value
        resolved = address + b.labels[value] if isinstance(value, str) else value
        if key not in pools:
            pools[key] = len(b.data)
            b.data += struct.pack('>I', resolved)
        disp = (address + pools[key] - ((address + off + 4) & ~3)) // 4
        if not 0 <= disp <= 255:
            raise ValueError('compact loader literal exceeds SH-2 range')
        struct.pack_into('>H', b.data, off, 0xD000 | reg << 8 | disp)
    blob = b.finish()
    if len(blob) > 904:
        raise ValueError(f'BOOT last-sector capacity exceeded: {len(blob)}/904')
    return blob, {'state': address + b.labels['state'], 'bytes': len(blob),
                  'address': address, 'hook_literal': 0x060F00EC,
                  'fad': fad, 'sectors': sectors, 'destination': destination,
                  'payload_size': payload_size,
                  'labels': {k: address + v for k, v in b.labels.items()}}
