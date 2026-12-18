# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# bounce (MicroPython on the board RP2040): load st7735_bounce (upstream design; SPI outputs on GP9..13), clock it from
# the PWM, release sw0 (GP8) and check its SPI stream without a display. A PIO reads {CS, SCK, D/C, MOSI} at every SCK
# fall with CS low (8 steps per word); DMA moves the words through the CRC sniffer and a DMA chain stores one CRC per
# segment, with no CPU in the loop and no gap: init (+ RAMWR of frame 0), then per frame a body (pixels 0..20478) and a
# tail (last pixel + the next RAMWR; the last pixel is the only one on the design's slowest path, text -> pixel_buffer).
# Expected CRCs: bounce_crc.py (sim/bounce_model.py).
#   import bounce; bounce.run()                   # 125 MHz / 25 = 5.0 MHz (the upstream clock), FRAMES frames
#   bounce.run(div=12, frames=16)                 # 125 MHz / div
#   bounce.sweep()                                # 125 MHz / 25 .. / 10, every div; one line each
#   bounce.fine((9.0, 9.2, 9.4))                  # MHz: Pico sys clock x / div (nearest reachable); back to 125 MHz
#   bounce.run(bitstream="bounce_loops.bit")      # A/B: same routing, unused-block loops NOT fixed
import time
import machine
import rp2
import uctypes
from machine import Pin, mem32
import gf180_board as board
import bounce_crc as tab

BITSTREAM = "bounce.bit"
PIN_SW0, PIN_MOSI, PIN_CS, PIN_TRST = 8, 9, 12, 13     # GP9..12 = MOSI, D/C, SCK, CS: one 'in pins, 4'
SYS_CLK = 125_000_000
DIV_UPSTREAM = 25                                      # 5.0 MHz: the clock the design was written for
SWEEP_DIVS = tuple(range(25, 9, -1))                   # 5.0 .. 12.5 MHz
FINE_DIVS = tuple(range(16, 9, -1))                    # Pico sys = f x div
SYS_MIN, SYS_MAX = 100_000_000, 150_000_000             # sys clocks tried for fine steps
XOSC, VCO_MIN, VCO_MAX = 12_000_000, 750_000_000, 1_600_000_000
FBDIV_MIN, FBDIV_MAX, PD_MAX = 16, 320, 7
KHZ = 1000
FRAMES = 8
SWEEP_FRAMES = 4
RST_MS = 10
TIMEOUT_MARGIN = 3
POLL_MS = 1
MS = 1000
MHZ = 1_000_000

# RP2040 registers
SM = 0
PIO0_BASE = 0x5020_0000
PIO_FDEBUG = PIO0_BASE + 0x008
PIO_FLEVEL = PIO0_BASE + 0x00C
PIO_RXF0 = PIO0_BASE + 0x020
PIO_SM0_ADDR = PIO0_BASE + 0x0D4             # SM0 program counter
FDEBUG_RXSTALL = 0                                     # bit SM: RX FIFO was full when the SM pushed (it stalled)
DREQ_PIO0_RX0 = 4
DMA_BASE = 0x5000_0000
CH_STRIDE = 0x40
READ_ADDR, WRITE_ADDR, TRANS_COUNT, CTRL_TRIG, AL1_CTRL = 0x00, 0x04, 0x08, 0x0C, 0x10
AL1_TRANS_COUNT_TRIG = 0x1C
SNIFF_CTRL, SNIFF_DATA = DMA_BASE + 0x434, DMA_BASE + 0x438
CHAN_ABORT = DMA_BASE + 0x444
CTRL_EN, CTRL_SIZE, CTRL_INCR_READ, CTRL_INCR_WRITE, CTRL_RING_SIZE, CTRL_RING_SEL = 0, 2, 4, 5, 6, 10
CTRL_CHAIN, CTRL_TREQ, CTRL_SNIFF, CTRL_BUSY = 11, 15, 23, 24
RING_READ, RING_WRITE = 0, 1
ABORT_POLLS = 10000
CTRL_ERR = 0x7 << 29
SIZE_WORD = 2
TREQ_FORCE = 0x3F
SNIFF_EN, SNIFF_DMACH, SNIFF_CALC, SNIFF_BSWAP, SNIFF_OUT_REV = 0, 1, 5, 9, 10
CALCS = (0x0, 0x1)                                     # CRC-32, CRC-32 on bit-reversed data
CRC_SEED = 0xFFFF_FFFF
CRC_POLY = 0x04C1_1DB7
BIT31 = 0x8000_0000
MASK32 = 0xFFFF_FFFF
BYTE_BITS = 8
WORD = 4
SEG_PER_FRAME = 2                 # body, tail
RESULT_RING_LOG2 = 10             # results: ring of 256 CRCs (128 frames); the poll loop reads them long before reuse
COUNT_RING_LOG2 = 3               # E reads the 2 counts (body, tail) round and round
CHAINTEST_LOG2 = 6                # chain self-test: A reads a 16-word ring in RAM
CHAINTEST_BODY, CHAINTEST_TAIL = 12, 4
CHAINTEST_MS = 2
TEST_SM = 1                       # paced chain test: this SM pushes all-ones words (PIO DREQ, as the capture)
TEST_SM_HZ = 50_000_000           # 1 word per 33 cycles = 0.66 us (12.5 MHz fabric: 1.28 us)
TEST_WORD = 0xFFFF_FFFF
SELFTEST_LEN = 64
SELFTEST = bytes((i * 37 + 11) & 0xFF for i in range(SELFTEST_LEN))


@rp2.asm_pio(in_shiftdir=rp2.PIO.SHIFT_LEFT, autopush=True, push_thresh=32, fifo_join=rp2.PIO.JOIN_RX)
def spi_cap():
    wrap_target()
    label("top")
    wait(1, pin, 2)               # SCK (in_base + 2) high
    wait(0, pin, 2)               # SCK fall: mid-step (the design changes MOSI, D/C and CS together with the SCK rise)
    jmp(pin, "top")               # CS high: no transfer step
    in_(pins, 4)                  # {CS, SCK, D/C, MOSI}
    wrap()


@rp2.asm_pio(fifo_join=rp2.PIO.JOIN_RX)
def ones():
    wrap_target()
    mov(isr, invert(null))
    push(block)                   [31]
    wrap()


def crc32_mpeg2(data, crc=CRC_SEED):
    """software CRC-32/MPEG-2 (sniffer self-test only)."""
    for b in data:
        crc ^= b << (32 - BYTE_BITS)
        for _ in range(BYTE_BITS):
            crc = ((crc << 1) ^ CRC_POLY) & MASK32 if crc & BIT31 else (crc << 1) & MASK32
    return crc


def _reg(ch, off):
    return DMA_BASE + ch * CH_STRIDE + off


def _ctrl(chain, treq, incr_read=0, incr_write=0, sniff=0, ring=0, ring_sel=RING_READ):
    return (1 << CTRL_EN | SIZE_WORD << CTRL_SIZE | incr_read << CTRL_INCR_READ | incr_write << CTRL_INCR_WRITE |
            ring << CTRL_RING_SIZE | ring_sel << CTRL_RING_SEL | chain << CTRL_CHAIN | treq << CTRL_TREQ |
            sniff << CTRL_SNIFF)


def _setup(ch, read, write, count, ctrl, start):
    mem32[_reg(ch, READ_ADDR)] = read
    mem32[_reg(ch, WRITE_ADDR)] = write
    mem32[_reg(ch, TRANS_COUNT)] = count
    mem32[_reg(ch, CTRL_TRIG if start else AL1_CTRL)] = ctrl


def _aligned(log2):
    """(buffer, offset): 2^log2 bytes at an address aligned to 2^log2 (DMA ring)"""
    size = 1 << log2
    buf = bytearray(2 * size)
    return buf, -uctypes.addressof(buf) % size


class Ring:
    def __init__(self, log2):
        self.buf, self.off = _aligned(log2)
        self.n = (1 << log2) // WORD
        self.addr = uctypes.addressof(self.buf) + self.off

    def __getitem__(self, k):
        i = self.off + (k % self.n) * WORD
        return int.from_bytes(self.buf[i:i + WORD], "little")

    def __setitem__(self, k, v):
        i = self.off + (k % self.n) * WORD
        self.buf[i:i + WORD] = v.to_bytes(WORD, "little")

    def clear(self):
        for k in range(self.n):
            self[k] = 0


class Capture:
    """PIO SM + DMA channels A (PIO -> sink, sniffed), C (CRC -> results ring), D (seed -> sniffer), E (next word count
    from a 2-entry ring -> A's AL1_TRANS_COUNT_TRIG = re-arms A: control-block pattern). Segment k = init, body 0,
    tail 0, body 1, ...; its CRC is results[k] (ring)."""

    def __init__(self, single=False):
        self.single = single              # one segment (init + all frames): A is never re-armed, C stores one CRC
        self.dma = [rp2.DMA() for _ in range(4)]
        self.a, self.c, self.d, self.e = (x.channel for x in self.dma)
        self.sink = bytearray(WORD)
        self.seed = bytearray(CRC_SEED.to_bytes(WORD, "little"))
        self.counts = Ring(COUNT_RING_LOG2)
        self.results = Ring(RESULT_RING_LOG2)
        self.sniff = None
        self.sm = None
        self.done = 0
        self.pos = 0

    def close(self):
        self.stop()
        for x in self.dma:
            x.close()

    def selftest(self):
        """sniffer setting that gives CRC-32/MPEG-2 over the words' bytes in memory order (the model's definition)."""
        want = crc32_mpeg2(SELFTEST)
        src = bytearray(SELFTEST)
        got = []
        for calc in CALCS:
            for bswap in (0, 1):
                for rev in (0, 1):
                    mem32[SNIFF_CTRL] = (1 << SNIFF_EN | self.a << SNIFF_DMACH | calc << SNIFF_CALC |
                                         bswap << SNIFF_BSWAP | rev << SNIFF_OUT_REV)
                    mem32[SNIFF_DATA] = CRC_SEED
                    _setup(self.a, uctypes.addressof(src), uctypes.addressof(self.sink), SELFTEST_LEN // WORD,
                           _ctrl(self.a, TREQ_FORCE, incr_read=1, sniff=1), True)
                    while mem32[_reg(self.a, CTRL_TRIG)] & (1 << CTRL_BUSY):
                        pass
                    v = mem32[SNIFF_DATA] & MASK32
                    got.append(v)
                    if v == want:
                        self.sniff = mem32[SNIFF_CTRL]
                        return True
        print("SNIFFER SELF-TEST FAIL: want %08x, got %s" % (want, " ".join("%08x" % v for v in got)))
        return False

    def _arm(self, read, ctrl_a, init_words, body, tail, rearm=True):
        """chain set up (all four stopped before), A started. rearm False: C stores the CRC and the chain ends."""
        self.counts[0], self.counts[1] = body, tail
        self.results.clear()
        self.done, self.pos = 0, 0
        mem32[SNIFF_CTRL] = self.sniff
        mem32[SNIFF_DATA] = CRC_SEED
        _setup(self.e, self.counts.addr, _reg(self.a, AL1_TRANS_COUNT_TRIG), 1,
               _ctrl(self.e, TREQ_FORCE, incr_read=1, ring=COUNT_RING_LOG2, ring_sel=RING_READ), False)
        _setup(self.d, uctypes.addressof(self.seed), SNIFF_DATA, 1, _ctrl(self.e, TREQ_FORCE), False)
        _setup(self.c, SNIFF_DATA, self.results.addr, 1, _ctrl(self.d if rearm else self.c, TREQ_FORCE, incr_write=1,
               ring=RESULT_RING_LOG2, ring_sel=RING_WRITE), False)
        _setup(self.a, read, uctypes.addressof(self.sink), init_words, ctrl_a, True)

    def chaintest(self, paced):
        """the capture chain on known data, no fabric: paced = A on the PIO DREQ of TEST_SM (all-ones words), else A
        reads a RAM ring unpaced. Init 16 words, then body 12 / tail 4 round and round: every stored CRC must be right."""
        src = Ring(CHAINTEST_LOG2)
        for k in range(src.n):
            src[k] = TEST_WORD if paced else (k * 0x9E37_79B9 + 0x7F4A_7C15) & MASK32
        raw = bytes(src.buf[src.off:src.off + src.n * WORD])
        want = (crc32_mpeg2(raw), crc32_mpeg2(raw[:CHAINTEST_BODY * WORD]), crc32_mpeg2(raw[CHAINTEST_BODY * WORD:]))
        self.stop()
        if paced:
            self.sm = rp2.StateMachine(TEST_SM, ones, freq=TEST_SM_HZ)
            mem32[PIO_FDEBUG] = 1 << (FDEBUG_RXSTALL + TEST_SM)
            self._arm(PIO_RXF0 + TEST_SM * WORD, _ctrl(self.c, DREQ_PIO0_RX0 + TEST_SM, sniff=1), src.n,
                      CHAINTEST_BODY, CHAINTEST_TAIL)
            self.sm.active(1)
        else:
            self._arm(src.addr, _ctrl(self.c, TREQ_FORCE, incr_read=1, sniff=1, ring=CHAINTEST_LOG2,
                                      ring_sel=RING_READ), src.n, CHAINTEST_BODY, CHAINTEST_TAIL)
        time.sleep_ms(CHAINTEST_MS)
        dump = self.dump()
        self.stop()
        r = self.results
        wrapped = r[r.n - 1] != 0
        bad = []
        for k in range(r.n):
            w = want[0] if k == 0 and not wrapped else want[1] if k % 2 else want[2]
            if r[k] != w and (wrapped or r[k] != 0):
                bad.append(k)
        if r[1] == 0 or bad:
            print("DMA CHAIN SELF-TEST FAIL (%s): %s, %d wrong of %d (want init %08x body %08x tail %08x; got %s)" % (
                "PIO paced" if paced else "RAM", "ring wrapped" if wrapped else "no wrap", len(bad), r.n, want[0],
                want[1], want[2], " ".join("%08x" % r[k] for k in range(4))))
            print("  " + dump)
            return False
        return True

    def start(self, frames):
        """PIO SM set up first (clears its FIFOs: no stale words), then the chain, then the SM runs (sw0 still low)."""
        self.stop()
        self.sm = rp2.StateMachine(SM, spi_cap, freq=machine.freq(), in_base=Pin(PIN_MOSI), jmp_pin=Pin(PIN_CS))
        while self.sm.rx_fifo():
            self.sm.get()
        mem32[PIO_FDEBUG] = 1 << (FDEBUG_RXSTALL + SM)
        n = tab.SEG_INIT_WORDS + (frames * (tab.BODY_WORDS + tab.TAIL_WORDS) if self.single else 0)
        self._arm(PIO_RXF0 + SM * WORD, _ctrl(self.c, DREQ_PIO0_RX0 + SM, sniff=1), n, tab.BODY_WORDS,
                  tab.TAIL_WORDS, not self.single)
        self.sm.active(1)

    def stop(self):
        """SM off; EN cleared on all four before the abort (a chained channel must not start), abort polled."""
        if self.sm:
            self.sm.active(0)
            self.sm = None
        chans = (self.a, self.c, self.d, self.e)
        for ch in chans:
            mem32[_reg(ch, AL1_CTRL)] = ch << CTRL_CHAIN          # EN 0, no chain
        mask = sum(1 << ch for ch in chans)
        mem32[CHAN_ABORT] = mask
        for _ in range(ABORT_POLLS):
            if not (mem32[CHAN_ABORT] & mask or any(mem32[_reg(ch, CTRL_TRIG)] & (1 << CTRL_BUSY) for ch in chans)):
                break

    def n(self):
        """segments done (CRCs stored); call at least once per ring length of segments."""
        pos = (mem32[_reg(self.c, WRITE_ADDR)] - self.results.addr) // WORD
        self.done += (pos - self.pos) % self.results.n
        self.pos = pos
        return self.done

    def crc(self, k):
        return self.results[k]

    def overrun(self):
        return bool(mem32[PIO_FDEBUG] & (1 << (FDEBUG_RXSTALL + SM)))

    def dma_error(self):
        return any(mem32[_reg(ch, CTRL_TRIG)] & CTRL_ERR for ch in (self.a, self.c, self.d, self.e))

    def dump(self):
        """registers for a failure report (call before stop)."""
        h = lambda v: "%08x" % (v & MASK32)
        out = []
        for name, ch in (("A", self.a), ("C", self.c), ("D", self.d), ("E", self.e)):
            out.append("%s%d r %s w %s n %d ctrl %s" % (name, ch, h(mem32[_reg(ch, READ_ADDR)]),
                       h(mem32[_reg(ch, WRITE_ADDR)]), mem32[_reg(ch, TRANS_COUNT)] & MASK32,
                       h(mem32[_reg(ch, CTRL_TRIG)])))
        out.append("sniff %s/%s flevel %s fdebug %s pc %d results@%s counts@%s" % (
            h(mem32[SNIFF_CTRL]), h(mem32[SNIFF_DATA]), h(mem32[PIO_FLEVEL]), h(mem32[PIO_FDEBUG]),
            mem32[PIO_SM0_ADDR] & MASK32, h(self.results.addr), h(self.counts.addr)))
        return "DMA: " + "; ".join(out)


def _want(k, frames, single):
    """segment k -> (name, expected CRC)"""
    if single:
        return "init + %d frames as one run" % frames, tab.CRC_RUN[frames - 1]
    if k == 0:
        return "init", tab.CRC_INIT
    fr, tail = divmod(k - 1, SEG_PER_FRAME)
    return ("frame %d %s" % (fr, "tail" if tail else "body"), tab.CRC_TAIL[fr] if tail else tab.CRC_BODY[fr])


def measure(cap, f, frames=FRAMES, verbose=True):
    """fabric at clock f (set): sw0 low, arm, release, collect init + `frames` frames (body + tail CRC each).
    Returns (ok, ms per frame or None, lines)."""
    if frames > len(tab.CRC_BODY):
        raise ValueError("bounce_crc.py holds %d frames" % len(tab.CRC_BODY))
    sw0 = Pin(PIN_SW0, Pin.OUT, value=0)
    time.sleep_ms(RST_MS)
    trst = Pin(PIN_TRST, Pin.IN)
    lines = []
    ok = True
    if trst.value():
        lines.append("tft_rst high during reset (want low)")
        ok = False
    cap.start(frames)
    sw0.value(1)
    t0 = time.ticks_ms()
    deadline = TIMEOUT_MARGIN * (tab.SEG_INIT_CLKS + (frames * tab.FRAME_CLKS if cap.single else 0)) * MS // f
    total = 1 if cap.single else 1 + SEG_PER_FRAME * frames
    seen, t_tail, wrong = 0, [], {}
    while seen < total:
        n = cap.n()
        t = time.ticks_diff(time.ticks_ms(), t0)
        while seen < n and seen < total:
            what, want = _want(seen, frames, cap.single)
            got = cap.crc(seen)
            if got != want:
                ok = False
                kind = what.split()[-1]
                wrong[kind] = wrong.get(kind, 0) + 1
            if verbose or got != want:
                lines.append("%s: CRC %08x %s, %d ms" % (what, got, "OK" if got == want else "WRONG (want %08x)" % want,
                                                       t))
                if verbose:
                    print("  " + lines[-1])
            if what.endswith("tail") or seen == 0:
                t_tail.append(t)
            seen += 1
            deadline = t + TIMEOUT_MARGIN * tab.FRAME_CLKS * MS // f
        if seen >= total:
            break
        if t > deadline:
            lines.append("NO FRAMES: %s after %d ms (%d of %d segments)" % (
                "no init" if seen == 0 else "stopped", t, seen, total))
            ok = False
            break
        time.sleep_ms(POLL_MS)
    overrun = cap.overrun() and not cap.single    # single: the FIFO fills after the run; lost steps = wrong CRC
    if seen < total or overrun:
        lines.append(cap.dump())
    cap.stop()
    if wrong:
        lines.append("WRONG CRC: " + ", ".join("%d %s" % (v, k) for k, v in sorted(wrong.items())))
    if overrun:
        lines.append("CAPTURE OVERRUN: PIO RX FIFO was full (steps lost, CRCs not valid)")
        ok = False
    if cap.dma_error():
        lines.append("DMA bus error")
        ok = False
    if seen and not trst.value():
        lines.append("tft_rst low after start (want high)")
        ok = False
    ms = (t_tail[-1] - t_tail[0]) / (len(t_tail) - 1) if len(t_tail) > 1 else None
    return ok, ms, lines


def _summary(f, ok, ms):
    model = tab.FRAME_CLKS * MS / f        # ms/frame from the clk count
    s = "%s %.3f MHz (SPI %.3f MHz)" % ("PASS" if ok else "FAIL", f / MHZ, f / 2 / MHZ)
    if ms:
        s += ": %.1f ms/frame = %.2f fps (clk count: %.1f ms)" % (ms, MS / ms, model)
    return s


def _report(f, ok, ms, lines, verbose, max_lines=8):
    """verbose: segment lines are printed already; else only the wrong ones (first max_lines) and the rest."""
    shown = 0
    for line in lines:
        if verbose and ": CRC" in line:
            continue
        if ": CRC" in line:
            shown += 1
            if shown > max_lines:
                continue
        print("  " + line)
    print(_summary(f, ok, ms))


def _session(fn, bitstream, f0, single):
    cap = Capture(single)
    try:
        if not (cap.selftest() and (single or cap.chaintest(False) and cap.chaintest(True))):
            return None
        f = board.load(bitstream, {PIN_SW0: 0}, f0)
        print("config done: %s" % bitstream)
        return fn(cap, f)
    finally:
        cap.close()


def run(div=DIV_UPSTREAM, frames=FRAMES, bitstream=BITSTREAM, single=False):
    """load, start at 125 MHz / div, check init + `frames` frames; the design keeps running. single: one CRC over
    init + all frames (no DMA re-arm, no per-frame time): fallback if the DMA chain self-test fails."""
    def go(cap, f):
        print("fabric clock %.3f MHz" % (f / MHZ))
        ok, ms, lines = measure(cap, f, frames)
        _report(f, ok, ms, lines, True)
        return ok
    return _session(go, bitstream, SYS_CLK // div, single)


def sweep(divs=SWEEP_DIVS, frames=SWEEP_FRAMES, bitstream=BITSTREAM, single=False):
    """load once; per div: reset, check; one line per clock. Ends at the upstream 5.0 MHz."""
    def go(cap, f):
        res = []
        for div in divs:
            f = board.set_clock(SYS_CLK // div)
            ok, ms, lines = measure(cap, f, frames, verbose=False)
            _report(f, ok, ms, lines, False)
            res.append((f, ok))
        board.set_clock(SYS_CLK // DIV_UPSTREAM)
        return res
    return _session(go, bitstream, SYS_CLK // divs[0], single)


def sys_clocks():
    """sys clocks the PLL makes exactly (12 MHz x FBDIV / (PD1 x PD2), whole kHz) inside SYS_MIN..SYS_MAX."""
    out = set()
    for fb in range(FBDIV_MIN, FBDIV_MAX + 1):
        vco = XOSC * fb
        if VCO_MIN <= vco <= VCO_MAX:
            for p1 in range(1, PD_MAX + 1):
                for p2 in range(1, p1 + 1):
                    if vco % (p1 * p2 * KHZ) == 0 and SYS_MIN <= vco // (p1 * p2) <= SYS_MAX:
                        out.add(vco // (p1 * p2))
    return sorted(out)


def pick(f, clocks):
    """(sys, div) whose sys / div is closest to f; ties: the larger div."""
    return min(((s, d) for s in clocks for d in FINE_DIVS), key=lambda c: (abs(c[0] / c[1] - f), -c[1]))


def fine(mhz, frames=SWEEP_FRAMES, bitstream=BITSTREAM, single=False):
    """clocks between the 125 MHz / N steps: Pico sys clock = f x div (PWM, PIO follow it). Restores 125 MHz."""
    def go(cap, f):
        res = []
        try:
            clocks = sys_clocks()
            for m in mhz:
                sys_hz, div = pick(m * MHZ, clocks)
                machine.freq(sys_hz)
                f = board.set_clock(sys_hz // div)
                print("  sys %.3f MHz / %d" % (machine.freq() / MHZ, div))
                ok, ms, lines = measure(cap, f, frames, verbose=False)
                _report(f, ok, ms, lines, False)
                res.append((f, ok))
        finally:
            machine.freq(SYS_CLK)
            board.set_clock(SYS_CLK // DIV_UPSTREAM)
            print("back at sys %d MHz, fabric %.3f MHz" % (machine.freq() // MHZ, SYS_CLK / DIV_UPSTREAM / MHZ))
        return res
    return _session(go, bitstream, SYS_CLK // DIV_UPSTREAM, single)
