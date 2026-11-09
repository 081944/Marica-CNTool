"""DRAM subtitle runtime, adapted from hospi0-marica-kr subhook.py.
The VBlank lifecycle, END linking and dynamic priority are retained. Rendering
uses white ink with a one-pixel black outline on a transparent canvas.
Chinese shares the native text font; audio data remains unchanged.
Native SSND parsing selects a DRAM page stream by voice + AIFF-header key.
"""
import struct
from sh2asm import A

PLAY, READY = 0x0604D480, 0x0607A5CC
VOICE, VOICE2, VBO = 0x06003BE4, 0x06003E2C, 0x060020F8
SSND = 0x06079DDA
LIST, TEX, OWN = 0x25C00000, 0x25C76800, 0x25C77FC0
TEXA, OWNL = (TEX & 0x7FFFF) >> 3, (OWN & 0x7FFFF) >> 3
CRAM, COLR = 0x25F007E0, 0x60F0
W_, H_, ROWB, BMPSZ, YA = 320, 24, 160, 3840, 210
GY, GR0, GROWS = 4, 0, 14
PRIS = 0x0607B8E0


def build(base, font, advances, index, count):
    layout = dict(VAR=base+0x10, CODE=base+0x80, COMP=base+0x1000,
                  FONT=font, ADV=advances, INDEX=index, COUNT=count)
    a = code(layout)
    machine = a.build()
    if len(machine) > 0xF80:
        raise ValueError('Subtitle runtime overlaps composition buffer')
    blob = bytearray(0x2000)
    blob[:4] = b'MSCN'
    struct.pack_into('>5I', blob, 0x10, 0, 0, 0xFFFFFFFF, 0, 0)
    sprite = struct.pack('>16H', 0,0,0x0080,COLR,TEXA,(W_//8)<<8|H_,0,YA,*([0]*8))
    blob[0x30:0x70] = sprite + struct.pack('>16H',0x8000,*([0]*15))
    blob[0x80:0x80+len(machine)] = machine
    return bytes(blob), dict(labels=a.lab, layout=layout, code_bytes=len(machine),
                            renderer_reference='hospi0-marica-kr/tools/subhook.py')
class S(A):
    """A + 중간 리터럴 풀(ltorg) — mov.l @(d,PC) 는 1 KB 안이라 긴 코드는 풀을 나눠 둔다"""
    def __init__(s, base): super().__init__(base); s.pools = []; s.cur = []
    def ld(s, rn, val): s.fix.append((len(s.c), 'lit', (rn, val, len(s.pools)))); s.c.append(0); s.cur.append(val)
    def ltorg(s):
        """여기에 지금까지 쓴 리터럴을 둠 — 바로 앞이 무조건 분기·rts(지연 칸 포함) 뒤여야 함"""
        if (s.base + 2 * len(s.c)) % 4: s.c.append(0x0009)
        vals = list(dict.fromkeys(s.cur)); s.pools.append((len(s.c), vals)); s.c.extend([0, 0] * len(vals)); s.cur = []
    def build(s):
        if s.cur: s.ltorg()
        def val(v): return s.lab[v] if isinstance(v, str) else v
        for k, (at, vals) in enumerate(s.pools):
            for j, v in enumerate(vals):
                x = val(v) & 0xFFFFFFFF; s.c[at + 2 * j] = x >> 16; s.c[at + 2 * j + 1] = x & 0xFFFF
        for i, op, a in s.fix:
            pc = s.base + 2 * i
            if op == 'lit':
                rn, v, pk = a; at, vals = s.pools[pk]
                la = s.base + 2 * at + 4 * vals.index(v)
                d = la - ((pc & ~3) + 4); assert d >= 0 and d % 4 == 0 and d // 4 < 256, (hex(pc), d); s.c[i] = 0xD000 | (rn << 8) | d // 4
            else:
                d = (s.lab[a] - (pc + 4)) // 2
                if op in ('bra', 'bsr'): assert -2048 <= d < 2048; s.c[i] = (0xA000 if op == 'bra' else 0xB000) | (d & 0xFFF)
                else: assert -128 <= d < 128, (op, a, d); s.c[i] = {'bt': 0x8900, 'bf': 0x8B00, 'bts': 0x8D00, 'bfs': 0x8F00}[op] | (d & 0xFF)
        return b''.join(struct.pack('>H', x) for x in s.c)

    def mov(s, m, n): s.w(0x6003 | n << 8 | m << 4)
    def movi(s, i, n): s.w(0xE000 | n << 8 | (i & 0xFF))
    def addi(s, i, n): s.w(0x7000 | n << 8 | (i & 0xFF))
    def add(s, m, n): s.w(0x300C | n << 8 | m << 4)
    def sub(s, m, n): s.w(0x3008 | n << 8 | m << 4)
    def ldb(s, m, n): s.w(0x6000 | n << 8 | m << 4)          # mov.b @Rm,Rn
    def ldw(s, m, n): s.w(0x6001 | n << 8 | m << 4)
    def ldl(s, m, n): s.w(0x6002 | n << 8 | m << 4)
    def ldwp(s, m, n): s.w(0x6005 | n << 8 | m << 4)         # mov.w @Rm+,Rn
    def stb(s, m, n): s.w(0x2000 | n << 8 | m << 4)          # mov.b Rm,@Rn
    def stw(s, m, n): s.w(0x2001 | n << 8 | m << 4)
    def stl(s, m, n): s.w(0x2002 | n << 8 | m << 4)
    def ldld(s, d, m, n): assert d % 4 == 0; s.w(0x5000 | n << 8 | m << 4 | d // 4)     # mov.l @(d,Rm),Rn
    def stld(s, m, d, n): assert d % 4 == 0; s.w(0x1000 | n << 8 | m << 4 | d // 4)     # mov.l Rm,@(d,Rn)
    def ldwd(s, d, m): assert d % 2 == 0; s.w(0x8500 | m << 4 | d // 2)                # mov.w @(d,Rm),R0
    def extb(s, m, n): s.w(0x600C | n << 8 | m << 4)
    def extw(s, m, n): s.w(0x600D | n << 8 | m << 4)
    def cmpeq(s, m, n): s.w(0x3000 | n << 8 | m << 4)        # T = Rn == Rm
    def cmphs(s, m, n): s.w(0x3002 | n << 8 | m << 4)        # T = Rn >= Rm (부호 없음)
    def cmphi(s, m, n): s.w(0x3006 | n << 8 | m << 4)        # T = Rn > Rm (부호 없음)
    def cmpgt(s, m, n): s.w(0x3007 | n << 8 | m << 4)        # T = Rn > Rm (부호)
    def cmpge(s, m, n): s.w(0x3003 | n << 8 | m << 4)
    def tst(s, m, n): s.w(0x2008 | n << 8 | m << 4)
    def and_(s, m, n): s.w(0x2009 | n << 8 | m << 4)
    def or_(s, m, n): s.w(0x200B | n << 8 | m << 4)
    def andi(s, i): s.w(0xC900 | i)                          # and #i,R0
    def tsti(s, i): s.w(0xC800 | i)
    def cmpeqi(s, i): s.w(0x8800 | (i & 0xFF))
    def shll(s, n): s.w(0x4000 | n << 8)
    def shlr(s, n): s.w(0x4001 | n << 8)
    def shll2(s, n): s.w(0x4008 | n << 8)
    def shlr2(s, n): s.w(0x4009 | n << 8)
    def shll8(s, n): s.w(0x4018 | n << 8)
    def shll16(s, n): s.w(0x4028 | n << 8)
    def shlr8(s, n): s.w(0x4019 | n << 8)
    def dt(s, n): s.w(0x4010 | n << 8)
    def push(s, n): s.w(0x2F06 | n << 4)                     # mov.l Rn,@-r15
    def pop(s, n): s.w(0x60F6 | n << 8)                      # mov.l @r15+,Rn
    def pushpr(s): s.w(0x4F22)
    def poppr(s): s.w(0x4F26)
    def ldspr(s, m): s.w(0x402A | m << 8)
    def jsr(s, m): s.w(0x400B | m << 8)
    def jmp(s, m): s.w(0x402B | m << 8)
    def rts(s): s.w(0x000B)
    def nop(s): s.w(0x0009)


def code(lay):
    a = S(lay['CODE'])
    VAR = lay['VAR']
    for nm,tgt in (('vwrap',VOICE),('vwrap2',VOICE2)):
        a.L(nm)
        for r in (0,1): a.push(r)
        a.ld(1,VAR); a.stl(4,1); a.movi(0,0); a.stld(0,4,1); a.stld(0,16,1)
        a.movi(-1,0); a.stld(0,8,1)
        for r in (1,0): a.pop(r)
        a.ld(0,tgt); a.jmp(0); a.nop()
    a.ltorg()
    # The SSND handler has no PC-relative operands. Run lookup with every
    # native register/status saved, then execute its exact original body.
    a.L('ssnd')
    for r in range(8): a.push(r)
    a.pushpr(); a.w(0x4F03,0x4F12)  # SR, MACL
    a.ldl(4,1); a.ldld(4,1,1)  # FORM pointer (sound RAM: word reads only)
    a.ld(2,0x811C9DC5); a.ld(3,0x01000193); a.movi(27,4)
    a.L('hash_word'); a.ldwp(1,0); a.extw(0,0)
    a.mov(0,5); a.shlr8(5); a.w(0x225A,0x0237,0x021A)
    a.extb(0,5); a.w(0x225A,0x0237,0x021A)
    a.dt(4); a.br('bf','hash_word')
    a.ld(7,VAR); a.ldl(7,6)
    a.ld(1,lay['INDEX']); a.ld(4,lay['COUNT'])
    a.L('lookup')
    a.ldld(4,1,0); a.cmpeq(6,0); a.br('bf','lookup_next')
    a.ldl(1,0); a.cmpeq(2,0); a.br('bf','lookup_next')
    a.ldld(8,1,0); a.ld(3,0x22400008); a.add(3,0); a.stld(0,16,7)
    a.movi(0,0); a.stld(0,4,7); a.movi(-1,0); a.stld(0,8,7)
    a.br('bra','lookup_done'); a.nop()
    a.L('lookup_next'); a.addi(16,1); a.dt(4); a.br('bf','lookup')
    a.movi(0,0); a.stld(0,16,7)
    a.L('lookup_done')
    a.w(0x4F16,0x4F07); a.poppr()
    for r in reversed(range(8)): a.pop(r)
    a.w(0xE050,0x6442,0x6643,0x5361,0x7430,0x3538,0x7510,0x000B,0x0456)
    a.ltorg()
    a.L('prio'); a.ld(1, PRIS); a.w(0x6211, 0x8511, 0x6303)                                                         # r2 = PRISA, r3 = PRISB
    a.w(0x6033, 0x4019, 0xC907, 0x6403, 0xE503)                                                        # r4 = S3, r5 = 3
    a.w(0x6033, 0xC907, 0x3047); a.br('bf', 'pr2'); a.w(0x6403, 0xE502); a.L('pr2')                      # S2
    a.w(0x6023, 0x4019, 0xC907, 0x3047); a.br('bf', 'pr1'); a.w(0x6403, 0xE501); a.L('pr1')              # S1
    a.w(0x6023, 0xC907, 0x3047); a.br('bf', 'pr0'); a.w(0x6403, 0xE500); a.L('pr0')                      # S0
    a.w(0x6053, 0x4018, 0x4008, 0x4008, 0x4000, 0xCBF0)                                                # r0 = 번호<<13 | 0xF0
    a.ld(1, OWN + 6); a.w(0x2101); a.ld(1, VAR + 0x26); a.w(0x2101)                                      # OWN·견본 COLR
    a.rts(); a.nop()
    a.ltorg()
    # ── vbo
    a.L('vbo'); a.pushpr(); a.br('bsr', 'prio'); a.nop(); a.br('bsr', 'sub'); a.nop(); a.ld(0, VBO); a.jsr(0); a.nop(); a.poppr(); a.rts(); a.nop()
    # ── sub
    a.L('sub'); a.ld(6, VAR)
    # Central DRAM data: the native SSND parser marks the playback ready.                                                       # 콜백 자리 늘 우리 것
    a.ld(1, PLAY); a.ldb(1, 0); a.tsti(0xFF); a.br('bt', 'off')
    a.ldld(4, 6, 3); a.addi(1, 3); a.stld(3, 4, 6)                                                    # r3 = 프레임 +1
    a.ldld(16, 6, 0); a.tst(0, 0); a.br('bt', 'off')
    a.mov(0, 1); a.ldwd(0, 1); a.extw(0, 0); a.ldl(6, 2); a.cmpeq(2, 0); a.br('bf', 'off')
    a.ldwd(2, 1); a.extw(0, 5); a.addi(4, 1); a.movi(0, 4)                                            # r5 = 쪽 수, r1 = 첫 쪽, r4 = 쪽 번호
    a.L('pl'); a.cmphs(5, 4); a.br('bt', 'off')
    a.ldwd(0, 1); a.extw(0, 2); a.cmphs(2, 3); a.br('bf', 'pn')                                      # 프레임 >= 시작
    a.ldwd(2, 1); a.extw(0, 2); a.cmphs(2, 3); a.br('bf', 'show')                                    # 프레임 < 끝 → 이 쪽
    a.L('pn'); a.ldwd(8, 1); a.extw(0, 0); a.shll(0); a.addi(10, 1); a.add(0, 1); a.addi(1, 4); a.br('bra', 'pl'); a.nop()
    a.L('show'); a.ldld(8, 6, 0); a.cmpeq(4, 0); a.br('bt', 'crm')
    a.stld(4, 8, 6)
    a.pushpr(); a.mov(1, 4); a.br('bsr', 'render'); a.nop(); a.poppr(); a.ld(6, VAR)
    a.ld(1, lay['COMP']); a.ld(2, TEX); a.ld(5, BMPSZ // 4)
    a.L('cp'); a.ldl(1, 0); a.stl(0, 2); a.addi(4, 1); a.addi(4, 2); a.dt(5); a.br('bf', 'cp')
    a.L('crm'); a.ld(2, CRAM); a.ld(0, 0x0000); a.w(0x8121); a.ld(0, 0x7FFF); a.w(0x8122)
    W = a.w
    # 명령표 연결(PoC 그대로)
    a.L('link'); a.ld(1, READY); W(0x6012, 0x2008); a.br('bt', 'ret')
    a.ld(1, LIST); W(0xE700); a.ld(5, 3000)
    a.L('wl'); W(0x6011, 0x4011); a.br('bf', 'isend')
    # 명령 코드가 3·0xB 이상(없는 명령) = 게임이 END 없이 남긴 묵은 칸 → 여기를 끝으로 봄
    # (2026-10-25 실기 «리바이벌 도그» 장면: 0xE0 = 0x217B(jp2 호출→0번) — VDP1 은 0번부터 되풀이하다 프레임 바뀜, 훅은 END 를 못 찾아 자막 포기)
    W(0x6303, 0xC90F, 0x8803); a.br('bt', 'isend')
    W(0xE20B, 0x3022); a.br('bt', 'isend'); W(0x6033)
    W(0x4019, 0x4009, 0x4009, 0xC903)
    W(0x8801); a.br('bt', 'jmp')
    W(0x8802); a.br('bt', 'call')
    W(0x8803); a.br('bt', 'retn')
    W(0x7120); a.br('bra', 'wn'); W(0x0009)
    a.L('call'); W(0x6713, 0x7720)
    a.L('jmp'); W(0x8511, 0x600D, 0x4008, 0x4000); a.ld(1, LIST); W(0x310C); a.br('bra', 'wn'); W(0x0009)
    a.L('retn'); W(0x6173)
    a.L('wn'); W(0x4510); a.br('bf', 'wl'); a.br('bra', 'ret'); W(0x0009)
    a.L('isend'); a.ld(2, OWN + 32); W(0x3120); a.br('bt', 'ret')
    W(0x6263, 0x7220); a.ld(3, OWN); W(0xE520)
    a.L('tc'); W(0x6025, 0x2301, 0x7302, 0x4510); a.br('bf', 'tc')
    a.ld(0, 0x5000); W(0x2101); a.ld(0, OWNL); W(0x8111); W(0x1613)
    a.L('ret'); W(0x000B, 0x0009)
    a.L('off'); W(0x5163, 0x2118); a.br('bt', 'off2')
    W(0x6011, 0x600D); a.ld(2, 0x5000); W(0x3020); a.br('bf', 'off1')
    W(0x8511, 0x600D); a.ld(2, OWNL); W(0x3020); a.br('bf', 'off1')
    a.ld(0, 0x8000); W(0x2101)
    a.L('off1'); W(0xE000, 0x1603)
    a.L('off2'); W(0xE0FF, 0x1602, 0x000B, 0x0009)
    a.ltorg()

    # ── render(r4 = 쪽): r8~r14 보존
    a.L('render')
    for n in (8, 9, 10, 11, 12, 13, 14): a.push(n)
    a.pushpr()
    a.mov(4, 14)
    a.ld(1, lay['COMP']); a.ld(2, BMPSZ // 4); a.movi(0, 0)                                          # 지움
    a.L('rc'); a.stl(0, 1); a.addi(4, 1); a.dt(2); a.br('bf', 'rc')
    # Transparent canvas; only glyph ink and its one-pixel black outline.
    a.ldwd(4, 14); a.extw(0, 8)                                                                  # r8 = x
    # 글자들: r8 = x, r13 = 남은 글자, r12 = 글자 번호 자리
    a.ldwd(8, 14); a.extw(0, 13); a.mov(14, 12); a.addi(10, 12)
    a.tst(13, 13); a.br('bt', 'rdone')
    a.L('gl'); a.ldwp(12, 0); a.extw(0, 0)
    a.ld(1, lay['ADV']); a.add(0, 1); a.ldb(1, 11); a.extb(11, 11)                                  # r11 = 너비
    a.mov(0, 1); a.shll2(1); a.shll2(0); a.shll2(0); a.shll(0); a.sub(1, 0)                          # r0 = 번호×28
    a.ld(10, lay['FONT']); a.add(0, 10)                                                              # r10 = 그림(28 B = 1~14행)
    a.movi(GY + GR0, 9)                                                                              # r9 = y
    a.L('grow'); a.ldwp(10, 14); a.extw(14, 14); a.tst(14, 14); a.br('bt', 'gnext')
    a.shll16(14); a.mov(8, 4)                                                                        # r4 = 화소 x
    a.L('gcol'); a.shll(14); a.br('bf', 'gskip')
    # Fill all eight neighbours only where transparent, preserving white ink
    # already drawn by earlier pixels or adjacent glyphs.
    a.push(4)
    for dx, dy in ((-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1)):
        a.pop(4); a.push(4)
        if dx: a.addi(dx, 4)
        a.mov(9, 5)
        if dy: a.addi(dy, 5)
        a.movi(1, 6); a.movi(1, 7); a.br('bsr', 'pix'); a.nop()
    a.pop(4); a.mov(9, 5); a.movi(2, 6); a.movi(0, 7); a.br('bsr', 'pix'); a.nop()
    a.L('gskip'); a.addi(1, 4); a.tst(14, 14); a.br('bf', 'gcol')
    a.L('gnext'); a.addi(1, 9); a.mov(9, 0); a.cmpeqi(GY + GR0 + GROWS); a.br('bf', 'grow')
    a.add(11, 8); a.dt(13); a.br('bf', 'gl')
    a.L('rdone'); a.poppr()
    for n in (14, 13, 12, 11, 10, 9, 8): a.pop(n)
    a.rts(); a.nop()
    a.ltorg()
    # pix(r4=x, r5=y, r6=colour, r7=1: write only on transparent pixels).
    a.L('pix'); a.ld(0, W_); a.cmphs(0, 4); a.br('bt', 'pret'); a.movi(H_, 0); a.cmphs(0, 5); a.br('bt', 'pret')
    a.mov(5, 1); a.shll2(1); a.shll2(1); a.shll(1); a.mov(1, 0); a.shll2(0); a.add(1, 0)              # y*32 · y*128 → y*160
    a.mov(4, 1); a.shlr(1); a.add(1, 0); a.ld(2, lay['COMP']); a.add(0, 2)                          # r2 = 바이트 자리
    a.ldb(2, 1); a.extb(1, 1); a.mov(4, 0); a.tsti(1); a.br('bf', 'podd')
    a.mov(1, 3); a.shlr2(3); a.shlr2(3)                                                              # 짝수 = 윗 4비트
    a.tst(7, 7); a.br('bt', 'pe1'); a.tst(3, 3); a.br('bf', 'pret')
    a.L('pe1'); a.mov(1, 0); a.andi(0x0F); a.mov(6, 3); a.shll2(3); a.shll2(3); a.or_(3, 0); a.stb(0, 2); a.rts(); a.nop()
    a.L('podd'); a.mov(1, 0); a.andi(0x0F); a.mov(0, 3)
    a.tst(7, 7); a.br('bt', 'po1'); a.tst(3, 3); a.br('bf', 'pret')
    a.L('po1'); a.mov(1, 0); a.andi(0xF0); a.or_(6, 0); a.stb(0, 2)
    a.L('pret'); a.rts(); a.nop()
    return a



