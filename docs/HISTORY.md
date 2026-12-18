# How this repository got here

The development history of this repository was squashed into one commit for publication. This file records the path
instead: what was built, what was measured and what was decided. The engine forks keep their full commit history on
top of upstream: [`engines/doom_riscv`](../engines/doom_riscv) (smunaut/doom_riscv 02b0d80) and
[`engines/wolf4sdl`](../engines/wolf4sdl) (mozzwald/wolf4sdl 5387b99).

Dates are months. **Silicon** = measured on a board. **Emulator** = rvsim (Greyhound, HeiChips) or owsim (DI-OWAS).
In the gf180 table, (sim) = a cycle-exact simulator of its core that is not in this repository. Details live in the
linked files.

## Repository

| Date | Milestone |
|---|---|
| 2025-04 .. 2026-08 | Greyhound chip firmware parts (greyhound-ihp-v1) and board flashing helpers (greyhound-ihp-bringup) by Leo Moser and Stefan Huwar, later imported with their history into `platform/greyhound/sdk/`. A first Doom port attempt (2026-06) did not fit: the WAD was too big for the flash. |
| 2026-11 | Doom and Wolf3D move from the chip firmware tree into this layout: engine forks as submodules, platform layers per chip, the rule that engine switches are named by feature and never by chip (README "Chip-specific code"). Every move is gated by byte-identical reference images. |
| 2026-11 | Licences made REUSE compliant, Wolf3D gets its own newlib layer (no code derived from doom_riscv), the OPL2 emulator of the host build becomes DOSBox dbopl. Nix dev shells per chip, bitstream packages with RTL and a byte-identical rebuild script, [`BUILD.md`](BUILD.md) and [`BOARD.md`](BOARD.md) for outside builders. |
| 2026-12 | Repository named open-silicon-arcade. DI-OWAS gate added, gf180 platform and bitstreams added, release clean-up. |

## Greyhound (IHP SG13G2, CV32E40X + FABulous eFPGA)

### Doom v1 and the memory system (2026-11)
The first working image stored code and a stripped WAD in the 4 MB boot flash (XIP), ran from the 2 MB QSPI PSRAM and
showed the game through the designer's 160x120 `vga_framebuffer_periph` fabric framebuffer. **Silicon: 1.88-2.13 s/frame
(0.47-0.50 fps) at 25 MHz.** A board bench came first: hands-free SoC power cycling over a USB relay, a webcam screen
check, a boot-flash programmer on the RP2040.

rvsim (the chip emulator from greyhound-ihp-v1) first charged a fitted 335 cycles per PSRAM access and ran 2.6x slow
(5.23 s/frame, 0.19 fps). Rebuilt on the RTL bus timing, it gave 1.87 s/frame (0.53 fps) for v1 and matched silicon
cycles to wfi within 0.06 %. That model showed where the time went: one bus transaction at a time, an 8-line XIP
cache with 158-cycle misses, and PSRAM cost as pure transfer time. The "fixed ~340 cycles per PSRAM access" seen in the
PSRAM test were two XIP misses per loop iteration. Source: [Doom PERF.md](../platform/greyhound/doom/perf/PERF.md)
"Memory system".

### Doom optimisation steps (2026-11)
All at 25 MHz, silicon frame time from a camera (v1, step 1) and later from a logic analyser on a frame strobe. Data:
[PERF.md](../platform/greyhound/doom/perf/PERF.md), [steps.json](../platform/greyhound/doom/perf/steps.json).

| Step | Silicon s/frame (fps) | Emulator s/frame (fps) |
|---|---|---|
| v1 baseline | 1.88-2.13 (0.47-0.50) | 1.87 (0.53) |
| PSRAM in QPI mode | 1.00-1.07 (0.93-1.00) | 1.11 (0.90) |
| ladder base on the calibrated emulator | 1.0565 (0.95) | 1.040 (0.96) |
| render only the shown pixels (low detail, shown rows) | 0.7503 (1.33) | 0.758 (1.32) |
| rv32im libgcc/newlib | 0.7331 (1.36) | 0.722 (1.39) |
| hot code in internal SRAM + profile-guided flash layout | 0.5098 (1.96) | 0.503 (1.99) |
| C/Zcb/Zcmp/Zba/Zbb/Zbs code | 0.4407 (2.27) | 0.436 (2.29) |
| hot static data in internal SRAM | 0.3903 (2.56) | 0.371 (2.70) |
| fabric 8 KB I-cache, code copied to a Pmod PSRAM | 0.2915 (3.43) | 0.286 (3.50) |
| fabric 4 KB I-cache + 4 KB D-cache | 0.2906 (3.44) | 0.283 (3.54) |
| 8 KB I-cache + render straight into the fabric framebuffer | 0.2659 (3.76) | 0.263 (3.81) |
| + sound (8-channel SFX, I2S out of the fabric) | 0.2899 (3.45) | 0.292 (3.43) |
| + block mixing of the sound | 0.2872 (3.48) | 0.282 (3.54) |
| pin plan v3 bitstream (p8di3) | 0.2873 (3.48) | 0.282 (3.54) |
| + PSRAM fast read + COLORMAP in the fabric code window (board default) | 0.2591 (3.86) | 0.253 (3.95) |

Decided along the way: `-Os` measured 1.4 % slower than `-O2` (the 256 B XIP cache is far smaller than either hot
set). A renderer in the fabric was studied first, but a fabric instruction cache turned out to be the bigger lever
([fabric_renderer_study.md](../platform/greyhound/doom/docs/fabric_renderer_study.md)). A wide set of cache and
chip-revision what-ifs was simulated and kept apart from the steps ("What-ifs" in PERF.md). A perceptual colour LUT
(0.2919 s, 3.43 fps) and a 2x2 ordered dither (0.3075 s, 3.25 fps) were measured on silicon and rejected on the
monitor. Bitstreams must meet a gate before they ship: STA >= +1.0 ns and a stress pass at 26 MHz. The pin plan v2
bitstream failed it (hung at 25 MHz, 0.3044 s = 3.29 fps at 24 MHz) and was replaced by pin plan v3.

### Clock and fabric timing on silicon (2026-11)
- CPU, flash XIP and PSRAM pass 10-75 MHz on the bench (fail at 80 MHz). The designer framebuffer's CPU read path
  fails from 20 MHz where nextpnr promised 24 MHz (~20 % optimistic).
- A full-chip STA of the configured fabric against silicon gave one model for every design: fabric logic ~1.5x slower
  than typical STA, SoC logic ~0.75x. A 50 MHz framebuffer (`vga_fb50`) stopped near 31 MHz whatever the placement.
- Long relay wires in the 3.3 V / 1.2 V supplies broke the fabric configuration. With short wires the relay costs ~3 %.
- Decision: stay at 25 MHz, register the CPU_IF read data in own designs, use half-rate fabric logic for anything
  faster. The store-only half-rate framebuffer `fb444h` for a 50.35 MHz CPU clock is built but not yet run on a board
  ([BOARD.md](BOARD.md) "Flash and boot").
- Fabric SRAM contents survive reconfiguration and the fabric interrupt lines work on silicon
  ([fabric_renderer_study.md](../platform/greyhound/doom/docs/fabric_renderer_study.md)).

### Board findings and fixes (2026-11 .. 2026-12)
- **Bitstream load:** the fabric config FSM leaves busy only on the end-of-bitstream word, so one extra word on the
  config bus hangs the load. `FB_CFG_RETRY` resyncs, checks a hash and retries. On silicon it recovered a bad flash
  read at boot ([Doom README](../platform/greyhound/doom/README.md) "Troubleshooting").
- **Unused pads:** unused FABulous IOs keep a T mux that follows user logic, and the chip passes the fabric OE to the
  pads ungated. Since 2026-12 the flow ties every unused pad high-Z in the routed fasm and fails a build that does not.
- **Loops through unused blocks:** free RegFiles and MULADDs close combinational loops through the default mux inputs.
  On IHP they oscillate in SPICE and reach (ignored) inputs of used LUTs, and the same loops flipped flip-flops on the
  gf180 chip (below). Since 2026-12 the flow registers their outputs. Both fixes: [BUILD.md](BUILD.md) section 5.
- The UART TX pad does not work on the die tested, so the console is drawn on screen.

### Wolfenstein 3D (2026-11)
Wolf4SDL was ported in the emulator first, then optimised in 16 steps from 0.466 s/frame (2.14 fps) to 0.046 s/frame
(21.95 fps, emulator, demo tic wait off): ray caster and hot data in SRAM, rays only for shown columns, the view
composed at framebuffer size in SRAM strips. **Silicon: 0.0681 s/frame (14.68 fps), then 0.0480 s/frame (20.85 fps)
with the demo tic wait off.** Then digitised sound effects over I2S, pad input, hardware-palette designs and code in the
fabric code window. Data: [Wolf3D PERF.md](../platform/greyhound/wolf3d/perf/PERF.md).

### Pad, settings, menus and two-game flash (2026-11)
A USB SNES pad reaches the SoC UART through a second Pico ([pad_bridge](../platform/greyhound/pad_bridge/README.md),
protocol `common/PAD_UART.md`). A settings record in the last flash sector keeps the volume. A FABulous boot menu,
Freedoom map subsets, Quit as a restart into the menu, and a combined image (`make combo`, hold Start at reset for the
other game, 8 MB or 16 MB flash) followed. The menu core became shared by all chips (`common/menu/`).

## HeiChips 2025 (FazyRV ExoTiny, IHP SG13G2)
Simulation only, the chip is not brought up yet ([README](../platform/heichips/README.md)).
2026-11: an rvsim timing mode for the bit-serial ExoTiny SoC (exact against the RTL on 4 kernels) and a Verilator
harness of the taped-out RTL with a per-frame hash and cycle check against rvsim. The Doom board layer drives the LCD
over the SoC SPI master and replaces multiplies and divides by quarter-square and row tables. The M4 fabric design adds
a CCX multiply unit and a tic counter (full-chip sim PASS). 2026-12: a shift-subtract `FixedDiv` for cores without
divide. Emulator, current build: soft multiply 1.148 s/frame (0.87 fps) at 25 MHz, `EXO_CCX=1` (fabric multiply)
1.014 s/frame (0.99 fps) at 25 MHz and 0.523 s/frame (1.91 fps) at 50 MHz.

## DI-OWAS (NEORV32, octal PSRAM)
2026-11: Doom and Wolf3D platform layers, an SPI-flash game menu with a flash writer and image builder, and an
engine series of feature switches (O(n) texture mapping, paired low-detail drawers, placement hooks). Emulator
(owsim, not in this repository): Doom `DOOM_OPT=1` 0.94 -> 0.35 s/frame (1.06 -> 2.86 fps), Wolf3D `WOLF_OPT=1`
0.567 -> 0.200 s/frame (1.76 -> 5.00 fps), frame CRCs unchanged (`platform/di-owas/{doom,wolf3d}/Makefile`).
2026-12: byte-identity gate for the DI-OWAS images ([BUILD.md](BUILD.md) section 8).

## gf180mcu FABulous FPGA (wafer.space run 1)
Doom on a small RISC-V soft core in the fabric: an RV32I + Zmmul nibble-serial core, a 2 KB I-cache, QSPI flash +
PSRAM on a Pmod, an ILI9341 LCD. Firmware, clocks and every test: [platform/gf180/README.md](../platform/gf180/README.md).

| Date | Milestone | Result |
|---|---|---|
| 2026-12 | Doom = the HeiChips build with this SoC's LCD palette port. Hot functions placed at I-cache residues | I-cache misses -57 % (sim) |
| 2026-12 | Fabric flow in the repository, every package rebuilt byte for byte from RTL, own timing model of the fabric from the tapeout files | `bitstreams/gf180/` |
| 2026-12 | **Loader:** the upstream bring-up loader toggled CS per 32-bit word. The board's config flash shares those wires and took the first byte after each CS edge as a command, so some words were stored with extra 1 bits. Fix: one CS window for the whole file | [rf_test](../platform/gf180/rf_test/README.md) |
| 2026-12 | **Loops:** unused RegFiles and multipliers oscillate and flip register bits of the design. Fix: register their outputs in the routed fasm, gate on loops | [osc_test](../platform/gf180/osc_test/README.md) shows the RegFile loop ringing, [loopsw_test](../platform/gf180/loopsw_test/README.md): a running loop slows logic in its row by ~1.8 % |
| 2026-12 | Upstream `st7735_bounce` rerun with both fixes | PASS to 7.20 MHz, not 5 MHz ([bounce](../platform/gf180/bounce/README.md)) |
| 2026-12 | First LCD picture, Doom's LCD block driven from the fabric, partial reconfiguration | [lcd_test](../platform/gf180/lcd_test/README.md), [lcd_rtl](../platform/gf180/lcd_rtl/README.md) (model 1-2.5 % optimistic), [pr_test](../platform/gf180/pr_test/README.md) PASS |
| 2026-12 | **Clock ripple:** the user clock ripples tile to tile, ~2.9 ns per tile, ~32 ns bottom to top. The placer now sees it | [skew_test](../platform/gf180/skew_test/README.md), [skew2_test](../platform/gf180/skew2_test/README.md) |
| 2026-12 | **Retention:** loading a different bitstream writes into the RegFiles and GF_SRAMs during the load. Tying their write enables off does not help | [retention_test](../platform/gf180/retention_test/README.md) |
| 2026-12 | Fabric timing model vs silicon: the model has no arcs on the GF_SRAM pins, and two SRAM paths limited earlier Doom builds to ~4.5 MHz on chip 1, below the 5.0 MHz PSRAM floor. I-cache decode cycle, SRAM setup arcs in the placer, sign-off margin x1.03 on every path class (rule: the model must never be optimistic) | `doom_dec-1dee29ee` ([SOURCE.txt](../bitstreams/gf180/doom_dec-1dee29ee/SOURCE.txt)) |
| 2026-12 | Doom fps levers, 2x pixel doubling to fill the LCD, full-screen pictures, view detail options | 11.16 Mclk/frame = 2.14 s/frame (0.467 fps) at 5.21 MHz (sim) |
| 2026-12 | **Chip 1** with `doom_dec-1dee29ee` at 125/24 = 5.21 MHz (125/22 and 125/23 fail) | **silicon ~2.5 s/frame = 0.400 fps** |
| 2026-12 | **Second die**: fails 125/24 and runs 125/25 = 5.00 MHz, with `doom_dec` and with a variant whose free RegFile write enables are tied off (same placement and routing, 900 s soak) | **silicon 2.44 s/frame = 0.410 fps** |

Decision: Doom runs at 125/24 by default and at 125/25 on a die that fails 125/24. The model has no die-to-die margin,
and 125/25 is the last step above the PSRAM floor ([platform/gf180/README.md](../platform/gf180/README.md)).
