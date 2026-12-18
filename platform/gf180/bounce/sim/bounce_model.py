#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""bounce_model.py: what st7735_bounce (rtl/, upstream, unchanged) puts on its SPI wires, as the Pico captures it.
One step = one SPI period; captured: the steps with CS low, {D/C, MOSI} read at the SCK fall (the design changes MOSI,
D/C and CS together with the SCK rise: HALF_SPI_PERIOD = 1). Pico word = 8 steps, first step in bits 31:28, nibble =
{CS, SCK, D/C, MOSI} (CS and SCK must read 0); CRC-32/MPEG-2 over the words' little-endian bytes (= DMA sniffer).
Segments (one CRC each): init = start-up commands + RAMWR of frame 0; per frame k: body = pixels 0..20478, tail =
pixel 20479 + the next RAMWR. From frame 1 on the RAMWR is 16 bits: the controller enters it with current_byte_pos = 15,
CMD_RAMWR[15:8] is out of range (X in RTL sim), synthesis made it 0 (gate-level sim) = a NOP byte, then 0x2C.
The tail's pixel is latched 1 clk after frame_done moves the text: it uses frame k+1's position (single-cycle path
text_x/y -> pixel_buffer, the design's slowest; it only reaches this pixel).
  bounce_model.py crc-table > ../pico/bounce_crc.py
  bounce_model.py check <cap.txt> <upstream tb_st7735.v> [--rtl]   # tb capture = model (--rtl: X allowed in the NOP)
"""
import re
import sys
import zlib

W, H = 160, 128                       # st7735_bounce SCREEN_WIDTH / SCREEN_HEIGHT
STEP = 2                              # st7735_bounce: video_generator STEP
TEXT_W, TEXT_H = 64, 16
TEXT_MAX_X, TEXT_MAX_Y = W - TEXT_W, H - TEXT_H
TEXT_X0, TEXT_Y0 = 10, 20             # video_generator reset position, moving right / down
BLUE, YELLOW = 0xF800, 0x07FF
GLYPH = 8
FONT = (0xFE, 0x80, 0xF0, 0x80, 0x80, 0x80, 0x80, 0x00, 0x18, 0x3C, 0x66, 0x66, 0x7E, 0x66, 0x66, 0x00,
        0xFC, 0x42, 0x42, 0x7C, 0x42, 0x42, 0xFC, 0x00, 0x00, 0x00, 0x42, 0x42, 0x42, 0x42, 0x7E, 0x00,
        0x18, 0x08, 0x08, 0x08, 0x08, 0x08, 0x3E, 0x00, 0x00, 0x00, 0x3C, 0x42, 0x42, 0x42, 0x3C, 0x00,
        0x00, 0x00, 0x42, 0x42, 0x42, 0x42, 0x7E, 0x00, 0x00, 0x00, 0x3C, 0x60, 0x3C, 0x06, 0x3C, 0x00)
MASK3 = 7

CMD, DATA = 0, 1
MADCTL, COLMOD = 0x68, 0x05
INIT = ((CMD, 0x01), (CMD, 0x11), (CMD, 0x36), (DATA, MADCTL), (CMD, 0x3A), (DATA, COLMOD),
        (CMD, 0x2A), (DATA, 0), (DATA, 0), (DATA, 0), (DATA, W - 1),
        (CMD, 0x2B), (DATA, 0), (DATA, 0), (DATA, 0), (DATA, H - 1), (CMD, 0x29))
RAMWR = (CMD, 0x2C)
NOP = (CMD, 0x00)                     # CMD_RAMWR[15:8] as synthesized
BYTE_BITS, PIXEL_BITS = 8, 16

# clk counts from sw0 high to a step's SCK fall (st7735_bounce constants; checked against the RTL in tb_bounce_top.sv)
FREQ_MAIN, FREQ_SPI = 5_000_000, 2_500_000
CLK_PER_STEP = 2                      # HALF_SPI_PERIOD = 1: SCK toggles every clk
SCK_FALL_CLKS = 1                     # a step's SCK fall comes 1 clk after its launch
RST_DONE = FREQ_MAIN // 5             # clk from reset release to the first SPI step
SYNC_CLKS = 2                         # sw0 synchroniser
GAP_STEPS = 2                         # per pixel: request + latch steps, CS high
INTERVAL_SWRESET = FREQ_SPI // 4 + 1  # steps, CS high (>= compare counts from 0)
INTERVAL_DISPON = FREQ_SPI // 20 + 1
PIXELS = W * H
INIT_STEPS = len(INIT) * BYTE_BITS
SEG_INIT_STEPS = INIT_STEPS + BYTE_BITS                      # + RAMWR of frame 0
BODY_STEPS = (PIXELS - 1) * PIXEL_BITS
TAIL_STEPS = PIXEL_BITS + 2 * BYTE_BITS                      # last pixel, NOP, RAMWR
INIT_END_CLKS = SYNC_CLKS + RST_DONE + (INIT_STEPS + 2 * INTERVAL_SWRESET) * CLK_PER_STEP + SCK_FALL_CLKS
SEG_INIT_CLKS = INIT_END_CLKS + (INTERVAL_DISPON + BYTE_BITS) * CLK_PER_STEP
BODY_CLKS = (PIXELS - 1) * (PIXEL_BITS + GAP_STEPS) * CLK_PER_STEP
TAIL_CLKS = (GAP_STEPS + TAIL_STEPS) * CLK_PER_STEP
FRAME_CLKS = BODY_CLKS + TAIL_CLKS

STEPS_PER_WORD = 8
NIBBLE = 4
WORD_BYTES = 4
CRC_INIT = 0xFFFFFFFF
TABLE_FRAMES = 64


def _rev8():
    return bytes(int(f"{b:08b}"[::-1], 2) for b in range(256))


REV8 = _rev8()


def rev32(v):
    return int(f"{v:032b}"[::-1], 2)


def crc32_mpeg2(data, crc=CRC_INIT):
    """CRC-32/MPEG-2 (poly 04C11DB7, MSB first, no xorout) via zlib on bit-reversed bytes; crc = running value."""
    return rev32(zlib.crc32(bytes(data).translate(REV8), rev32(crc) ^ CRC_INIT) ^ CRC_INIT)


def bits(dc, byte, n=BYTE_BITS):
    return [(dc << 1) | ((byte >> i) & 1) for i in range(n - 1, -1, -1)]


def words(steps):
    """steps (nibbles) -> bytes as the Pico DMA sees them (8 steps per LE word, first step in the top nibble)."""
    assert len(steps) % STEPS_PER_WORD == 0
    out = bytearray()
    for i in range(0, len(steps), STEPS_PER_WORD):
        w = 0
        for s in steps[i:i + STEPS_PER_WORD]:
            w = (w << NIBBLE) | s
        out += w.to_bytes(WORD_BYTES, "little")
    return bytes(out)


def _move(p, up, hi):
    if up:
        return (hi, 0) if p + STEP >= hi else (p + STEP, 1)
    return (0, 1) if p <= STEP else (p - STEP, 0)


def positions(n):
    x, y, dx, dy = TEXT_X0, TEXT_Y0, 1, 1
    for _ in range(n + 1):
        yield x, y
        x, dx = _move(x, dx, TEXT_MAX_X)
        y, dy = _move(y, dy, TEXT_MAX_Y)


def pixel(px, py, tx, ty):
    if not (tx <= px < tx + TEXT_W and ty <= py < ty + TEXT_H):
        return BLUE
    rx, ry = px - tx, py - ty
    char, col, row = ~(rx >> 3) & MASK3, ~rx & MASK3, ~(ry >> 1) & MASK3     # FLIP = 1
    return YELLOW if (FONT[char * GLYPH + row] >> (GLYPH - 1 - col)) & 1 else BLUE


PIX_STEPS = {c: bits(DATA, c, PIXEL_BITS) for c in (BLUE, YELLOW)}
PIX_BYTES = {c: words(v) for c, v in PIX_STEPS.items()}


def frame_steps(pos, nxt):
    """(body, tail) steps of one frame"""
    body = []
    for py in range(H):
        for px in range(W):
            if (px, py) != (W - 1, H - 1):
                body += PIX_STEPS[pixel(px, py, *pos)]
    tail = PIX_STEPS[pixel(W - 1, H - 1, *nxt)] + bits(*NOP) + bits(*RAMWR)
    return body, tail


def frame_words(pos, nxt):
    body = b"".join(PIX_BYTES[pixel(px, py, *pos)] for py in range(H) for px in range(W) if (px, py) != (W - 1, H - 1))
    return body, words(PIX_STEPS[pixel(W - 1, H - 1, *nxt)] + bits(*NOP) + bits(*RAMWR))


def init_steps():
    return [s for dc, b in INIT + (RAMWR,) for s in bits(dc, b)]


def frames(n):
    """[(body bytes, tail bytes)] as the Pico DMA sees them"""
    pos = list(positions(n))
    return [frame_words(pos[k], pos[k + 1]) for k in range(n)]


def crc_table(n=TABLE_FRAMES):
    print("# SPDX-FileCopyrightText: 2026 Marcel Jung\n# SPDX-License-Identifier: Apache-2.0")
    print("# generated by sim/bounce_model.py crc-table: CRC-32/MPEG-2 per captured segment (do not edit)")
    for k in ("SEG_INIT_STEPS", "BODY_STEPS", "TAIL_STEPS"):
        print(f"{k.replace('STEPS', 'WORDS')} = {globals()[k] // STEPS_PER_WORD}")
    for k in ("SEG_INIT_CLKS", "BODY_CLKS", "TAIL_CLKS", "FRAME_CLKS"):
        print(f"{k} = {globals()[k]}")
    print(f"CRC_INIT = 0x{crc32_mpeg2(words(init_steps())):08x}")
    fr = frames(n)
    for name, i in (("CRC_BODY", 0), ("CRC_TAIL", 1)):
        crcs = [crc32_mpeg2(f[i]) for f in fr]
        print(f"{name} = (")
        for j in range(0, n, 8):
            print("    " + " ".join(f"0x{c:08x}," for c in crcs[j:j + 8]))
        print(")")
    crc, runs = crc32_mpeg2(words(init_steps())), []        # single mode: init + k frames as one segment
    for body, tail in fr:
        crc = crc32_mpeg2(tail, crc32_mpeg2(body, crc))
        runs.append(crc)
    print("CRC_RUN = (")
    for j in range(0, n, 8):
        print("    " + " ".join(f"0x{c:08x}," for c in runs[j:j + 8]))
    print(")")


def check(cap, upstream_tb, rtl):
    """cap: tb_bounce_top.sv log, 'S <nibble>' per captured step, 'T seg <clk>' per segment end."""
    steps, ends = [], []
    for line in open(cap):
        f = line.split()
        if f[0] == "S":
            steps.append(f[1])
        elif f[0] == "T":
            ends.append(int(f[2]))
    fails = []
    n_fr = (len(steps) - SEG_INIT_STEPS) // (BODY_STEPS + TAIL_STEPS)
    if n_fr < 2:
        fails.append(f"capture too short: {len(steps)} steps")
    want = list(init_steps())
    nop_at = []
    pos = list(positions(n_fr))
    for k in range(n_fr):
        body, tail = frame_steps(pos[k], pos[k + 1])
        want += body
        nop_at += range(len(want) + PIXEL_BITS, len(want) + PIXEL_BITS + BYTE_BITS)
        want += tail
    nop_at = set(nop_at)
    bad = [i for i, (g, w) in enumerate(zip(steps, want))
           if not (g.lower() == "x" and rtl and i in nop_at) and g != f"{w:x}"]
    if len(steps) != len(want) or bad:
        fails.append(f"capture != model: {len(bad)} steps differ, first {bad[:4]}, length {len(steps)} / {len(want)}")
    xs = sum(1 for g in steps if g.lower() == "x")
    # his tb_st7735 expectations: init + RAMWR + 3 pixels as {dc, byte}
    exp = [int(v, 16) for v in re.findall(r"expected\[\d+\]\s*=\s*9'h([0-9A-Fa-f]+)", open(upstream_tb).read())]
    seq = init_steps() + [s for _ in range(3) for s in PIX_STEPS[BLUE]]
    mine = [((seq[i] >> 1) << BYTE_BITS) | int("".join(str(s & 1) for s in seq[i:i + BYTE_BITS]), 2)
            for i in range(0, len(seq), BYTE_BITS)]
    if not exp or mine[:len(exp)] != exp:
        fails.append(f"model != tb_st7735 expected bytes ({len(exp)} parsed)")
    want_ends = [SEG_INIT_CLKS]
    for k in range(n_fr):
        want_ends += [want_ends[-1] + BODY_CLKS, want_ends[-1] + FRAME_CLKS]
    if ends != want_ends:
        fails.append(f"segment ends at clk {ends} != model {want_ends}")
    fr = frames(n_fr)
    print(f"captured {len(steps)} steps = init + {n_fr} frames ({xs} X, NOP positions only: {rtl}); "
          f"his tb bytes {len(exp)}; segment ends {ends}")
    print(f"CRC init {crc32_mpeg2(words(init_steps())):08x}; body/tail " +
          " ".join(f"{crc32_mpeg2(b):08x}/{crc32_mpeg2(t):08x}" for b, t in fr))
    for f in fails:
        print("FAIL:", f)
    print("CHECK PASS" if not fails else "CHECK FAIL")
    return not fails


if __name__ == "__main__":
    if sys.argv[1:2] == ["crc-table"]:
        crc_table()
    elif sys.argv[1:2] == ["check"]:
        sys.exit(0 if check(sys.argv[2], sys.argv[3], "--rtl" in sys.argv[4:]) else 1)
    else:
        sys.exit(__doc__)
