# rf_test: gf180 RegFile first-silicon test

Fabric-only bitstreams (no CPU, no QSPI) that test all 12 `RegFile_32x4` tiles (X4Y1..X4Y12) of the gf180 FABulous
fabric and report over UART to the board RP2040. Motivation: on Greyhound (IHP) RegFile tiles X4Y6..Y11 took no writes
on silicon. The gf180 Doom core keeps RF + PC in 9 of the 12 tiles.

## Bitstreams

| name | package (`bitstreams/gf180/`) | what | read ports |
|---|---|---|---|
| `rf_a0b0` | `rf_a0b0-016ca355` | test: per-tile pass/fail flags (A, B) + first failure | async (as the core uses them) |
| `rf_a1b1` | `rf_a1b1-46c55c43` | test, same | registered (AD_reg = BD_reg = 1) |
| `rf_dump` | `rf_dump-376ad2c7` | raw contents of all 12 x 32 words (A and B nibble) after the last pattern | async |

All 12 RegFiles are pinned with `(* BEL = "X4Yn/A" *)`. Every pad except the three design pins has an explicit IO
cell with T = 1 (high-Z, `rtl/rf_test_top.sv` `nc[]`); the build gate `common/tools/hiz_check.py` checks all 48 pads
on the routed fasm.

## Pins

| signal | pad | RP2040 |
|---|---|---|
| `rst_n` (in, low = reset) | fpga[45] X0Y1/C | GP10 |
| `uart_tx` (out, 8N1, baud = fabric clk / 16) | fpga[46] X0Y1/B | GP9 = UART1 RX |
| (high-Z) | fpga[47] X0Y1/A | GP8 = UART1 TX (claimed by the UART, not used) |

## What one pass does

Counter-driven schedule, 8 clk per address slot, 32768 clk per pass, a frame every 16 passes.
For each of 8 patterns (zero, ones, checker, ~checker, a, a ^ a4, ~a, ~a ^ a4):
1. write: tile k only (k = 0..11) with `pattern ^ k` (tile key: a swapped/misrouted W_en shows up as another tile's
   key); zero and ones are written to all tiles at once. W_en is a 1-clk pulse per slot.
2. R1 and R2: port A reads `a`, port B reads `~a` (independent decoders); compare per tile with `pattern ^ key`.
   During reads W_en = 0 while D / W_ADR carry wrong data: a W_en that is stuck on or follows a wrong net corrupts
   the tile, and R2 sees it.

The per-tile W_en source pip differs per tile (`syn/report.py`: J2MID_*, JN2END0, JS2END0, JW2END0, S2END3, N2END3, ...),
so the test also covers the W_en mux inputs, including N2END3 (the mux default).

## Running it (board)

Copy `pico/rf_decode.py`, `pico/rf_run.py` and `platform/gf180/pico/gf180_board.py` (pin map GP0 clk, GP1 rst_n,
GP2..7 config, GP8..13 = fpga[47..42]) to the Pico, bitstreams to `bitstreams/`. Don't load with `board/utils.py` of
`mole99/wsrun1-fpga-bringup`: it toggles CS per word, and the board's config flash then corrupts some words. Then in the REPL (or via `mpremote exec`):

```python
import rf_run
rf_run.run("bitstreams/rf_a0b0.bit")                 # clock sweep 1 .. 12.5 MHz, 4 frames each
rf_run.run("bitstreams/rf_a1b1.bit")
rf_run.run("bitstreams/rf_dump.bit", freqs=(rf_run.FREQS[1],), wins=2)   # 5.21 MHz
```

The runner uploads the bitstream, **waits for fpga_busy low** (configuration done; the Greyhound gotcha was an
unconfigured fabric), then per clock: holds `rst_n` low, sets the UART to the actual PWM clock / 16, releases reset,
decodes frames. Clocks are 125 MHz / even N (exact, 50 % duty): 1.01, 5.21, 5.68, 6.25, 6.94, 7.81, 8.93, 10.42, 12.5 MHz; the PWM cannot
make 10.0 MHz ("10 MHz" = 10.42 MHz). The runner warns if a requested clock lands on an odd divisor.

## Reading the results

| symptom | likely cause |
|---|---|
| no frames at any clock | config not loaded / clock / reset / UART pin; check `fpga_busy`, scope GP9 |
| one tile fails A and B for every pattern, dump shows random words | W_en dead (never written) |
| one tile fails, dump shows another tile's key (e.g. A9 where 5 is expected) | W_en follows tile 9's enable |
| fails only from R2 / first fail in R2 | W_en stuck on or glitching during reads |
| A only or B only | read port / read address decoder of that port |
| only patterns adrx / adrxn, dump wrong in the upper 16 words | W_ADR4 / A_ADR4 path |
| failures appear above some clock only | timing (compare with the P&R crit below) |

First fail = first failing (port, R1/R2, pattern, address) in the window.

## Frame format

Summary (10 bytes, every 16 passes): `A5 | ver<<4 areg<<3 breg<<2 dump<<1 | 00 | win | fa[7:0] | fb[3:0]<<4 fa[11:8]
| fb[11:4] | ff_v<<7 ff_port<<6 ff_r2<<5 ff_pattern | ff_addr | 5A`. Dump bitstream: then `D5 | 384 x (AD<<4 | BD)
(tile-major) | 5D`. `pico/rf_decode.py` parses both (MicroPython and CPython).

## Build and gates (host)

```sh
# simulation gates: 3 variants x 9 fault cases (none, dead W_en, W_en stuck 1, W_en swapped, AD0 stuck 0,
# BD3 stuck 1, W_ADR4 stuck 0, dead tile 0 / 11), decoded and checked by sim/check.py
sim/run_gates.sh <outdir>
# runner + decoder on the host against a sim stream (fake machine / gf180_board)
python3 sim/pico_mock.py <outdir>/a0b0d0_dead.hex rf_a0b0.bit
# rebuild the 3 pinned bitstreams from rtl/ and check them byte for byte (repo root, gf180 shell)
nix develop .#gf180 -c bitstreams/gf180/build.sh rf_a0b0-016ca355 rf_a1b1-46c55c43 rf_dump-376ad2c7
# utilisation, crit, RegFile BELs vs the pin plan, W_en pips of one build (bitstreams/gf180/build/<package>/)
python3 syn/report.py design.fasm design_out.json pnr.log
```

New variants (other seeds, parameters): a recipe line in `bitstreams/gf180/build.sh`; `syn/rf_test.pcf` is
`syn/gen_pcf.py` output.

## Results (P&R, TM = tt3v30, 4 seeds per variant, best kept)

| bitstream | sha256 | md5 | LC | crit (nextpnr) | seed |
|---|---|---|---|---|---|
| `rf_a0b0.bit` | `016ca355` | `ed297fd2` | 379 / 480 (78 %) | 10.73 MHz | 4 |
| `rf_a1b1.bit` | `46c55c43` | `7fc14702` | 379 / 480 (78 %) | 10.47 MHz | 3 |
| `rf_dump.bit` | `376ad2c7` | `83d9985a` | 352 / 480 (73 %) | 10.04 MHz | 3 |

Seed spread 8.5..10.7 MHz (routing dominates: ~90 % of every critical path). In `rf_a1b1` the model times the
RegFile as combinational from address to data even with registered reads, so its number is pessimistic.
W_en sources across `rf_a0b0` + `rf_a1b1` cover all 8 W_en mux inputs (per tile: `syn/report.py`).
Pads: only fpga[46] drives (T = GND0), all others T = VCC0, in every build.
