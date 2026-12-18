# Doom on Greyhound — performance log

One row per optimisation step, always measured the same way. Large files (images, videos, raw
profiles) per step are not published. Commit hashes in this log (tree, rvsim, image recipes) refer to the
unpublished development tree the port started in.

Data: `steps.json`, `cpu_split.json`, `psram.json`, `cpu_cause.json`, `whatif.json` here. Per step: append a row to
`steps.json` (+ its subsystem rows to `cpu_split.json`) and commit.

## How to measure
- **Silicon fps**: board running the step's image, a 30 s camera video of the screen that counts screen updates
  (scene-dependent ±10%, take 2 runs); later steps: a logic analyser on the FRAME_MARK strobe.
- **Emulator**: `make emu EMU_MS=600000` (I_FinishUpdate interval) and `make profile`
  (cycles per subsystem over 300-900 s emulated = demo gameplay, split by cause: fetch,
  XIP miss, PSRAM, SRAM, ...; `--cause xip_miss` lists the top functions for one cause).
  Since 2026-11-13 rvsim uses the RTL bus timing (see "Memory system" below): v1 = 1.87 s/frame
  vs silicon 1.88-2.13, no fudge factor. Before that it charged a fitted 335 cycles per PSRAM
  access and ran 2.6x slow (5.23 s/frame).
- **CPU vs FPGA**: CPU = share of frame cycles per subsystem (`make profile`); FPGA = what the
  fabric design does + its resources (`*_log.txt` of the design build).

## Steps

| Step | Commit | Silicon s/frame (fps) | rvsim s/frame | FPGA does | FPGA resources | CPU feeding FPGA |
|---|---|---|---|---|---|---|
| v1 baseline | image f03e957 | 1.88-2.13 (0.47-0.50) | 1.87 | framebuffer 160x120x8, VGA scanout, 4x4 scale, dither | 330/784 LC, 7/7 SRAM, 4/4 CPU_IF, 0/7 MULADD | 2.9% |
| 1 PSRAM QPI | 4dc7a5b | 1.00-1.07 (0.93-1.00) | 1.11 | unchanged | unchanged | 2.3% |

Step 1 = **1.94x** vs v1 on silicon (rvsim 1.68x). Silicon takes are 30 s each at a random demo moment (±10%).

### v1 baseline — CPU cycle split (rvsim, gameplay)

| Subsystem | CPU share | fetch | XIP miss | PSRAM |
|---|---|---|---|---|
| game logic | 28.7% | 1.1 | 14.4 | 13.1 |
| 3D render: walls/sprites (columns; R_DrawColumn 22.6%) | 26.5% | 1.9 | 3.2 | 21.3 |
| 3D render: BSP/segs/setup (R_StoreWallRange 14.9%) | 20.9% | 0.7 | 8.7 | 11.4 |
| 3D render: floors/ceilings (spans; R_DrawSpan 9.6%) | 11.6% | 1.0 | 1.2 | 9.4 |
| zone/WAD/libc memory | 4.2% | 0.3 | 0.7 | 3.2 |
| other | 3.5% | 0.6 | 2.0 | 0.8 |
| video out (CPU -> FPGA framebuffer) | 2.9% | 0.5 | 0.0 | 2.3 |
| 2D draw: status bar/HUD | 1.8% | 0.1 | 0.4 | 1.3 |
| **all** | 100% | **6.2** | **30.6** | **62.7** |

Cause columns = % of all cycles (SRAM 0.4%, mul/div 0.1% not shown). Setup: 25.0 MHz,
rv32ima_zicsr -O2 -flto, PSRAM SPI mode, Doom 320x200 rendered, 160x100 shown.
Old model (2026-11-13 morning, PSRAM 335-cycle fudge): columns 33.3%, logic 22.0%, spans 21.8%,
BSP 11.2%, memory 5.0%, video 3.0%, 2D 2.3%, other 1.6%; "~92% PSRAM, ~7% XIP" — superseded.

### Step 1 (PSRAM QPI) — CPU cycle split (rvsim, gameplay)

| Subsystem | CPU share | fetch | XIP miss | PSRAM |
|---|---|---|---|---|
| game logic | 33.8% | 1.8 | 23.7 | 8.0 |
| 3D render: walls/sprites (columns) | 23.5% | 3.3 | 5.9 | 14.2 |
| 3D render: BSP/segs/setup | 22.3% | 1.2 | 14.3 | 6.7 |
| 3D render: floors/ceilings (spans) | 9.2% | 1.6 | 2.1 | 5.6 |
| other | 4.8% | 1.0 | 3.2 | 0.6 |
| zone/WAD/libc memory | 2.6% | 0.4 | 0.6 | 1.6 |
| video out (CPU -> FPGA framebuffer) | 2.3% | 0.8 | 0.0 | 1.4 |
| 2D draw: status bar/HUD | 1.5% | 0.2 | 0.5 | 0.8 |
| **all** | 100% | **10.2** | **50.3** | **38.7** |

XIP flash cache misses are now the largest cost (half of all cycles).

## Memory system (RTL bus trace + silicon, 2026-11-13)

Measured with a memory benchmark firmware (asm loops with fixed XIP cache placement, not in this repository) in
the SoC RTL sim (the testbench bus monitor prints fetches/flash fills/PSRAM transfers per test), and reproduced by
rvsim.
- **One bus transaction at a time.** Core instruction and data ports share one obi_mux with
  NumMaxTrans=1: every instruction fetch is a separate 2-cycle transaction (grant, response),
  even on an XIP cache hit, and a data access blocks fetching until it returns. Floor: 2 cycles
  per instruction.
- **XIP cache: 8 lines x 32 B direct-mapped (256 B)**, miss = 158 cycles (156 + the 2-cycle hit).
- **Prefetch past taken jumps.** The CV32E40X prefetcher fetches pc+4 before a taken
  branch/jump resolves; OBI can't cancel it. If pc+4 is the next 32-B line and aliases a
  loop line, every iteration takes 2 misses.
- **PSRAM cost = transfer time only**: cycles = 2 x sck + 5 (grant -> rvalid).

| Mode | word read | word write | byte read | byte write |
|---|---|---|---|---|
| SPI  | 133 | 133 | 85 | 85 |
| QSPI | 61 | 49 | 49 | 37 |
| QPI  | 49 | 37 | 37 | 25 |

**Resolved: psram_test's "fixed ~340 cycles/access" was 2 XIP misses per loop iteration**
(its loops jump back across a line whose fall-through aliases the loop head), not PSRAM.
rvsim with the model above reproduces the silicon psram_test numbers exactly (SPI W469/R473,
QSPI 385/401, QPI 373/389; 75% of those cycles are XIP misses).

## Clock (silicon sweep, 2026-11-13)

`psram_test` `make clk` + `make clock-sweep` (raw log not published).
- **CPU + flash XIP + PSRAM (SPI/QSPI/QPI): pass at every point 10-75 MHz, fail at 80 MHz** (5 MHz steps;
  signoff target 50 MHz, STA typ 55). Rough Fmax 75 MHz incl. flash/PSRAM IO and the Pico clock edge, one die at
  room temperature, psram_test coverage (no divide): plan 50 MHz (2x now), 60 MHz plausible.
  All memory costs are in cycles (sck = clk/2), so Doom speeds up ~linearly with the clock.
- Silicon cycles to wfi 163.58 M at every clock vs rvsim 163.49 M (0.06%): the clock is exact and rvsim is
  cycle-accurate for this program.
- **Fabric CPU read path of the designer's vga_framebuffer_periph: pass <= 19 MHz, fail >= 20 MHz** (SRAM ->
  7:1 mux -> CPU_IF -> SoC -> CPU, unregistered). nextpnr said 24 MHz: ~20% optimistic. Doom only writes the
  framebuffer (write path + internal VGA path), so it works at 25 MHz. Our own fabric designs: register the
  CPU_IF read data (+1 cycle per read) and test writes at speed.
- VGA needs a 25.175 MHz pixel clock: above 25 MHz the framebuffer design needs a /2 pixel enable (or the LCD).

### vga_fb50 on silicon (2026-11-13 evening, relay installed)

psram_test clock image with vga_fb50: bitstream load ok at 10-50 MHz; fabric 28 KB read-back
**pass at 10 and 25 MHz, fail at 30-50 MHz** (designer design: pass <= 19 MHz). So the 2-clock
structure helps but some path still limits it below 30 MHz; no real FPGA timing model exists yet
(nextpnr runs with `-o corner=` empty and no delay data). Step 2 (Doom at 50 MHz) NOT achieved.
**Caveat: all of this was measured with the USB relay wired into J4/J5.** With that wiring even the
step-1 image (worked in the morning with caps) consistently stalled in the bitstream load, also after
a full USB power cycle; with the jumper caps back it loaded and ran at once. The relay wiring (long
wires + contacts in the 3V3/1V2 supply) breaks the fabric configuration, so the vga_fb50 30-50 MHz
failures and the "unbootable after reset" episodes must be re-measured with caps (or fixed wiring).
The CPU-side sweep (10-75 MHz) was done with caps and stands.
Re-measured with SHORT relay wires (18:50): bitstream loads fine; vga_fb50 read-back **pass 25-30 MHz,
fail 35-55 MHz**; CPU side pass up to 70 MHz, fail 75 (3/3) vs 75/80 with caps, so the relay wiring costs
~5 MHz. vga_fb50 is far from 50 MHz for design/timing reasons: next = real FABulous timing model.

### Fabric timing vs silicon (2026-11-13 night)

Full-chip OpenSTA of the configured fabric (SoC + eFPGA + 160 tile netlists/SPEF, bitstream as constants, typ;
raw data not published) against silicon:
- **Fabric logic is ~1.5x slower than typ STA, SoC logic ~0.75x** (CPU 70-75 MHz vs typ 55). This one model fits
  the designer fb (18/19 MHz relay), vga_fb50 (28.6/33.3) and its timing-driven re-placement (30/35).
- vga_fb50 wall ~31 MHz, independent of placement; bitstream load is fine at 50 MHz (load/run clock-switch test);
  writes already fail at 33.3 MHz.
- Wiring: caps pass 31 / fail 32, relay pass 30 / fail 31 -> relay costs ~3%; kept.
- 50 MHz needs fabric paths <= ~13 ns typ for one clock: plan = half-rate fabric logic (2-clock enable).

## Optimisation plan (ranked, 2026-11-13)

rvsim estimates from the calibrated model (v1 = 1.87 s/frame). "measured" = built and run in rvsim.

| # | Step | rvsim s/frame | Effort / risk | Notes |
|---|---|---|---|---|
| 1 | PSRAM in QPI mode — **DONE**, silicon 1.03 s | **1.11** (measured, 1.68x) | tiny / low | `PSRAM_MODE ?= QPI` (i_main); start.S already resets the chip to SPI before .data. psram_test QPI passed on silicon. |
| 2 | Render only the displayed pixels: low detail (160 columns) + even rows only | **0.76** (measured prototype on top of 1) | small-moderate / low | Display is 160x100 (2x2 subsample) so 3 of 4 rendered pixels are thrown away today. Needs low-detail fuzz/translated column variants. |
| 3 | Hot small functions in SRAM (~5 KB: column/span drawers, sight/BSP helpers, mulsi3/udivsi3) | ~0.62 (est.) | moderate / low | ~20% of cycles after step 1 are XIP misses in functions < 800 B. Needs rvsim SRAM fetch + .sram_text copy in start.S. |
| 4 | Compressed + Zba/Zbb/Zbs code (rv32imac_zba_zbb_zbs) | -15..30% of fetch+miss (est.) | small / medium | Two instructions per fetch, ~25% smaller code. rvsim needs C/Zb decode first. |
| 5 | Profile-ordered code layout, hot loops kept off aliasing lines | -5..10% (est.) | moderate / low | 256 B direct-mapped cache; fall-through prefetch aliasing (as in psram_test). |
| 6 | Render straight into the fabric framebuffer (drop PSRAM screens[0] + I_FinishUpdate) | -10..15% after 2 (est.) | big / medium | Needs fabric CPU_IF timing on silicon (memory benchmark "B" tests). |
| 7 | Hot data to SRAM | to measure | moderate / low | Needs a PSRAM data-address histogram in rvsim first. |
| 8 | FixedDiv without __divdi3 | -2% | small / low | 64-bit divide in libgcc. |
| 9 | Zero-copy WAD lumps | likely no gain | moderate / medium | Flash data reads share the 256 B cache with code. Frees zone RAM only. |
| 10 | Renderer on the FPGA | not viable now | big / high | All 7 fabric SRAMs hold the framebuffer, and the fabric can't read PSRAM/flash for textures. |

Measured, no gain (2026-11-13, rvsim, step-1 config 25 MHz QPI, 600 s emulated):
- **-Os instead of -O2**: text 244 -> 215 KB (-12%), but 1.142 vs 1.126 s/frame (**1.4% slower**): XIP misses
  -1.7%, instructions +3.5%. The 256 B XIP cache is far smaller than either hot set; size alone doesn't help,
  only placement (hot code in SRAM, layout) or denser encoding (C) would. Builds not published.
- Stack low-water: 1.8 KB of the 8 KB internal SRAM (+256 B palette_map) -> ~5.5 KB SRAM free for hot code/data.

## Code in the fabric SRAM region (analysis, 2026-11-14)

The CPU may execute from the fabric region: PMA `0x5000_0000`, 16 MB, `main=1` (not cacheable, no atomics),
same bus as SRAM/flash. Every fetch goes through CPU_IF to the fabric design, which drives GNT/RVALID itself.
Nothing to change on the SoC side; the work is all in the fabric design and the loader.

**Space:** the framebuffer needs 5 of the 7 SRAM blocks at 160x120 (4 at 160x100), so a framebuffer fork could
expose 8 KB (12 KB letterbox) as CPU-readable code memory. Code is lost on every reconfiguration: the CPU copies
it from flash after the bitstream loads, then `fence.i`.

**Fetch cost:** internal SRAM and XIP hits = 2 cycles, XIP miss = 158. A fabric fetch costs the design's read
latency: a registered read path ~4 cycles, a half-rate design ~8, more with VGA-scanout arbitration on the
same block (~10-15). The designer framebuffer's read path fails above 19 MHz, so it needs a registered read port.

**Estimate** (baseline profile, 600 s; greedy by XIP-miss cycles per byte after the internal-SRAM pick;
ignores the XIP-cache relief for the remaining code):

| Region | Size | Cycles saved |
|---|---|---|
| internal SRAM (hot code pick) | ~3 KB | ~17% |
| + fabric SRAM, 4 / 8 / 15 cycles per fetch | 8 KB | +16 / +13 / +9% |
| + fabric SRAM, 4 / 8 / 15 cycles per fetch | 12 KB | +20 / +16 / +11% |

**Costs and risks:** a framebuffer fork with a CPU read port (LCs on top of 330-538 of 784); fabric timing
judged on silicon only; competes with the LCD route and the fabric renderer for SRAM blocks and LCs; the fetch
latency should first be measured in the SoC RTL sim. Order: after hot code in internal SRAM and reduced-pixel
rendering, because both change the hot set.

## Cumulative ladder r0-r5 (the micro-architecture study's L1, rvsim + silicon, 25 MHz)

Source: perf/b-march/L1/ladder.md. As built = pad 0 incl. F3 flash layout (main value); pad-sweep mean = 8 pads, layout noise, excludes the F3 layout for r3-r5. r0 is the base of this ladder on the current calibrated emulator (step 1's old 1.11/1.126 came from the pre-calibration fetch model; kept as history, not overwritten). Trees: r4 e8eabe5, r5 62c4bfb, r0-r3 = 62c4bfb + make knobs.

| Rung | Tree | As built s/frame (fps) | Pad mean s/frame (fps) [min-max] | CPU feeding FPGA |
|---|---|---|---|---|
| r0 ladder base | 62c4bfb + knobs | 1.044 (0.96) | 1.046 (0.96) [1.034-1.063] | 3.0% |
| r1 reduced pixels | 62c4bfb + knobs | 0.763 (1.31) | 0.763 (1.31) [0.748-0.773] | 4.2% |
| r2 rv32im libs | 62c4bfb + knobs | 0.724 (1.38) | 0.725 (1.38) [0.716-0.741] | 4.3% |
| r3 SRAM code + layout | 62c4bfb + knobs | 0.510 (1.96) | 0.542 (1.85) [0.534-0.549] | 6.2% |
| r4 c2 ISA | e8eabe5 | 0.438 (2.28) | 0.468 (2.14) [0.456-0.476] | 6.3% |
| r5 hot data in SRAM | 62c4bfb | 0.374 (2.67) | 0.408 (2.45) [0.397-0.421] | 7.2% |

Silicon (2026-11-16): isa_test + isa_test_fencei pass on silicon at 25.0 MHz (C/Zcb/Zcmp/Zba/Zbb/Zbs + fence.i): this ISA rung is valid on silicon. Silicon r0-r4 (board, 2026-11-16; LA on the frame strobe, J13.1; 620 s from boot, last half; PWM 25.000 MHz). Images: FRAME_MARK=1, vga_fb_mark design, pad 0; r3/r4 re-picked code-only, SRAM_DATA=0). rvsim = 600 s on the SAME image (differs slightly from the "as built" column above).

| Rung | Image sha | Silicon s/frame (fps) | rvsim same image s/frame (fps) | Silicon vs rvsim |
|---|---|---|---|---|
| r0 ladder base | 6c407568 | 1.0565 (0.95) | 1.040 (0.96) | +1.6% |
| r1 reduced pixels | 36453fcd | 0.7503 (1.33) | 0.758 (1.32) | -1.0% |
| r2 rv32im libs | 5e7205da | 0.7331 (1.36) | 0.722 (1.39) | +1.5% |
| r3 SRAM code + layout | f9eebbd0 | 0.5098 (1.96) | 0.503 (1.99) | +1.4% |
| r4 c2 ISA | 3ca9dd9e | 0.4407 (2.27) | 0.436 (2.29) | +1.1% |
| r5 hot data in SRAM | (see below) | 0.3903 (2.56) | 0.371 (2.70) | +5.2% |

rvsim tracks silicon within 1-1.6% for r0-r4 (r1 is 1% fast on silicon); the gap opens to 5.2% at r5.
**r5 on silicon: 0.390 s/frame = 2.56 fps** (silicon: LA on the frame strobe, fresh boot, 620 s, last half = 786 frames, PWM 25.000 MHz (rvsim assumes 25.175, -0.7% of the gap), image vga_fb_mark-2fc5726 (= F4 default + FRAME_MARK); all intervals except 3 load gaps 0.378 s = 2.65 fps; scene-dependent takes 0.360-0.439 s; rvsim 0.371 -> silicon +5.2% slower. An earlier 60 s take of 0.370 s was a scene coincidence.)
Also on silicon (indicative, no step row): Doom with vga_fb_mark at 17.857 MHz (old image), logic analyzer, 0.4713 s/frame = 2.12 fps (the tic timer assumes 25.175 MHz); SRAM retention across fabric reconfiguration passes at 10, 15 and 20 MHz. The 25 MHz Doom number and the r5 silicon row follow from the bench.

Per-rung subsystem and cause splits are in cpu_split.json / cpu_cause.json. 'exec' in the micro-architecture study's cause table is shown as mul/div.

## What-ifs (simulation only, not built or not merged)

Kept apart from the steps; data in `whatif.json` (group, config, s_frame, fps, base, delta_pct, source, tree_sha, note; optional id, clock_mhz, lcd_s_frame, lcd_fps, chart). Compare within a group only: baselines differ. Fabric D$/RAM rows need the fb-less LCD; `+LCD` adds its 15-20 ms CPU feed. `id` = the ISA study's config name.

| Group | Configuration | s/frame (fps) | +LCD s/frame (fps) | Baseline | Δ | Tree |
|---|---|---|---|---|---|---|
| Fabric I-cache (code from flash through a fabric cache) | 4 KB, 32 B lines, direct-mapped, hit 3 | 0.355 (2.82) |  | 0.472 | -24.8% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 8 KB, 32 B lines, direct-mapped, hit 3 | 0.340 (2.94) |  | 0.472 | -28.0% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 16 KB, 32 B lines, direct-mapped, hit 3 | 0.332 (3.01) |  | 0.472 | -29.7% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 8 KB, 2-way | 0.336 (2.98) |  | 0.472 | -28.8% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 8 KB, 16 B lines | 0.339 (2.95) |  | 0.472 | -28.2% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 8 KB, 64 B lines | 0.345 (2.90) |  | 0.472 | -26.9% | 8c117e6+428b252 |
| Fabric I-cache (code from flash through a fabric cache) | 8 KB, hit 2 clocks | 0.325 (3.08) |  | 0.472 | -31.1% | 8c117e6+428b252 |
| Chip revision 2: XIP flash cache lines (-L) | 16 XIP lines | 0.411 (2.43) |  | 0.472 | -12.9% | 8c117e6+428b252 |
| Chip revision 2: XIP flash cache lines (-L) | 32 XIP lines | 0.399 (2.51) |  | 0.472 | -15.5% | 8c117e6+428b252 |
| Chip revision 2: XIP flash cache lines (-L) | 16 XIP lines + 8 KB fabric I-cache | 0.339 (2.95) |  | 0.472 | -28.2% | 8c117e6+428b252 |
| Chip revision 2: XIP flash cache lines (-L) | 16 XIP lines + 16 KB fabric I-cache | 0.331 (3.02) |  | 0.472 | -29.9% | 8c117e6+428b252 |
| Fabric I-cache request timing (8 KB, tree e8eabe5) | H3: combinational request, hit 3 clocks | 0.335 (2.99) |  | 0.438 | -23.5% | e8eabe5 |
| Fabric I-cache request timing (8 KB, tree e8eabe5) | H4: registered request, hit 4 clocks | 0.352 (2.84) |  | 0.438 | -19.6% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | no cache (XIP 8 lines, shared bus) | 0.438 (2.28) |  | 0.438 | +0.0% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | parallel I/D ports | 0.411 (2.43) |  | 0.438 | -6.2% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$, shared bus | 0.320 (3.12) |  | 0.438 | -26.9% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$, parallel ports | 0.301 (3.32) |  | 0.438 | -31.3% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB D$ write-through, shared bus | 0.283 (3.53) |  | 0.438 | -35.4% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$ + 8 KB D$ wt, shared bus | 0.183 (5.46) |  | 0.438 | -58.2% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$ + 8 KB D$ wt, parallel ports | 0.164 (6.10) |  | 0.438 | -62.6% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$ + 8 KB D$ write-back, parallel ports | 0.238 (4.20) |  | 0.438 | -45.7% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 16 KB I$ + 16 KB D$ wt, parallel ports | 0.150 (6.67) |  | 0.438 | -65.8% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 16 KB I$ + D$ wt, parallel, 16 B D lines | 0.139 (7.19) |  | 0.438 | -68.3% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 16 KB I$ + D$ wt, parallel, 16 B lines, early restart | 0.114 (8.77) |  | 0.438 | -74.0% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | no cache (XIP 8 lines, shared bus) @ 50 MHz | 0.220 (4.55) |  | 0.438 | -49.8% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | no cache (XIP 8 lines, shared bus) @ 75 MHz | 0.146 (6.85) |  | 0.438 | -66.7% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$ + 8 KB D$ wt, parallel ports @ 50 MHz | 0.084 (11.90) |  | 0.438 | -80.8% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 8 KB I$ + 8 KB D$ wt, parallel ports @ 75 MHz | 0.055 (18.18) |  | 0.438 | -87.4% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 16 KB I$ + D$ wt, parallel, 16 B D lines @ 50 MHz | 0.069 (14.49) |  | 0.438 | -84.2% | e8eabe5 |
| Chip revision: hard caches / ports / clock (tree e8eabe5) | 16 KB I$ + D$ wt, parallel, 16 B D lines @ 75 MHz | 0.047 (21.28) |  | 0.438 | -89.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | fabric RAM 16 KB (hot data picked) | 0.272 (3.68) | 0.287-0.292 (3.42-3.48) | 0.352 | -22.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | fabric RAM 20 KB (hot data picked) | 0.270 (3.70) | 0.285-0.290 (3.45-3.51) | 0.352 | -23.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | fabric RAM 16 KB (hot data picked), I$ hit 3 clk | 0.258 (3.88) | 0.273-0.278 (3.60-3.66) | 0.352 | -26.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | fabric RAM 20 KB (hot data picked), I$ hit 3 clk | 0.254 (3.94) | 0.269-0.274 (3.65-3.72) | 0.352 | -27.8% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | fabric RAM 16 KB + 8 KB D$ 2-way | 0.206 (4.85) | 0.221-0.226 (4.42-4.52) | 0.352 | -41.5% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | I$ miss fill 95 clk only | 0.345 (2.90) |  | 0.352 | -2.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | I$ miss fill 162 clk, early restart only | 0.344 (2.91) |  | 0.352 | -2.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | I$ miss fill 95 clk, early restart only | 0.341 (2.93) |  | 0.352 | -3.1% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk | 0.227 (4.41) | 0.242-0.247 (4.05-4.13) | 0.352 | -35.5% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk, early restart | 0.190 (5.26) | 0.205-0.210 (4.76-4.88) | 0.352 | -46.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk | 0.183 (5.46) | 0.198-0.203 (4.93-5.05) | 0.352 | -48.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk, early restart | 0.162 (6.17) | 0.177-0.182 (5.49-5.65) | 0.352 | -54.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-through 1-buf, Pmod fill 162 clk | 0.228 (4.39) | 0.243-0.248 (4.03-4.12) | 0.352 | -35.2% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk | 0.214 (4.67) | 0.229-0.234 (4.27-4.37) | 0.352 | -39.2% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk, early restart | 0.182 (5.49) | 0.197-0.202 (4.95-5.08) | 0.352 | -48.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk | 0.176 (5.68) | 0.191-0.196 (5.10-5.24) | 0.352 | -50.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk, early restart | 0.156 (6.41) | 0.171-0.176 (5.68-5.85) | 0.352 | -55.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ 2-way, write-through 1-buf, Pmod fill 162 clk | 0.216 (4.63) | 0.231-0.236 (4.24-4.33) | 0.352 | -38.6% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk | 0.215 (4.65) | 0.230-0.235 (4.26-4.35) | 0.352 | -38.9% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk, early restart | 0.182 (5.49) | 0.197-0.202 (4.95-5.08) | 0.352 | -48.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk | 0.177 (5.65) | 0.192-0.197 (5.08-5.21) | 0.352 | -49.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk, early restart | 0.157 (6.37) | 0.172-0.177 (5.65-5.81) | 0.352 | -55.4% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ direct-mapped, write-through 1-buf, Pmod fill 162 clk | 0.218 (4.59) | 0.233-0.238 (4.20-4.29) | 0.352 | -38.1% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk | 0.206 (4.85) | 0.221-0.226 (4.42-4.52) | 0.352 | -41.5% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk, early restart | 0.176 (5.68) | 0.191-0.196 (5.10-5.24) | 0.352 | -50.0% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk | 0.171 (5.85) | 0.186-0.191 (5.24-5.38) | 0.352 | -51.4% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk, early restart | 0.152 (6.58) | 0.167-0.172 (5.81-5.99) | 0.352 | -56.8% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 1-buf, Pmod fill 162 clk | 0.209 (4.78) | 0.224-0.229 (4.37-4.46) | 0.352 | -40.6% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk | 0.208 (4.81) | 0.223-0.228 (4.39-4.48) | 0.352 | -40.9% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ direct-mapped, write-through 4-buf, Pmod fill 162 clk, early restart | 0.177 (5.65) | 0.192-0.197 (5.08-5.21) | 0.352 | -49.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk | 0.173 (5.78) | 0.188-0.193 (5.18-5.32) | 0.352 | -50.9% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ direct-mapped, write-through 4-buf, Pmod fill 95 clk, early restart | 0.153 (6.54) | 0.168-0.173 (5.78-5.95) | 0.352 | -56.5% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ direct-mapped, write-through 1-buf, Pmod fill 162 clk | 0.211 (4.74) | 0.226-0.231 (4.33-4.42) | 0.352 | -40.1% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk | 0.203 (4.93) | 0.218-0.223 (4.48-4.59) | 0.352 | -42.3% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk, early restart | 0.173 (5.78) | 0.188-0.193 (5.18-5.32) | 0.352 | -50.9% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk | 0.170 (5.88) | 0.185-0.190 (5.26-5.41) | 0.352 | -51.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk, early restart | 0.151 (6.62) | 0.166-0.171 (5.85-6.02) | 0.352 | -57.1% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 20 KB D$ 2-way, write-through 1-buf, Pmod fill 162 clk | 0.206 (4.85) | 0.221-0.226 (4.42-4.52) | 0.352 | -41.5% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-back (write-allocate) 4-buf, Pmod fill 162 clk | 0.320 (3.12) | 0.335-0.340 (2.94-2.99) | 0.352 | -9.1% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-back (write-allocate) 4-buf, Pmod fill 162 clk | 0.230 (4.35) | 0.245-0.250 (4.00-4.08) | 0.352 | -34.7% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 8 KB D$ direct-mapped, write-back (no write-allocate) 4-buf, Pmod fill 162 clk | 0.233 (4.29) | 0.248-0.253 (3.95-4.03) | 0.352 | -33.8% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-back (no write-allocate) 4-buf, Pmod fill 162 clk | 0.212 (4.72) | 0.227-0.232 (4.31-4.41) | 0.352 | -39.8% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 162 clk, I$ hit 3 clk | 0.187 (5.35) | 0.202-0.207 (4.83-4.95) | 0.352 | -46.9% | e8eabe5 |
| Fabric D$ / fabric RAM, current chip (tree e8eabe5, base f8 hit 4) | 16 KB D$ 2-way, write-through 4-buf, Pmod fill 95 clk, early restart, I$ hit 3 clk | 0.134 (7.46) | 0.149-0.154 (6.49-6.71) | 0.352 | -61.9% | e8eabe5 |
| Fabric I$ + D$ on the F4 tree (tree 82921a1, base 0.374) | I$ 8 KB hit 4 clk, no D$ | 0.299 (3.34) |  | 0.374 | -20.1% | 82921a1 |
| Fabric I$ + D$ on the F4 tree (tree 82921a1, base 0.374) | 8 KB D$ 2-way, write-through 2-buf, Pmod fill 162 clk | 0.205 (4.88) | 0.220-0.225 (4.44-4.55) | 0.374 | -45.2% | 82921a1 |
| Fabric I$ + D$ on the F4 tree (tree 82921a1, base 0.374) | 8 KB D$ 2-way, write-through 2-buf, Pmod fill 162 clk, early restart | 0.176 (5.68) | 0.191-0.196 (5.10-5.24) | 0.374 | -52.9% | 82921a1 |
| Fabric I$ + D$ on the F4 tree (tree 82921a1, base 0.374) | 16 KB D$ 2-way, write-through 2-buf, Pmod fill 162 clk | 0.199 (5.03) | 0.214-0.219 (4.57-4.67) | 0.374 | -46.8% | 82921a1 |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | 1-entry write buffer | 0.216 (4.63) |  | 0.214 | +0.9% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | 2-entry write buffer (current reference) | 0.214 (4.67) |  | 0.214 | +0.0% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | 4, 8 or 16 entries | 0.214 (4.67) |  | 0.214 | +0.0% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | 2 entries + write combining | 0.211 (4.74) |  | 0.214 | -1.4% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | 8 entries + write combining | 0.210 (4.76) |  | 0.214 | -1.9% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | writes free (upper bound) | 0.207 (4.83) |  | 0.214 | -3.3% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | early restart (45/41 clk), 2 entries | 0.180 (5.56) |  | 0.214 | -15.9% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | early restart, 2 entries + combining | 0.174 (5.75) |  | 0.214 | -18.7% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | early restart, 4 entries + combining (best) | 0.172 (5.81) |  | 0.214 | -19.6% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | early restart, 8 entries + combining | 0.173 (5.78) |  | 0.214 | -19.2% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| D$ write buffer, early restart and write combining (VGA compromise, DATA_STORE=fabric) | early restart, writes free (upper bound) | 0.161 (6.21) |  | 0.214 | -24.8% | rvsim 7be29c6; image e30a28ba (CODE+DATA_STORE=fabric pick, 4 KB) |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | merged F4 baseline @ 50 MHz | 0.187 (5.35) |  | 0.374 | -50.0% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | I$ 8 KB only (f8) @ 50 MHz | 0.177 (5.65) |  | 0.299 | -40.8% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | VGA compromise, code in flash (I$ 4 KB + D$ 4 KB 2-way) @ 50 MHz | 0.208 (4.81) |  | 0.225 | -7.6% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | VGA compromise, code in flash, early restart @ 50 MHz | 0.175 (5.71) |  | 0.189 | -7.4% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | DATA_STORE=fabric, 2-entry buffer (b2) @ 50 MHz | 0.193 (5.18) |  | 0.214 | -9.8% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| 50 MHz CPU clock with a half-rate fabric (vs 25.175 MHz of the same configuration) | DATA_STORE=fabric, early restart + 4 entries + combining @ 50 MHz | 0.150 (6.67) |  | 0.172 | -12.8% | rvsim 67d4243; F_CPU=50000000 + FB_VGA_FB50H |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB direct-mapped, write-through, blocking write @ 25 MHz | 0.260 (3.85) |  | 0.214 | +21.5% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB DM, 1 posted write @ 25 MHz | 0.225 (4.44) |  | 0.214 | +5.1% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB DM, blocking write + early restart @ 25 MHz | 0.226 (4.42) |  | 0.214 | +5.6% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB DM, 1 posted write + early restart @ 25 MHz | 0.188 (5.32) |  | 0.214 | -12.1% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB 2-way, 2 entries (C reference) @ 25 MHz | 0.214 (4.67) |  | 0.214 | +0.0% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 25.175 MHz, fabric as built | D$ 4 KB 2-way, 4 entries + combining + early restart @ 25 MHz | 0.172 (5.81) |  | 0.214 | -19.6% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB direct-mapped, write-through, blocking write @ 50 MHz half-rate | 0.233 (4.29) |  | 0.193 | +20.7% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB DM, 1 posted write @ 50 MHz half-rate | 0.204 (4.90) |  | 0.193 | +5.7% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB DM, blocking write + early restart @ 50 MHz half-rate | 0.205 (4.88) |  | 0.193 | +6.2% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB DM, 1 posted write + early restart @ 50 MHz half-rate | 0.171 (5.85) |  | 0.193 | -11.4% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB 2-way, 2 entries (C reference) @ 50 MHz half-rate | 0.193 (5.18) |  | 0.193 | +0.0% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, 50 MHz CPU clock, half-rate fabric | D$ 4 KB 2-way, 4 entries + combining + early restart @ 50 MHz half-rate | 0.150 (6.67) |  | 0.193 | -22.3% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB direct-mapped, write-through, blocking write @ 50 MHz full-rate (not reachable on v1) | 0.111 (9.01) |  | 0.083 | +33.7% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB DM, 1 posted write @ 50 MHz full-rate (not reachable on v1) | 0.087 (11.49) |  | 0.083 | +4.8% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB DM, blocking write + early restart @ 50 MHz full-rate (not reachable on v1) | 0.091 (10.99) |  | 0.083 | +9.6% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB DM, 1 posted write + early restart @ 50 MHz full-rate (not reachable on v1) | 0.070 (14.29) |  | 0.083 | -15.7% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB 2-way, 2 entries (C reference) @ 50 MHz full-rate (not reachable on v1) | 0.083 (12.05) |  | 0.083 | +0.0% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| D$ options that fit the LC budget, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | D$ 4 KB 2-way, 4 entries + combining + early restart @ 50 MHz full-rate (not reachable on v1) | 0.062 (16.13) |  | 0.083 | -25.3% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Code in flash, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | I$ 8 KB only (f8) @ 50 MHz full-rate (not reachable on v1) | 0.143 (6.99) |  | 0.299 | -52.2% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Code in flash, full-rate fabric @50 MHz — not reachable on v1 (upper bound only) | VGA compromise (I$ 4 KB + D$ 4 KB 2-way) + early restart @ 50 MHz full-rate (not reachable on v1) | 0.070 (14.29) |  | 0.189 | -63.0% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Contention what-ifs (25 MHz, base 0.172) | tail abort with the line dropped | 0.270 (3.70) |  | 0.172 | +57.0% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Contention what-ifs (25 MHz, base 0.172) | D$ aborts the I$ tail only | 0.179 (5.59) |  | 0.172 | +4.1% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Contention what-ifs (25 MHz, base 0.172) | 2nd Pmod engine for the D$ | 0.164 (6.10) |  | 0.172 | -4.7% | rvsim c4d37d5; DATA_STORE=fabric, I$ 4 KB DM hit 4 miss 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write, stores stall during streams (= RTL), wrap ER (critical word first) | 0.192 (5.21) |  | 0.225 | -14.7% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write, stores stall during streams (= RTL), ordered ER (from word 0, planned, conditional: fits LC only with the I-cache's F change) | 0.200 (5.00) |  | 0.225 | -11.1% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write, stores post during streams, wrap ER | 0.188 (5.32) |  | 0.225 | -16.4% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write, stores post during streams, ordered ER | 0.199 (5.03) |  | 0.225 | -11.6% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | blocking writes, wrap ER | 0.228 (4.39) |  | 0.260 | -12.3% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |
| Early restart word order (D$ 4 KB DM write-through, I$ 4 KB DM, DATA_STORE=fabric) | blocking writes, ordered ER | 0.233 (4.29) |  | 0.260 | -10.4% | rvsim 065e031; RTL timing: missed word after 50 clk, 16 clk/word, line end 163 |

Note: ordered ER fits 777/784 LC only with the I-cache's F change (hand-mapped fb read mux), pending multi-seed STA; if F fails, the bench build is b1 without ER (756 LC).
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | blocking writes (b0), hit 4 @ 25.175 MHz | 0.260 (3.85) |  | 0.260 | +0.0% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | blocking writes (b0), hit 5 @ 25.175 MHz | 0.273 (3.66) |  | 0.260 | +5.0% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | blocking writes (b0), hit 4 @ 21 MHz (STA limit) | 0.306 (3.27) |  | 0.260 | +17.7% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write (b1), hit 4 @ 25.175 MHz | 0.224 (4.46) |  | 0.224 | +0.0% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write (b1), hit 5 @ 25.175 MHz | 0.235 (4.26) |  | 0.224 | +4.9% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | 1 posted write (b1), hit 4 @ 21 MHz (STA limit) | 0.276 (3.62) |  | 0.224 | +23.2% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | b1 + ordered early restart, hit 4 @ 25.175 MHz | 0.200 (5.00) |  | 0.200 | +0.0% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | b1 + ordered early restart, hit 5 @ 25.175 MHz | 0.209 (4.78) |  | 0.200 | +4.5% | o = ordered early restart + store stall (RTL) |
| Registered RVALID (fabric hit 5) and the 21 MHz STA limit (an I-cache lever; D$ 4 KB DM WT, I$ 4 KB DM, DATA_STORE=fabric) | b1 + ordered early restart, hit 4 @ 21 MHz (STA limit) | 0.239 (4.18) |  | 0.200 | +19.5% | o = ordered early restart + store stall (RTL) |

## Fabric instruction/data cache images (rvsim, 25 MHz, silicon pending; 2026-11-17)

Full-chip sims PASS; hardware detached, so no silicon fps yet. rvsim 600 s at 25 MHz, v1 tree 1a7c604 (ALIGN_LOG=4 caches, every PSRAM read frame starts even). Silicon best so far: r5 0.390 s = 2.56 fps.

| Image | Design | LC | rvsim s/frame (fps) | vs r5 silicon | Notes |
|---|---|---|---|---|---|
| p8dna-25mhz (full 07a0ffce) | I-cache design p8dna-4c19f10b: 8 KB I$, code in Pmod PSRAM | 676/784 | 0.292 (3.43) | -25% | hit 4 / miss 188 clk; STA -0.57 CPU_IF->RVALID like the old p8dn; package p8dna-25mhz |
| p4dcb0a-25mhz (full 913319ab) | I-cache design p4dcb0a-b5a7f531: 4 KB I$ + 4 KB D$ write-through | 723/784 | 0.283 (3.54) | -27% | I$ miss 189, D$ fill 184; STA ~23.2 MHz, so 25 MHz is a stretch; package p4dcb0a-25mhz |

What-if (not built): p8dna + SOUND (software-mixed sfx via audio_pwm, 43 or 55 sfx): 0.314 s = 3.19 fps (-7% vs 0.292; IRQ cost per sample is constant; 2-3 missed refills, 0 dropped). CLK_MIN 25 MHz variant of the 8 KB I$ (miss 188 -> 162 clk): ~0.290 s = 3.45 fps vs the measured p8dna 0.292 (26 clk x ~1800 misses = ~1.9 ms per frame; estimate, no rvsim run; needs clk >= ~20.4 MHz).

## Silicon at 25.000 MHz (2026-11-17)

LA on the frame strobe, 625 s, last half, exactly 25.000 MHz (Pico 125/5); rvsim runs at 25.175, compared at equal clock. Previous silicon best: r5 0.390 s = 2.56 fps.

| Image | Bitstream | Silicon s/frame (fps) | Frames | rvsim gap |
|---|---|---|---|---|
| p4dcb0a-25mhz (I$ + D$) | b5a7f531 | 0.2906 (3.44) | 1083 | rvsim +2.0% |
| p8dnr-25mhz (gated p8dn, RD_EVEN + pinned) | b7531ccf | 0.2915 (3.43) | 1070 | rvsim +1.2% |
| p8dnr-25mhz-fbr (FB_RENDER=1, FB_READS=0) | b7531ccf | **0.2659 (3.76)** | 1158 | rvsim +0.4% |
| p8di + SOUND + fb rendering, default image (full 9a427577, bit ee8b1dbd) | p8di ee8b1dbd | **0.2899 (3.45)** | 1060 | rvsim 0.292 (3.43): silicon -0.7% |
| **REVERTED: looks worse on the monitor (many parts grey)** p8di + SOUND + fb + colour LUT (full 707019cf, bit ee8b1dbd) | p8di ee8b1dbd | **0.2919 (3.43)** | 1052 | rvsim 0.294 (3.40): silicon -0.7%; +0.7% vs sfxfix |

Previous sound image snd-fbr: 0.3076 s (3.25 fps; the sfx bug made every sound PLAYPAL 1.35 s long); the sound image is now the default.

**Silicon best without sound: 0.2659 s = 3.76 fps** (fb rendering, -8.8% vs stock p8dnr). Gate rule for 25 MHz images: STA >= +1.0 ns AND stress pass at 26 MHz. p8dnr passes it; p4dcb0a is an exception (STA ~23.2 MHz). Interim takes at 20.833 MHz (mislabelled 22): p8dna stock 0.3377 (2.96), p8dna-fb 0.3191 (3.13); superseded.

## Render into the fabric framebuffer (FB_RENDER=1, rvsim, silicon pending; 2026-11-17)

Drawers, status bar, menu and HU write fb bytes through palette_map; screens[0] (PSRAM) is used only while a wipe runs, in the automap, with the menu open, with a dead player and on non-level screens. rvsim 600 s, 25.175 MHz, p8dna (hit 4 / miss 188), same tree, FRAME_MARK=1:

| Build | s/frame (fps) | vs stock | Notes |
|---|---|---|---|
| p8dna stock (FB_RENDER=0) | 0.291 (3.43) | - | |
| + fb rendering | 0.269 (3.72) | -7.6% | old SRAM/window layout |
| + visplane top[]/cachedheight memset trim | 0.266 (3.76) | -8.6% | |
| + re-picked layout (*_fb.ld) | **0.263 (3.81)** | -9.6% | psram 66.5% -> 61.8% of cycles, stack 2176 B |
| p8ds SOUND=1 layout c, stock | 0.310 (3.23) | - | |
| p8ds SOUND=1 + FB_RENDER=1 | 0.299 (3.35) | -3.5% | sound SRAM pick not re-profiled |

Spectre fuzz without fb reads is a dark pattern (FB_READS=0, default); FB_READS=1 reads the fb (exact up to colormap-6 ambiguity of equal fb bytes) once fb reads are proven on silicon. The wipe melt is kept: it runs on screens[] (start screen = the last level frame re-rendered at wipe start when it exists only in the fb).

## VGA colour mapping (2026-11-18)

Comparison of one demo frame: (not published) (a original 320x200, a' same at 160x120 full colour, b current, c improved, d c + 2x2 ordered dither model; `cmp.py` there). Model checked on the rvsim fb semantics (R,G 7 steps with checkerboard half levels, B 4 steps).
- Palette-wide error vs the true colour (Lab dE76, 256 entries): current 12.6, perceptual nearest 10.7 (exact), 10.8 with the 5-bit-per-channel LUT now in firmware; never worse than before on any entry, better on 92 of 256 (all non-grey).
- Greys stay on the 4 neutral levels (0, 85, 170, 255): dark scenes lose detail there; palette-only mapping cannot fix that.
- 2x2 ordered dither (model, needs per-pixel position: fabric or a parity palette in the drawers): the blurred dE of the demo frame drops from 11.6 (b) to 5.9 (d): the big lever.
- Firmware: `engine/palette_lut.h` (32 KB, generated by `tools/gen_palette_lut.py`), `I_SetPalette` looks colours up; fps unchanged (palette sets are rare): rvsim 600 s p8dna FB_RENDER=1 0.263 s (3.80 fps).

Colour LUT is now behind `PALETTE_MAP=lut` (default `old` = previous per-channel rounding; `old` rebuilds the pre-LUT p8dna fb image bit for bit, full 47756e28). On the real monitor the LUT image looks a bit worse, many parts grey: Lab dE over RGB222 pulls desaturated browns and greens to neutral greys, so the dE metric above misleads.

## DITHER=1 (option A, rvsim, 2026-11-18)

`make ... DITHER=1`: 4 palette maps picked by (fb row&1, col&1) in the view drawers, built in I_SetPalette (per-channel rounding + Bayer offsets); status bar, HUD, menu, wipe, fuzz undithered; no flash table; sound pick trimmed by 1.2 KB (`sram_text_fabric_snd_fb_dither.ld`). rvsim 600 s, default sound image recipe: DITHER=0 0.292 s (3.43 fps), DITHER=1 **0.301 s (3.32 fps)**, +3.1%. Package p8di-25mhz-snd-fbr-dither (full f6b72843). Default stays DITHER=0 until it is approved on the monitor.

Silicon (bench, LA J13.1, exactly 25.000 MHz, 1007 frames): **0.3075 s (3.25 fps)**, rvsim +2.2% (the sfxfix/col images were -0.7%). Against the sfxfix silicon 0.2899 (3.45 fps) that is +6.1%, twice the +3.1% rvsim predicts: the dither costs more on silicon than modelled (fb byte stores or the 1 KB smaller SRAM pick). Dot texture visible across the 3D view, status bar unchanged (snapshots not published).

**DITHER=1 (option A): rejected on the monitor** (looks very bad); the knob stays, default DITHER=0, no SRAM re-pick.

Silicon p8di-25mhz-snd-fbr-blk (full 50bf6a00, SND_BLOCK=4 block mixing) @25.000 MHz, 1076 frames: **0.2872 s (3.48 fps)**, rvsim 0.282 (3.54): silicon +1.8%; vs sfxfix 0.2899 (3.45): -0.9%. Sound good: **new default image**.

Silicon p8di2-25mhz-snd-fbr-blk (full 8ec63290, bit p8di2-223eecde = pin plan v2; same firmware as the p8di blk, fabric part identical): @25.000 MHz **hangs 2/2** at the title (~16.5 s, VGA blinking; flash read-back = build: p8di2 timing-marginal). @24.000 MHz exact, 1043 frames: **0.3044 s (3.29 fps)** = **interim default** (pin plan v2). The image is built for F_CPU 25.175 MHz, so at 24 MHz tics run x0.953 and the sound pitch is -4.7%. **Superseded** by the p8di3 (pin plan v3) image below.

Silicon p8di3-25mhz-snd-fbr-blk (full 9de0ff47, bit p8di3-4b049b6a = pin plan v3: I2S2 J3, FRAME_MARK J13.1, buttons J13.2/3; same firmware as the p8di blk): **gate MET @26.000** (stress 24-27 MHz PASS; Doom demo 125 s, 441 FRAME_MARK edges, no dark frames). @25.000 MHz, 1078 frames: **0.2873 s (3.48 fps)**, rvsim 0.282 (3.54): silicon +1.9%, same as the p8di blk. Looks and sounds good: **new default image** (replaces the p8di2 @24 MHz interim).

Silicon p8di3 + `PSRAM_FREAD=1` + `WAD_FAB=8` (full 29100d16): @25.000 MHz, 1184 frames, no hang: **0.2591 s (3.86 fps)**,
rvsim 0.253 (3.95): silicon +2.4%. +10.9% fps vs p8di3 (0.2873 s = 3.48 fps). Now the board default (`../README.md`).
