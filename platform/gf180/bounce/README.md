# gf180 st7735_bounce rerun (SPI checked by the Pico, no display)

Upstream design `user_designs/designs/st7735_bounce` of
[mole99/wsrun1-fpga-bringup](https://github.com/mole99/wsrun1-fpga-bringup) at `e50c42c` (design added in `114165d`,
2026-09-17, Jonas K.; Apache-2.0 as stated for that repository, the checkout carries no licence file). `rtl/` holds
`st7735_bounce.v`, `st7735_controller.v` and `video_generator_bounce.v`, `sim/upstream/` his `tb_st7735.v` and
`tb_bounce.v`, all **unchanged** (logic, `FREQ_*` constants, divider). Its README: "5 MHz is the fastest the design
can run on this chip, everything faster broke". That run predates two fixes: the bring-up loader toggled CS per word (the
config flash corrupts words) and unused RegFile / MULADD blocks oscillate and flip used flops. This package builds the
same RTL with our flow and lets the RP2040 check every bit the design sends, at 5.0 MHz and above.
**Board result (chip 1, 2026-12-07): PASS to 7.20 MHz, FAIL from 7.25 MHz (9.76 fps at 7.20).** The
upstream "5 MHz fastest" does not hold for this design once it is loaded correctly with the loop fix; see Board results.

## Board results (chip 1, 2026-12-07; `bounce.bit`)
| fabric clock | result | ms / frame (fps) |
|---|---|---|
| 5.000 (125 / 25), 8 frames | PASS: init + all bodies + tails | 147.5 (6.78) |
| 5.208 .. 6.944 (125 / 24 .. 18) | PASS | 141.3 .. 106.3 (7.08 .. 9.41) |
| 7.000, 7.050, 7.100, 7.143, 7.200 (fine) | PASS | 105.5 .. 102.5 (9.48 .. 9.76) |
| 7.250, 7.300 (fine), 7.353, 7.813 | FAIL: init OK, every body `3754ef4b`, every tail `af657255` | (stream continues) |
| 8.333, 8.929, 9.615 | FAIL: no init (capture DMA got 1 word = SWRESET, then nothing) | - |
| 10.417 .. 12.500 | FAIL: init wrong, constant wrong bodies / tails | - |
| `bounce_loops.bit` (no loop fix) 5.000 | FAIL: frames 0-1 OK, then bodies wrong (different per frame), tails `af657255` | 147.6 |
| `bounce_loops.bit` 6.944 | PASS (one run; the loop fault is intermittent) | 106.1 (9.42) |

Edge 7.20-7.25 MHz = 138.9-137.9 ns. Reading:
- `3754ef4b` = CRC of 20479 blue pixels (`bounce_model`), `af657255` = CRC of two blue pixels: no RAMWR ever comes again,
  the design sends blue pixels for ever. The row counter `pixel_y` never reaches 127 (no frame end, no `frame_done`, so
  the text stays at (10, 20) and the rows the counter still visits hold no text). Its enable is the design's worst
  one-clock path: `spi_clk` / `spi_clk_prev` -> `pixel_y[2,3,5].EN` (all in X5Y9).
- That path is 119.1 / 119.6 ns with an ideal clock (tt3v30, the 8.36 MHz "body" prediction above: 16 % optimistic).
  The fabric clock ripples from Y12 up to Y1 (per-tile clock map `../skew_test/tools/clk_tt3v30.json`, `k = 1`):
  `spi_clk` sits in X1Y1 (clock 25.0 ns), `spi_clk_prev` in X1Y2 (23.0 ns), the `pixel_y` flops in X5Y9 (9.5 ns),
  so the path loses 15.5 ns: **134.6 ns = 7.43 MHz**, 2.5-3 % above the silicon edge (lcd_rtl: tt3v30 1-2.5 %
  optimistic, no ripple on its path).
- Next paths with the ripple: `spi_clk -> counter_send_interval.EN` 124.7 ns (8.02 MHz): the start-up wait counter; at
  8.33-9.62 MHz the design sends SWRESET and never leaves the wait (capture: 1 word, `n 17`), matching. Then
  `pixel_x.EN` 121.8 ns (8.21), `pixel_request -> text_y` 110.7 ns (9.03), `pixel_buffer` 108.4 ns (9.23); above
  ~10 MHz several fail together (not decoded).
- The tail path `text -> pixel_buffer` (5.01 MHz predicted) was not seen failing: the last pixel stays blue in all
  frames run, so that endpoint never changes value. It is untested, not disproven.
- nextpnr (all paths one clock) printed 4.99 MHz: met on silicon. The bring-up model (body 4.02 / 4.45 MHz) is ~1.7x
  pessimistic here.
- Without the loop fix the same routing breaks at 5 MHz after two frames (the row counter again: tails = blue + blue).

## Build: what differs from upstream
- Top = `st7735_bounce` itself, as in his Makefile (`TOP = st7735_bounce`). His `user_designs/top_wrapper.v` is the
  generic wrapper for designs written as `top(clk, io_in, io_out, io_oeb)` and is not used by this design: like it,
  `st7735_bounce` instantiates `Global_Clock` itself; its reset is `WARMBOOT.RESET` (power-on) OR `sw0` low (2-flop
  synchroniser). We add no wrapper and no logic: only the pins differ (`syn/gen_pcf.py`).
- Our flow (`bitstreams/gf180/build.sh bounce-56c528fd`): yosys `synth_fabulous` with the bring-up techmaps (as his
  Makefile), nextpnr with our tt3v30 timing model and `--placer-heap-cell-placement-timeout 0`, unused pads high-Z
  (36 of 48), outputs of the unused RegFiles / multipliers registered (loop fix, 30 bits).
  446 / 480 LC. Seed 10 of 12 (see Timing). `bounce_loops.bit` = the same routing without the loop fix (A/B).

| signal | fabric pad | where |
|---|---|---|
| `sw0` (in, low = reset) | fpga[47] | RP2040 GP8 |
| `tft2_mosi` | fpga[46] | RP2040 GP9 |
| `tft2_dc` | fpga[45] | RP2040 GP10 |
| `tft2_sclk` | fpga[44] | RP2040 GP11 |
| `tft2_cs` | fpga[43] | RP2040 GP12 |
| `tft2_rst` | fpga[42] | RP2040 GP13 |
| `rgb0_*`, `rgb1_*` | fpga[14..19] | board RGB LEDs, upstream pins: RGB0 steady blue, RGB1 blinks yellow every 8 frames |

Clock: RP2040 PWM on GP0. Upstream clock 5 MHz = 125 MHz / 25; SPI SCK = clk / 2.

## What the design sends (model `sim/bounce_model.py`, checked against the RTL and the gate-level netlist)
Init (SWRESET, SLPOUT, MADCTL 0x68, COLMOD 0x05, CASET 0..159, RASET 0..127, DISPON, with waits), then forever RAMWR +
160 x 128 RGB565 pixels ("FABulous" in yellow on blue, moving 2 px per frame). 737312 clk per frame
(147.5 ms = 6.78 fps at 5.0 MHz; 59.0 ms = 16.95 fps at 12.5 MHz). Three things in the upstream RTL (unchanged here):
- `HALF_SPI_PERIOD = 1`: MOSI, D/C and CS change on the same clk edge as the SCK **rise**, where a panel samples them
  (race decided by pad skew; here MOSI reaches its pad ~10 ns after SCK). The Pico therefore reads at the SCK **fall**
  (mid-step): exactly the RTL's register values, which is also what his `tb_st7735.v` decodes.
- From frame 1 on RAMWR is entered with `current_byte_pos = 15`: 16 command bits, `CMD_RAMWR[15:8]` is out of range
  (X in RTL simulation). Synthesis made it 0 (gate-level simulation): a NOP byte, then 0x2C. Harmless on a panel.
- The last pixel of a frame is latched one clk after `frame_done` moved the text, so it uses the next frame's position.
  That one-cycle path (`text_x/y -> pixel_buffer`) is the slowest path of the design and reaches only this pixel.

## Pico capture
PIO (sys clock): at every SCK fall with CS low, `in pins, 4` = {CS, SCK, D/C, MOSI}, 8 steps per word. DMA moves the
words through the RP2040's CRC sniffer (CRC-32/MPEG-2) into a sink; a DMA chain (no CPU, no gap) stores one CRC per
segment and re-arms: **init** (start-up + RAMWR of frame 0), then per frame **body** (pixels 0..20478) and **tail**
(last pixel + NOP + next RAMWR). A body error = the design's normal logic failed; a tail-only error = the one-cycle text
path. `pico/bounce_crc.py` = expected CRCs (64 frames), `sim/bounce_model.py crc-table`.
Chain: A (PIO RX -> sink, sniffed) -> C (CRC -> results ring) -> D (seed -> sniffer) -> E (next count from a 2-entry
ring -> A's `AL1_TRANS_COUNT_TRIG`: re-arms A). The PIO SM is set up (FIFO cleared) before A is armed. Before the fabric
is touched, three self-tests run: the sniffer mode (CRC-32/MPEG-2), the chain on a RAM ring (unpaced) and the chain on
a second PIO SM pushing all-ones words every 0.66 us (DREQ-paced, as the capture). Every stop or overrun prints the DMA /
PIO registers (`DMA: A.. r w n ctrl; C..; D..; E..; sniff flevel fdebug`).
**Board run 1 (old chain):** init CRC right, then the capture stopped (FIFO overrun), i.e. A never moved PIO
data again after its first sequence; a second run also got a wrong init CRC from 8 stale FIFO words of the first run
(the old start armed A before the SM init cleared the FIFO; fixed). The board-like mock reproduces both outputs with the
old code. `single` mode = fallback without any re-arm: one CRC over init + all frames (pass / fail per clock, no
per-frame time and no body / tail split).
Valid capture: data is read ~16-32 ns after the SCK fall; pads (tt3v30, from the clock edge): SCK 14.5, CS 14.1,
D/C 20.5, MOSI 24.8 ns -> valid up to ~30 MHz fabric clock; the PIO loop (4 instructions per SCK period) keeps up far
beyond 12.5 MHz. A full PIO FIFO (steps lost) is reported as CAPTURE OVERRUN.

## Timing (routing that is tested: seed 10; ns from a re-timing of the routed design, + multicycle classes)
The FSM steps once per SCK period (every 2nd clk), so most paths have 2 clk (pixel x/y -> pixel data: 4 clk); nextpnr
times everything as 1 clk. Real single-cycle paths: the step enable fan-out (`spi_clk`, `spi_clk_prev` -> enables of the
FSM registers) for the whole frame, and `text -> pixel_buffer` for the last pixel only.

| model | nextpnr-style (all 1 clk) | tail: text -> last pixel (1 clk) | body: worst real path |
|---|---|---|---|
| ours tt3v30 (nextpnr prints) | 4.99 MHz | 5.01 | 8.36 (`spi_clk_prev -> pixel_y` EN, 119.6 ns) |
| ours tt3v30, physical LUT pin | 5.13 | 5.13 | 8.12 |
| worst-pin tt3v30wp | 4.81 | 4.81 | 8.12 |
| bring-up model (Jonas K.), true float | 2.36 | 2.36 | 4.02 |
| bring-up model, pips truncated as his nextpnr prints | 2.53 | 2.53 | 4.45 |

Body, other classes (tt3v30): 2 clk 157.2 ns (12.7 MHz), 4 clk 196.9 ns (20.3 MHz). Seeds 1..12: nextpnr 4.65..5.08 MHz,
body 6.80..8.75 MHz; seed 10 = best body among the seeds whose tail still meets 5.0 MHz (seed 1 has the best nextpnr
number but body 6.89 MHz). On lcd_rtl our tt3v30 was within 1-2.5 % of silicon, the bring-up model 2.2x pessimistic.
Expectation (before the board; see Board results for what happened and the clock-ripple correction): bodies PASS to
7.81 MHz (125 / 16), FAIL from 8.93 (125 / 14), 8.33 on the edge; tails may go wrong from
~5 MHz on (only when a glitch on that path changes the latched colour). Bodies passing well above 5 MHz = the
"5 MHz" limit was not this design's timing.

## Run
    platform/gf180/bounce/run.sh              # 125 MHz / 25 = 5.0 MHz, 8 frames
    platform/gf180/bounce/run.sh 12 16        # 125 MHz / 12 = 10.4 MHz, 16 frames
    platform/gf180/bounce/run.sh sweep        # 125 MHz / 25 .. 10, every div, 4 frames each
    platform/gf180/bounce/run.sh fine 8.0 8.1 8.2 8.3   # Pico sys clock / div, nearest reachable; back to 125 MHz
    platform/gf180/bounce/run.sh loops 16     # A/B: bounce_loops.bit (no loop fix), 7.81 MHz
    platform/gf180/bounce/run.sh single [any of the above]   # fallback: one CRC per clock, no DMA chain
`MPREMOTE="mpremote connect PORT resume"` if needed. Files are streamed over USB (`mpremote mount`); from the REPL with
`../pico/gf180_board.py`, `pico/bounce.py`, `pico/bounce_crc.py` and the bitstreams on the Pico: `import bounce;
bounce.run()` / `bounce.sweep()` / `bounce.fine((8.0, 8.1))`. `sw0` is held low while loading; every step resets the
design via `sw0`. The design keeps running after a run. No display is needed (J13 can stay empty).

Expected output (`run.sh` with 3 frames; times from the `sw0` release):

    config done: bounce.bit
    fabric clock 5.000 MHz
      init: CRC f15a3d31 OK, 751 ms
      frame 0 body: CRC 79f61e58 OK, 898 ms
      frame 0 tail: CRC 2cd1c2f6 OK, 898 ms
      frame 1 body: CRC 9a0820e8 OK, 1045 ms
      ...
    PASS 5.000 MHz (SPI 2.500 MHz): 147.3 ms/frame = 6.79 fps (clk count: 147.5 ms)

Sweep: one `PASS|FAIL <clock> ...` line per clock (+ the wrong segments, at most 8, and the reason). Failures:

| output | meaning |
|---|---|
| `WRONG CRC: n body` | pixels 0..20478 (or their order) wrong: the design's logic failed at this clock |
| `WRONG CRC: n tail` only | last pixel / NOP / RAMWR wrong: the one-cycle `text -> pixel_buffer` path |
| `init: ... WRONG` | start-up command bytes wrong |
| `NO FRAMES: no init` / `stopped` | no CS-low steps / the stream stopped (counts by segment) |
| `CAPTURE OVERRUN` | Pico lost steps: CRCs not valid (not expected below ~30 MHz) |
| `SNIFFER SELF-TEST FAIL` | the RP2040 sniffer did not give CRC-32/MPEG-2 in any setting: nothing measured |
| `DMA CHAIN SELF-TEST FAIL (RAM)` | the chain does not re-arm A on this chip: nothing measured, use `single` |
| `DMA CHAIN SELF-TEST FAIL (PIO paced)` only | re-arm works unpaced but not on a PIO DREQ: use `single` |
| `init + N frames as one run: ... WRONG` (single) | some step of init or the N frames wrong (or lost) at this clock |
| `tft_rst ...` | panel reset not low in reset / not high after start |

## Tests (desk)
`sim/run_tests.sh OUT [build/bounce-56c528fd/design.json]` (~20 s; +3 min with the netlist): his two testbenches as
shipped (PASS), `sim/tb_bounce_top.sv` = the packaged top with the real constants through init + 2 frames against the
model (and his tb's 24 expected bytes), CRC table current, `sim/pico_mock.py` = `pico/bounce.py` against a board-like
RP2040 model (DMA aliases, chaining, rings, abort polling, bus errors, sniffer; PIO RX FIFO of 8 words fed word by word
at the design's timing, kept between runs, cleared only by the SM init; MicroPython mem32 signed reads) with the
model's stream: good, stale FIFO, wrong body / tail, no init, stop, starved DMA (overrun), sweep, fine, single mode
(also under the board run 1 fault), sniffer / RAM chain / paced chain self-tests caught by injected faults; with the post-synthesis netlist the gate-level run must equal the model bit for bit.
