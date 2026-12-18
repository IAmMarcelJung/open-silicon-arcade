# skew_test: gf180 fabric clock arrival per row

This bitstream measures when the fabric clock reaches each row. In the gf180 FABulous fabric, the user clock is
not a tree. Each tile buffers `UserCLK` into `UserCLKo` for the tile above it, starting from the bottom terminal row.
OpenSTA per tile netlist (tt3v30, SPEF) gives about 2.04 ns per LUT4AB tile, so Y1 gets the clock about 22 ns after
Y12 (`tools/clk_tt3v30.json`, the map behind this test's predictions). With the wire between tiles stitched in, it is
~2.9 ns per tile and ~32 ns (`bitstreams/gf180/fabric/timing/clk_stitch_tt3v30.json`, used by the Doom placer).
nextpnr's tt3v30 model assumes an ideal clock.

On chip 1, this full ripple (k = 1) fits `lcd_rtl` and the `rf_a1b1` port A failures. It does not fit `rf_a0b0` or
the `rf_a1b1` UART path, which need k ≤ 0.2-0.45. This test measures the ripple directly, so the timing model can be
fixed. The model must stay pessimistic: a design must run at the Fmax nextpnr gives.

**Status:** chip 1, 2026-12-07: one clean sweep (495 clocks, no lost frames). See "Chip 1 result" below.

## Bitstream

| package | file | sha256 | md5 | LC | probe paths (model, tt3v30) | other paths |
|---|---|---|---|---|---|---|
| `bitstreams/gf180/skew-db883bf7` | `skew.bit` | `db883bf7` | `e8a8dfc8` | 381 / 480 | 77.9 .. 317.2 ns = 12.84 .. 3.15 MHz | ≤ 66.3 ns single-clk at k = 1 (15.1 MHz); hold ≥ 11.3 ns |

The package also has `predict.txt` and `predict.json`: the model's fail clock for every tap. Each tap is predicted
for an ideal clock, for k = 0.3 and for the full ripple. `skew_read.py` reads the JSON.

## Pins

| signal | pad | RP2040 |
|---|---|---|
| `rst_n` (in, low = reset) | fpga[45] X0Y1/C | GP10 |
| `uart_tx` (out, 8N1, baud = fabric clk / 16) | fpga[46] X0Y1/B | GP9 = UART1 RX |
| all 46 others | explicit IO cells with T = 1 (high-Z) | GP8, GP11-13 not driven |

The clock is GP0 (PWM) on the clock pad.

## Design

There are three probe columns: X1, X3 and X7. X1 sits on the WARMBOOT terminal. X3 and X7 sit on `S_term_single`.
Every probe tile is a LUT4AB with 8 LCs. `syn/gen_probe.py` pins all of them with `BEL` attributes, so placement is
fully fixed. Its output is `rtl/skew_probe.sv`.

| LC | cell | what |
|---|---|---|
| A | `tog` | Toggle flop; every toggle starts in the same clock after reset. It launches its row's chain and is the reference for its row's taps. |
| B | `up` | Up-chain node (LUT buffer). The chain is launched in Y12 and runs north to Y1. In Y12 this LC is the pad-length mux. |
| C | `dn` | Down-chain node. The chain is launched in Y1 and runs south to Y12. In Y1 this LC is the pad-length mux. |
| D, E | `eu`, `ed` | Tap capture flops: `(node ^ tog) & acc`. A 1 means this clock's chain value was wrong. |
| F, G | `su`, `sd` | Sticky error flops. They also form the readout shift chain: `shift ? prev : sticky \| err`. |
| H | pad / copies | Y1-4 and Y12-9: pad buffers. Y5/Y8: toggle-reset copies (one per half column). Y6/Y7: shift flops (one per half column). |

How it works:
- **Taps.** The tap in row y captures its chain's node in that row. The path runs from the launch toggle through
  the pad (3 or 4 LUTs) and the chain to that row. The path into the tap in row y is checked every clock. Its fail
  period is `T = D - (clk[y] - clk[launch])`, where D is the path delay with an ideal clock.
  - An up tap captures later than its launch, so the ripple helps it.
  - A down tap captures earlier than its launch, so the ripple hurts it.
- **Per-row step.** Take the step between rows y-1 and y in both chains. The path delays cancel, apart from the
  route difference between up and down that the model gives. What is left is twice that row's clock step. This
  needs no absolute path delay.
- **Pad length.** `psel` alternates per window: 0 selects 3 pad LUTs, 1 selects 4. Every tap is therefore measured
  at two path lengths, about 22 ns apart, which checks linearity.
- **Toggle pattern.** A tap that is late by a whole clock sees the inverted value, so it counts every clock.
  - Above the onset clock a tap can look clean again (wave pipelining).
  - So only the onset counts: the first failing clock, sweeping upward from a clock where all taps pass.
- **Control (`rtl/skew_ctrl.sv`).** Only these change every clock: the reset synchroniser, the baud counter,
  `tick_pre`, `tick`, the registered enables `en_*`, and the copies in the probe columns. Everything else changes
  only in the tick clock (flop enable), so it has 16 clocks for its paths. `tools/skew_model.py` times both classes, and adds the clock
  ripple for k = 0 and k = 1.
- **Window.** A window is 2^11 ticks (32768 clk). The taps count from the second tick on. Then the frame shifts the
  72 sticky bits out, which also clears the chain, and `psel` toggles.

Why this layout, compared with the suggested FF pairs:
- One chain per direction per column covers all 12 rows. It uses 8 LCs per tile, plus the H-slot extras.
  - Separate pairs would need a pad per pair: about 6 LUTs each at about 16 ns per LUT hop. That does not fit.
- The fail clocks span 3.2-12.8 MHz instead of 6-12 MHz. A row hop costs about 15-17 ns in this fabric, even inside
  one tile.
  - The Pico makes the whole range in fine steps: 495 clocks, mean step 0.3 %, at most 1 %.
  - The fit uses every tap, so the wider range costs little precision.
- No ring oscillators. Up and down chains run through the same tiles, so local LUT and route speed cancels in the
  per-row step. Ring oscillators would also add loops that the loop gate would have to allow.

Gates (build):
- **High-Z:** `hiz_check` OK, all 48 pads.
- **Loop fix:** `loop_fasm.py` registers 30 outputs of the 18 free RegFiles / multipliers; `loop_check` OK.
- **Remaining loops:** `loop_check` counts 7 combinational loops in the design itself. Each one is a wire-only
  N2/S2 turnaround at the bottom terminal (16 wires through default muxes, no LUT, no inversion). Such a loop holds
  a level and cannot oscillate. `lcd_rtl-37ccec6e` has 3 loops of the same kind.

## Model prediction (column X3, psel 0; X1 / X7 within a few ns, all taps in `predict.txt`)

D is the path delay at an ideal clock, in ns. f is the fail clock for k = 0 / 0.3 / 1 (MHz).

| row | up D | up f | down D | down f |
|---|---|---|---|---|
| Y1 | 246.9 | 4.05 / 4.16 / 4.46 | 85.1 | 11.76 / 11.76 / 11.76 |
| Y2 | 234.7 | 4.26 / 4.38 / 4.67 | 101.1 | 9.89 / 9.83 / 9.70 |
| Y3 | 219.1 | 4.56 / 4.68 / 4.98 | 117.1 | 8.54 / 8.45 / 8.25 |
| Y4 | 203.6 | 4.91 / 5.03 / 5.34 | 136.1 | 7.35 / 7.25 / 7.03 |
| Y5 | 188.0 | 5.32 / 5.44 / 5.76 | 153.7 | 6.50 / 6.40 / 6.18 |
| Y6 | 172.5 | 5.80 / 5.92 / 6.24 | 167.0 | 5.99 / 5.88 / 5.64 |
| Y7 | 156.9 | 6.37 / 6.50 / 6.82 | 183.9 | 5.44 / 5.33 / 5.10 |
| Y8 | 141.4 | 7.07 / 7.20 / 7.51 | 200.8 | 4.98 / 4.87 / 4.65 |
| Y9 | 125.8 | 7.95 / 8.07 / 8.35 | 217.8 | 4.59 / 4.49 / 4.27 |
| Y10 | 112.5 | 8.89 / 8.99 / 9.22 | 234.7 | 4.26 / 4.16 / 3.95 |
| Y11 | 95.5 | 10.47 / 10.54 / 10.70 | 251.7 | 3.97 / 3.88 / 3.68 |
| Y12 | 78.2 | 12.79 / 12.79 / 12.79 | 267.7 | 3.74 / 3.64 / 3.45 |

The launch-row taps (up Y12, down Y1) have no skew: they give the path-speed scale s on their own. From up Y12 to
up Y1 the ripple gains 22.4 ns × k, and from down Y1 to down Y12 it loses the same.

## Running it (board)

Copy these to the Pico:
- `pico/skew_decode.py`, `pico/skew_run.py` and `pico/skew_plan.txt` (the clock list, made on the host by
  `tools/gen_plan.py`: the full candidate list does not fit the Pico's heap; the runner reads it line by line);
- `platform/gf180/pico/gf180_board.py` (pin map: GP0 clk, GP1 rst_n, GP2..7 config, GP8..13 = fpga[47..42]);
- `skew.bit` into `bitstreams/`.

Then:

```python
import skew_run; skew_run.run("bitstreams/skew.bit")                    # 2.8 .. 13.3 MHz, 495 clocks, 6 windows each
skew_run.run("bitstreams/skew.bit", f_lo=5_000_000, f_hi=7_000_000)     # part of the range
skew_run.point("bitstreams/skew.bit", 6_000_000, wins=40)              # one clock, more windows
```

What the runner does:
- It loads the bitstream and waits for `fpga_busy` low.
- It reads the clock list `skew_plan.txt`: RP2040 sys clocks the PLL makes exactly (96-133 MHz, whole kHz) divided
  by an integer PWM divider of 7..64, at least 0.25 % apart (`tools/gen_plan.py`).
  - The PWM registers are written directly: DIV = 1, TOP = n - 1.
  - The period is exact. The duty is (n // 2) / n, which does not matter here: the design uses rising edges only.
- It goes upward, about 0.25 % per step. At each clock it holds `rst_n` low, sets the UART to clk / 16, releases
  reset and reads 6 frames (3 per pad length).
- It drops the first frame after each reset (seq 0). The sticky flops have no reset, so that frame still holds bits
  from before the reset: the previous clock's unfinished window, or bits shifted out of place by a reset in mid-frame.
  It is always a psel-0 frame. The first sweep on chip 1 kept it, which spoilt its psel-0 onsets.
- One sweep takes about 25 s of board time (mock), plus the USB output.
- It restores 125 MHz at the end.

Output per clock: one header line, then one line per pad length. Each of the 6 groups is a column and direction;
its 12 characters are rows Y1..Y12. Each character is the number of windows in which that tap saw an error: `.` =
none, `3` = all 3 windows.
Expected near 5.9 MHz if k = 0.3 (pico mock, model delays):
```
f 5.8667 MHz sys 105600/18 frames 6/6 crc 0 junk 0
  p0 w3 X1u 33333....... X1d .....3333333 X3u 33333....... X3d ......333333 X7u 33333....... X7d .....3333333
  p1 w3 X1u 3333333..... X1d .....3333333 X3u 3333333..... X3d ....33333333 X7u 3333333..... X7d ....33333333
```
The up chains fail from Y1 downward and the down chains from Y12 upward as the clock rises. With 4 pad LUTs (p1)
each chain fails one or two rows earlier.

## Reading the result (host)

```sh
python3 tools/skew_read.py sweep.log bitstreams/gf180/skew-db883bf7/predict.json [--clk-out clk_measured.json]
```

The script prints:
1. **Fail period per tap and pad length.** T = 1000 / f, between the last clean clock and the first failing one.
   It also prints `T_solid`, the first clock where every window fails, and the model T for k = 0, 0.3 and 1.
2. **Fit** of `T = s * D - k * dclk` over all taps, and per column. `s` is the silicon speed relative to the model,
   and `k` is the measured ripple relative to the computed one. In the mock (0.3 ns threshold noise) k comes back
   within ±0.01. Then the same fit with a constant: `T = a + s * D - k * dclk`. Every tap of a chain shares its
   launch section, so `a` holds whatever that section has that the model lacks.
3. **Mean row increment** per column and direction, over the interior rows (launch row left out), measured / model.
4. **Per-row clock step** for each column, from the up/down difference, with the cumulative Y1 - Y12. A uniform
   ripple gives a constant step of k × 2.04 ns. The two end steps (Y12->Y11, Y2->Y1) use a launch-row tap and are
   biased by its own path.
5. **`--clk-out`:** the computed clock map scaled by k, in the format of `tools/clk_tt3v30.json`.

Logs from the runner before the stale-frame fix (no "first frame after each reset dropped" in the header) are read
in old mode. The first clock is skipped, and a psel-0 tap counts as failing only when 2 or more windows fail. `--old`
forces this mode.

Symptoms:

| symptom | likely cause |
|---|---|
| no frames at any clock | config / clock / reset / UART pin (check `fpga_busy`, scope GP9) |
| `NO FRAMES` or `crc` > 0 only above some clock | the control logic stops (model: 15.1 MHz at k = 1); ignore taps there |
| `crc` > 0 at low clocks | UART / readout chain fault: the data is wrong, not late |
| every tap of a half column fails at every clock | its toggle-reset copy (H of Y5 / Y8) released a clock late, or that toggle row is dead |
| one tap fails at every clock | dead capture flop or toggle in that row |
| one tap never fails | its error flop or sticky is stuck at 0 (compare the other pad length) |
| up / down onsets mirror the model at k ≈ 1 | full ripple (nextpnr is optimistic for paths running south) |
| per-row steps not constant | the ripple is not uniform: use the per-row arrivals instead of a single k |

## Chip 1 result (2026-12-07, run 2)

The log is from the old runner, so it was read in old mode. Numbers are for psel 1 plus psel 0 at 2 or more windows.

| quantity | X1 | X3 | X7 | model k = 0 | model k = 1 |
|---|---|---|---|---|---|
| up increment (north hop - clock step), ns/row | 10.4 | 10.1 | 10.0 | 14.9-15.1 | 12.9-13.1 |
| down increment (south hop + clock step), ns/row | 17.1 | 17.3 | 16.4 | 16.7-17.1 | 18.7-19.1 |
| fit with constant: a (ns) / s / k | 49.7 / 0.84 / 1.22 | 49.1 / 0.84 / 1.33 | 52.7 / 0.81 / 1.40 | | |
| fit without constant: s / k (rms 16.6 ns) | 1.09 / 1.11 | 1.09 / 1.20 | 1.08 / 1.25 | | |

How to read it:
- **Vertical hops.** Both directions are faster than the k = 1 model, which is therefore pessimistic for vertical
  hops. The down increment equals the k = 0 model.
- **Launch-row taps.** Up Y12 and down Y1 take 120-148 ns, against 78-111 ns in the model.
  - Each chain carries a constant of about 45-50 ns that the model lacks: tog → 3/4 pad LUTs → mux → capture.
  - It is the same in all three columns.
  - It is a constant, not a ripple: the launch-row taps launch and capture in the same tile.
  - The fit with the constant has rms 6-7 ns.
- **The constant does not carry over.** Applied to the earlier designs (`a + s × retime(k / s)`), it predicts
  `lcd_rtl` at 154 ns, but silicon passes at 122-123.5 ns. So the constant belongs to this design.
  - Open question: switching after each clock edge (every toggle, chain LUT and capture switches every clock), or a
    model error in the launch section.
- **Odd taps.** X3/X7 up Y9 and Y10 fail at the same clock. X7 down Y1-Y3 at psel 0 all fail at 6.8 MHz.

## Frame format

13 bytes per window: `A5 | seq[6:0] psel | 9 bytes sticky bits | crc8 | 5A`.
- The sticky bits come out of the chain's last stage first, LSB first per byte.
- The stage order is set by `tools/skew_map.py`: per column (X1, X3, X7), up Y12 → Y1, then down Y1 → Y12.
- crc8: poly 0x07, init 0, MSB-first register, bit-serial over the data bits of bytes 1..10 in wire order.

`pico/skew_decode.py` parses it in MicroPython and CPython.

## Build and tests (host)

```sh
# generated files current, RTL testbench (injected tap failures, checked by sim/check.py), Pico runner under unix
# MicroPython with a 64 KB heap, Pico runner + reader against a fake chip at k = 0 / 0.3 / 1 and with CRC faults
sim/run_tests.sh <outdir>
# rebuild the pinned bitstream byte for byte (repo root, gf180 shell); writes predict.txt / predict.json
nix develop .#gf180 -c bitstreams/gf180/build.sh skew-db883bf7
# model on a routed build: per-tap prediction, slowest non-probe paths (single and 16-clk), hold
python3 tools/skew_model.py design_out.json bitstreams/gf180/fabric/fabulous/.FABulous tools/clk_tt3v30.json
```

`tools/clk_tt3v30.json` is the computed clock arrival per tile, from OpenSTA per tile netlist with SPEF at tt3v30
(the script is not in this repo): LUT4AB 2.04 ns per tile, RegFile 1.97, DSP 2.55 per 2-row
supertile, plus insertion.

## Limits

- **Up/down route difference.** The per-row step subtracts the model's route difference between the up and down
  hops: about 1.5 ns per row, from different pips. An error in that difference goes into the step at half size. The
  (s, k) fit does not depend on it as much.
- **Toggle reference.** Only the onset is valid: see "Toggle pattern" above.
- **Clock step vs route direction.** Two quantities can be observed:
  - up increment = north hop - clock step;
  - down increment = south hop + clock step.

  This holds for any path that starts and ends inside the fabric, not just here. A clock step and a north/south
  route difference that the model lacks look the same. So k means the clock step given the model's north and south
  pip delays, which is all a timing model needs for in-fabric paths. Pad paths are different: there the absolute
  clock arrival counts, and this test cannot give it.
- **Columns.** Only the LUT4AB columns X1, X3 and X7 are measured. The RegFile, DSP and SRAM columns have their own
  tile delays in the clock map and are not measured here.
