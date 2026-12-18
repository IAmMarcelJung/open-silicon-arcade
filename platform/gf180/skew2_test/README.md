# skew2_test: where the skew probe's 50 ns constant comes from

On chip 1, `skew_test` (v1, `../skew_test/README.md`) showed that every probe chain carries a constant of about
45-50 ns that the timing model lacks. The row increments themselves are faster than the model. Silicon fits
`T = a + s × D − k × dclk` with a ≈ 50 ns, s ≈ 0.83 and k ≈ 1.3. The constant does not carry over to other designs:
lcd_rtl and bounce match the model within 1-3 %.

The timing model must stay pessimistic: a design must run at the Fmax nextpnr gives. So the constant has to be located
before the model can be trusted. This test separates three candidates:

| candidate | what this test changes | the reading if this is the cause |
|---|---|---|
| model error in the launch section (pad LUTs, in-tile routes) | pad length 0, 1, 2 or 3 stages, all inside the launch tile | the constant grows with the pad length: `p` > 0 per stage |
| switching activity (all chains, 72 captures glitch every clock) | one chain toggles, the others are held | the constant shrinks with one chain: `d_single` < 0 |
| something at launch / capture (toggle clk-to-q, first node, capture flop) | pad length 0 = toggle → first node → capture, 2 LUTs in one tile | the constant stays at every pad length and activity |

Two LUT ring oscillators measure the delay per LUT + hop with no clock involved. One runs vertically and one runs in a
tile. They also act as a supply sensor: each is measured with the chains quiet and with the chains toggling.

Desk check on the v1 data, before this build: every v1 path crosses a terminal turnaround (a route that leaves into
the Y0 / Y13 terminal tile and comes back). That is not the cause. X1's down chain has none and carries the same 53 ns.
A second turnaround on a path adds about 10 ns: v1 X3 up Y10 / Y11 and X7 down Y1 / Y2. The model gives every tap's
turnaround count (`n_term`), and the reader fits it as `t`.

**Status:** v2 ran on chip 1 (runs 1 + 2, "Board result"). v2b ran on chip 1 on 2026-12-08 (full sweep + band clocks;
section "v2b", "Board result v2b").

## Bitstream

| package | file | sha256 | md5 | LC | taps (model, tt3v30, ideal clock) | other paths |
|---|---|---|---|---|---|---|
| `bitstreams/gf180/skew2-0c016a66` | `skew2.bit` | `0c016a66` | `c6a7a9cb` | 447 / 480 | 33.8 .. 273.3 ns | single-clk ≤ 64.1 ns (15.6 MHz) at k = 0, ≤ 72.0 ns (13.9 MHz) at k = 1; hold ≥ 11.3 ns |
| `bitstreams/gf180/skew2b-cdd89b2c` (v2b) | `skew2b.bit` | `cdd89b2c` | `928f51f4` | 448 / 480 | 34.8 .. 267.7 ns | single-clk ≤ 61.5 ns (16.3 MHz) at k = 0, ≤ 72.0 ns (13.9 MHz) at k = 1; hold ≥ 11.3 ns |

- Seed 5 has the best control margin of seeds 1-9. v2b: seed 2 of 1-9, the same control margin as v2 at k = 1.
- `predict.txt` and `predict.json` hold, per tap and pad length: D, dclk, T(k) and `n_term`. They also hold the
  path elements of the launch-row taps, and per ring the stages with route and arc.

## Pins

As `skew_test`: `rst_n` fpga[45] ← GP10, `uart_tx` fpga[46] → GP9 (UART1 RX), clock GP0. All other pads are high-Z IO
cells. The pcf is `../skew_test/syn/skew_test.pcf`.

## Design

The geometry is in `tools/skew2_map.py`. `syn/gen_probe.py` generates `rtl/skew2_probe.sv`, which holds every probe and
ring cell pinned by `BEL`. It also generates `rtl/skew2_modes.sv`, the mode table.

Probe columns X1, X3, X7, rows Y1..Y12:

| LC | interior rows | up launch tile Y12 | down launch tile Y1 |
|---|---|---|---|
| A | `tog`: toggle flop, held at 0 by its half column's reset copy | `tog` | `tog` |
| B | `up`: up-chain node | first up node (length mux) | down pad stage P1 |
| C | `dn`: down-chain node | up pad stage P1 | first down node (length mux) |
| D | `eu`: up tap capture `(node ^ tog) & acc & on` | `eu` | down pad P2 |
| E | `ed`: down tap capture | up pad P2 | `ed` |
| F | `su`: up sticky / readout stage | `su` | down pad P3 |
| G | `sd`: down sticky / readout stage | up pad P3 | `sd` |
| H | Y5 / Y8: toggle-reset copies (`rst` or column hold); Y6 / Y7: shift flops; others free | free | free |

- **Chains.** The up chain runs Y12 → Y2 (11 taps), the down chain Y1 → Y11 (11 taps). v1 had 12 taps per chain.
  - The far-end taps are gone: their LCs in the launch tile now hold the pads.
  - The far-end per-row steps used a launch-row tap and were biased anyway.
- **Pads.** The pad stages and the length mux are in the launch tile:
  - `P1 = tog & on`
  - `P2 = sel2 ? tog : P1`
  - `P3 = sel1 ? tog : P2`
  - `first = on & (sel0 ? tog : P3)`

  So pad length L (`sel[L]` = 1, none for L = 3) puts L stages between the toggle and the chain.
  - L = 0 is the shortest path the method allows: toggle → first node → capture flop, 2 LUTs in one tile. This is the
    "direct FF → FF pair". A capture needs a reference that toggles in step, so a pair with one LUT cannot be told
    late from on time.
  - In the edge tiles the router sends several in-tile connections through the terminal (`n_term` rises with L).
    The reader fits that as `t`.
- **Activity.**
  - A held column is kept in reset: its 12 toggles stay 0 and all its nodes and captures are quiet.
  - A held chain inside an active column is gated at its first node and at P1 (`on` = 0), and its captures are gated
    by `on`.
  - `col_hold` is one flop per column, feeding both half-column reset copies. So both halves release in the same clock.
    The model times every path into the copies as single clock.
- **Rings** (`RING_V`, `RING_L`). Stage 0 is `~(en & last)`, the others are buffers.
  - V: X5 B Y1 → Y12, then C Y12 → Y1. 24 stages: 22 vertical hops and 2 in-tile turns.
  - L: X2Y6 A..H, then X2Y7 A..H. 16 stages: 14 in-tile hops and 2 vertical hops.
  - Off by default (`ring_en` = 0: stage 0 holds 1, the ring is static). A ring runs only in its own windows.
  - Edge counter (`skew2_ctrl`): `&(ring_out | ~ring_en)` is sampled every clock (3 flops). Rising edges during `acc`
    are counted in a 14-bit counter, which is cleared at each frame end.
- **Control** (`rtl/skew2_ctrl.sv`).
  - Frame, tick enable and CRC work as in v1.
  - A 4-bit mode register steps on at each frame end (mode 0 after reset). The mode controls are decoded from it.
  - Synth with `-nofsm -nordff`: otherwise yosys turns the decode into a ROM and moves the mode register behind it.
  - Every window is GUARD 1 tick, then `acc` for 2^10 − 1 ticks (16368 clk), then the frame.

### Window modes (one per window, cycled by the design)

| mode | tag | chains toggling (counting) | pad L | ring |
|---|---|---|---|---|
| 0-3 | `aL0` .. `aL3` | all 6 | 0 .. 3 | - |
| 4-9 | `s1u` `s1d` `s3u` `s3d` `s7u` `s7d` | that one (other columns held in reset, the other chain of its column held) | 3 | - |
| 10, 11 | `qRV`, `qRL` | none (all columns held) | - | V, L |
| 12, 13 | `aRV`, `aRL` | all 6 | 3 | V, L |

`aL3` against `s*` gives the activity effect on the taps. `qR*` against `aR*` gives the effect of chain activity on the
ring. `aR*` against `aL3` gives the effect of the ring's own activity on the taps.

### Frame format

15 bytes per window: `A5 | seq[3:0] mode[3:0] | 9 bytes sticky bits | cnt lo | cnt hi | crc8 | 5A`.
- The sticky chain has 66 stages and 72 bits are sent; the last 6 bits are 0.
- The bits come out of the chain's last stage first, LSB first per byte.
- The stage order is `chain_order()`: per column (X1, X3, X7), up Y12 → Y2, then down Y1 → Y11.
- crc8: polynomial 0x07, init 0, over bytes 1..12 as in v1.

`pico/skew2_decode.py` parses it in MicroPython and CPython. Seq 0 after a reset is stale (the sticky flops have no
reset), so the runner drops it, as in v1.

## Model prediction

Launch-row taps (dclk = 0) and rings, tt3v30, ideal clock. All taps are in `predict.txt`.

| launch-row tap (ns) | L0 | L1 | L2 | L3 |
|---|---|---|---|---|
| X1 up Y12 | 33.8 | 52.2 | 69.6 | 88.9 |
| X1 dn Y1 | 35.6 | 53.7 | 65.9 | 87.1 |
| X3 up Y12 | 37.2 | 56.3 | 76.2 | 102.3 |
| X3 dn Y1 | 37.2 | 59.2 | 69.5 | 88.0 |
| X7 up Y12 | 36.5 | 53.2 | 74.1 | 95.1 |
| X7 dn Y1 | 38.3 | 56.4 | 66.5 | 85.2 |

Row step along a chain: ~16.5-18.5 ns per row in the model.

- A pad stage costs 10-26 ns in the model: in-tile route 11-17 ns + LUT 2-6 ns.
- The v1 constant would put the L0 launch-row taps at about 36 × 0.83 + 50 ≈ 80 ns = 12.5 MHz, inside the sweep.
  Without a constant they stay out of reach (~26-30 MHz). Their neighbour taps carry the L = 0 information either way.

| ring | stages | model period | f | per stage (route + LUT) |
|---|---|---|---|---|
| V (vertical) | 24 | 783.6 ns | 1.276 MHz | 16.3 ns |
| L (in-tile) | 16 | 609.8 ns | 1.640 MHz | 19.1 ns |

- The edge count is valid where f_clk ≥ 2.5 × f_ring (no aliasing): above ~3.2-4.1 MHz in the model.
- The model has one delay per arc for both edges, so period = 2 × one trip.

## Running it (board)

Copy these to the Pico:
- `pico/skew2_decode.py`, `pico/skew2_run.py`;
- `../skew_test/pico/skew_plan.txt` (the same 495 clocks as v1);
- `platform/gf180/pico/gf180_board.py`;
- `skew2.bit` into `bitstreams/`.

Then:

```python
import skew2_run; skew2_run.run("bitstreams/skew2.bit")                    # 2.8 .. 13.3 MHz, 495 clocks, a few min
skew2_run.run("bitstreams/skew2.bit", f_lo=5_000_000, f_hi=7_000_000)     # part of the range
skew2_run.point("bitstreams/skew2.bit", 6_000_000, cycles=10)             # one clock, 10 windows per mode
```

Per clock, the runner resets the design and reads frames until every mode has one window (the first frame after the
reset is stale and dropped). It stops at 4 × 14 frames or at the timeout if a mode is still missing. It reads two
frames at a time: above ~5 MHz the frames come faster than MicroPython decodes them. It prints a header line and one
line per mode: `m<mode> <tag> w<windows> n<ring edges> <chains>`.
- Each chain group has 12 characters for rows Y1..Y12, with `_` where the chain has no tap.
- Single-chain modes print only their own chain. Quiet ring modes print no chain.

Expected near 6.0 MHz for a chip like v1 (pico mock: s 0.83, k 1.3, a 50 ns):
```
f 6.0000 MHz sys 96000/16 frames 14/14 crc 0 junk 0
  m0 aL0 w1 n0 X1u _111........ X1d ......11111_ X3u _111........ X3d .....111111_ X7u _111........ X7d .....111111_
  m3 aL3 w1 n0 X1u _111111..... X1d ...11111111_ X3u _11111111... X3d ...11111111_ X7u _1111111.... X7d ...11111111_
  m4 s1u w1 n0 X1u _111111.....
  m10 qRV w1 n3482
  m11 qRL w1 n4473
  m12 aRV w1 n3482 X1u _111111..... X1d ...11111111_ X3u _11111111... X3d ...11111111_ X7u _1111111.... X7d ...11111111_
```
With an activity effect, `s1u` fails fewer rows than `aL3`. If the pad stages are slower than modelled, each step
from `aL0` to `aL3` fails more rows than in the mock.

## Board result (chip 1, runs 1 + 2, 2.8 .. 13.3 MHz)

Measured against the sign-off model (worst LUT pin + stitched clock map, the Doom model):
- **Path timing:** every single-chain tap is faster than the model (66 taps, measured / model 0.68-0.96, median
  0.83). Of the all-chain taps clear of the bands, 230 of 232 are faster; the other two are within 1.3 %, next to a
  band. Fit: `T = 18 ns + 0.71 × D_wp − 1.45 × dclk_stitched` (rms 7 ns).
- **Constant:** ~20 ns. It does not grow with the pad length (pads are faster than modelled) and does not depend on
  activity (single − all chains −0.1..−2.2 ns).
- **Rings:** V 1.659 MHz = 0.77 × model (12.6 ns per stage), L 1.93 MHz = 0.85 × model. Ring V +0.14 % with
  the chains on.
- **Ring L** breaks about 93 % of its UART frames: the UART control flops sit below it in column X2.
- **Whole-chain bands** (see Symptoms): not timing, cause open.

## Reading the result (host)

```sh
python3 tools/skew2_read.py sweep.log bitstreams/gf180/skew2-0c016a66/predict.json [--taps]
```

The reader prints:
0. **Glitches:** clocks where every tap of a chain failed (whole-chain bands: launch / clock events, not path
   timing) are left out of that chain's onset search and listed per mode. The onset is the first failing clock
   after which the tap fails at ≥ half of the clocks in the next 5 % (at least 4 clocks); single fails below it are
   counted.
1. **Per mode:** the fit `T = a + s × D − k × dclk` over that mode's taps.
2. **Joint fit** over all tap measurements: `T = a + s × D − k × dclk + p × L + d_single × [single] + d_ring × [ring on]`.
   A second fit adds `+ t × n_term`.
3. **Constant vs pad length:** `a(L)` with s and k of the joint fit. Then per chain, the pad step
   `T(L+1) − T(L)`, measured / model.
4. **Activity:** `T(single) − T(aL3)` per chain.
5. **Rings:** the measured frequency over the unaliased clocks, as silicon / model and per stage. Also the period
   change between chains quiet and chains toggling.
6. **RESULT lines** (`key=value`) for scripts.

How to read it:

| result | meaning |
|---|---|
| `a(L)` flat, `p` ≈ 0, `d_single` ≈ 0 | the constant is at launch / capture (toggle, first node, capture flop, or the clock at that tile), not in pads or activity |
| `p` > 0, ring L silicon / model > 1 | in-tile route + LUT slower than modelled (per stage `p`); ring L gives it with no clock |
| `d_single` ≈ −a, ring droop > 0 | switching-activity derate (supply): a model margin for high-activity designs, not a pip error |
| `t` > 0 | a terminal turnaround costs `t` more than modelled |
| ring V silicon / model vs the v1 increments | (north + south hop + 2 LUT) with no clock: checks the up + down increment sum of v1 (10.2 + 17.0 ns/row) |

## Symptoms

| symptom | likely cause |
|---|---|
| no frames at any clock | config / clock / reset / UART pin (as v1) |
| `NO FRAMES` or `crc` > 0 only above some clock | control limit (model 13.9 MHz at k = 1); ignore taps there |
| a mode never appears | mode register / decode (check `seq` and `mode` in the frames) |
| `n` > 0 in a non-ring mode, or `n` = 0 in a ring mode at every clock | edge counter or ring enable fault |
| ring `n` not smooth against the clock at the high clocks | ring jitter, or the ring is faster than modelled (aliasing reaches higher clocks: raise `--ring-margin`) |
| every tap of a column fails in single modes only | its column release (`col_hold`) reaches the two half columns in different clocks |
| one tap fails at every clock | dead capture flop or toggle in that row |
| `junk` ≈ 15 per frame lost, the ring L modes (`qRL`, `aRL`) mostly missing | board run 1: while ring L runs, a frame loses a byte; the UART control flops are in column X2 below the ring (X2Y6/7), downstream on the clock ripple: the ring probably disturbs the clock there. v2b tests this (section "v2b") |
| whole chains fail in bands of a few clocks | chip 1: ~1 % wide bands, per mode and column group (X1 + X3 together, X7 apart), denser above 8 MHz, everywhere above 12 MHz; cause open; the reader leaves them out |

## Build and tests (host)

```sh
# per variant (v2, v2b): generated RTL current, RTL testbench (iverilog: zero-delay cells, ring stages delayed,
# injected faults per mode, toggle phase / hold monitors, ring edge counts) checked by sim/check.py, Pico runner under
# MicroPython with a 64 KB heap; then the Pico runner + reader against a fake chip (sim/mock_cases.txt: v1-like
# constant, activity, pad stage, turnaround, ring scale + droop, CRC faults, board run 1: lost ring L frames +
# whole-chain glitch bands + a UART FIFO that floods; v2b: static bands, window-start bands, the band-only call)
sim/run_tests.sh <outdir>
# rebuild the pinned bitstreams byte for byte (repo root, gf180 shell); writes predict.txt / predict.json
nix develop .#gf180 -c bitstreams/gf180/build.sh skew2-0c016a66 skew2b-cdd89b2c
# regenerate the v2b RTL (v2: no variable)
SKEW2_VARIANT=v2b python3 syn/gen_probe.py > rtl/skew2b_probe.sv
SKEW2_VARIANT=v2b python3 syn/gen_probe.py --modes > rtl/skew2b_modes.sv
```

The pico mock recovers its chip's parameters: a within 2 ns, s within 0.01, k within 0.12, p / d_single / d_ring
within 1 ns, t within 1.5 ns, ring scale within 0.5 % and droop within 0.3 %.

## v2b

Two questions from the v2 board runs, one bitstream (`skew2b-cdd89b2c`, `SKEW2_VARIANT=v2b` in `tools/skew2_map.py`).
Everything else is as v2: probe cells, ring V, control RTL, pins, frame format.

1. **Ring L UART loss.** Ring L moves from X2Y6/7 to X2Y1/2, the top of column X2. The clock ripples up a column
   (Y12 → Y1), so no flop sits downstream of the ring on its column's clock. If the ring disturbed the clock there,
   the ring L frames now all arrive (`junk` 0, `qRL` / `aRL` with all their windows). If they still break, the cause is
   not the column clock (supply, or coupling into a neighbour tile).
   - The router takes 7 of the ring's in-tile hops in Y1 through the north terminal (X2Y0) in every seed: ring L is
     now 7 in-tile + 7 terminal + 2 vertical hops (model 1.761 MHz). Its wires also pass X1Y2 and X0Y2.
   - Ring L now sits next to the down-chain launch tiles of X1 and X3 (Y1): `aRL` against `aL3` reads the ring's
     effect on them.
2. **Whole-chain bands: event or static.** On chip 1 whole chains fail in every window at some clocks in some modes
   (e.g. `aL0` at 5.7647 MHz, `aL3` at 4.2462 MHz), even the launch-row taps (2 LUTs in one tile, far from their
   timing limit): a toggle, capture or clock fault, not path timing. In v2 no column is released at the start of an
   all-chain window (the toggles run freely from `aRV` through `aL3`). What changes at the start of `aL0` is the pad
   select and ring L stopping (after `aRL`); at `aL3` the pad select. v2b adds a twin after each: `aL0n` and `aL3n`
   have the controls of the mode before them, so only `acc` changes at their window start (stickies are still read
   per window).
   - Band in `aL0` / `aL3` only → an event at the window start (mode change).
   - Band in both → the static setting at that clock (pad length, column group), not the window start.

Mode table v2b (16 modes; the decoder and the reader take it from the file name `skew2b.bit` and from
`predict.json` "variant"):

| mode | 0 | 1 | 2 | 3 | 4 | 5 | 6-11 | 12, 13 | 14, 15 |
|---|---|---|---|---|---|---|---|---|---|
| tag | `aL0` | `aL0n` | `aL1` | `aL2` | `aL3` | `aL3n` | `s1u` .. `s7d` | `qRV` `qRL` | `aRV` `aRL` |

Run (copy `skew2b.bit` into `bitstreams/` on the Pico, other files as v2):

```python
import skew2_run; skew2_run.run("bitstreams/skew2b.bit")    # full sweep, 495 clocks, as v2
skew2_run.bands("bitstreams/skew2b.bit")                     # band clocks only, 20 windows per mode, about a minute
```

`bands()` runs the chip 1 band clocks 4.2462, 4.4464, 4.6667, 4.9259, 5.2000, 5.3913, 5.7647 MHz and the clean
control 5.7000 MHz (`BAND_CLOCKS`, exact plan clocks). Expected on a chip like chip 1 (pico mock, bands at the window
start only):
```
f 5.7647 MHz sys 98000/17 frames 320/320 crc 0 junk 0
  m0 aL0 w20 n0 X1u _+++++++++++ X1d +++++++++++_ X3u _+++++++++++ X3d +++++++++++_ X7u _+++++++++++ X7d +++++++++++_
  m1 aL0n w20 n0 X1u _........... X1d ........+++_ X3u _........... X3d .......++++_ X7u _........... X7d .......++++_
  ...
  m13 qRL w20 n...
```
With static bands, `aL0n` fails like `aL0`. `junk` 0 and every ring L mode with all its windows: the move fixed the UART
loss. The reader prints the comparison:

```sh
python3 tools/skew2_read.py bands.log bitstreams/gf180/skew2b-cdd89b2c/predict.json
#   window-start event: ...  aL0 only: 5.7647 (X1u ...)  aL0n only: -  both aL0 + aL0n: -
```
(`RESULT twin_aL0_base_only`, `twin_aL0_twin_only`, `twin_aL0_both`, the same for `aL3`.) Whole chains also fail from timing once the
chain's fastest tap fails (`aL3` from ~10 MHz in the mock), then in both: read the twin lines below that.

### Board result v2b (chip 1, 2026-12-08: full sweep 495 clocks + `bands()`)

- **Ring L UART loss: gone.** `junk` 0 and `crc` 0 at all 495 sweep clocks and the 8 band clocks; `qRL` / `aRL` have
  every window. With the ring at the top of X2 nothing downstream on the column clock breaks (consistent with the
  clock-ripple explanation; the control placement changed too).
- **Bands: not gone, moved, and static.**
  - The v2 band clocks (`bands()`: 4.2462 .. 5.7647 MHz, 20 windows per mode) are clean in v2b.
  - The sweep has new whole-chain bands from 6.525 MHz up, e.g. 6.525-6.59 and 7.59-7.67 MHz in every L3 all-chain mode
    (`aL3`, `aL3n`, `aRV`, `aRL`) but not in `aL0`..`aL2` or the single modes; 8.74-8.87 and 10.80-10.95 MHz in `aL0`
    and `aL0n` only.
  - Twins: `aL0n` / `aL3n` band with their base at 16 / 37 clocks, alone at 0; the base alone at 14 / 7 clocks
    (1 window per mode, mostly band edges). Not a window-start event: the band follows the pad select, the activity
    (all chains) and the clock, and its clocks change with the build. Ring L did not cause the v2 bands (it was off in
    those modes); the bands moved with the placement.
  - With 20 windows per mode the twins match their base at every band clock. The same fabric clock from other
    sys / divider pairs (6.525 MHz = 104400/16 and 130500/20; 6.55 MHz from three pairs) and at duty 25 % and 75 % gives
    the same bands: set by the fabric clock frequency alone, inside the fabric.
  - Not explained by chain transitions landing on a tile's clock edge: against clean clocks within 4 %, that score
    ranks band clocks at chance (AUC 0.48-0.56). Mechanism open. Bands are ~1 % wide and build-specific: test a design
    at a few clocks around its operating point.
- **Path timing: as v2.** Joint fit a 18.0 ns, s 0.721, k 1.94 (v2: 20.3 / 0.721 / 2.09), rms 7.1 ns; pad step p 1.9 ns;
  activity −0.7 ns; terminal turnarounds t 0.1 ns.
- **Rings.** V 1.610 MHz = 0.795 × model period (v2 1.659 MHz, 0.77; other routing). L (7 in-tile + 7 terminal + 2
  vertical hops) 1.812 MHz = 0.972 × model (v2 in-tile ring 0.85): per trip silicon +17 ns over v2 where the model
  says −21 ns, so a terminal turnaround hop is ~2.4 ns slower than an in-tile hop on silicon but ~2 ns faster in the
  model (LUT arcs differ between the rings too). Chains toggling slow both rings by 0.2 %.

## Limits

- **Pad stage routes are the router's choice.** In the edge launch tiles, several in-tile connections go through the
  terminal. `p` and `t` are separated only as far as `n_term` varies independently of L (the mock shows they
  separate on this routing).
- **Rings: both edges together.** A ring gives the rise + fall sum per stage. The model has one value per arc, so its
  period is pessimistic wherever rise and fall differ.
- **Rings: clock range.** Below 2.5 × f_ring the count aliases; the reader drops those clocks.
- **Activity is per chain, not per element.** Single-chain mode still toggles the 12 toggles of its column. Ring modes
  add the ring's own switching.
- **Clock step vs route direction:** as v1. Only (north hop − clock step) and (south hop + clock step) can be observed
  for in-fabric paths. Ring V gives their sum without the clock.
