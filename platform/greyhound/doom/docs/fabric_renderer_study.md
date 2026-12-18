# Fabric renderer study (WARMBOOT + Pmod QSPI memory)

Design study, 2026-11: analysis plus measured results. The fabric instruction cache was built from it
(the icache_fb designs in [`bitstreams/greyhound`](../../../../bitstreams/greyhound), [README](../README.md)
"Code in the fabric I-cache window"), the renderer was not.

Question: can Greyhound v1's eFPGA take over Doom rendering, with assets in a QSPI PSRAM/flash Pmod,
optionally split into an asset-loader bitstream and a renderer bitstream via reconfiguration?
Also answered: is there a bigger lever that cuts instruction fetches?

Results: the renderer upper bound and the fabric I-cache gain in rvsim, SRAM retention across a reload in the
full-chip sim and on silicon (SRAM BELs must be pinned), LC numbers of the renderer sketches and of the Pmod
QSPI engine, and the fabric IRQ path on silicon (Section 7). Still open: the silicon test of the Pmod pin
states during a reload (Section 4) was not run.

## Summary

| Question | Answer |
|---|---|
| Biggest fabric lever? | **Fabric instruction cache**, not a renderer: x1.6 on step 1 and on the reduced-pixel build (rvsim). |
| Renderer offload worth it? | Drawers only: x1.40 on step 1, **x1.25 on the reduced-pixel build**. Seg-level would be x1.6-2.1 but does not fit the fabric. |
| Is Pmod bandwidth a limit? | No. Columns + spans from a QPI PSRAM at SCK 12.5 MHz: ~30 ms/frame busy (3.7% of the frame). |
| Do the 7 fabric SRAMs keep data across reconfiguration? | **Full-chip RTL sim: yes**, each of 3 CPU-driven reloads changed 0 of 7,168 words (SRAM model snapshots); full 4-load test PASS. **Silicon: PASS** (18 loads, 10-20 MHz; 25 MHz = ret_rd timing). Every bitstream that hands SRAM data over must **pin the SRAM BELs**: nextpnr permutes the 7 SRAMs per design. |
| Pmod pins during reconfiguration? | **Undefined** (pad OE/out come straight from the switch matrix, no global tristate). Fix: CONFIG_BUSY -> decoder enable on the Pmod. |
| Does a renderer fit? Does the WARMBOOT split help? | First sketch no (~920 LC). LC-optimised bitstream B (rs_lean + write-only fb/VGA shell + Pmod QSPI engine) **~675-730 LUT: fits, ~7-14% margin** (more without dither or spans); traded: CPU-side address math, 10 fraction bits, no fb read-back, no command double-buffer; STA not run. The split saves only the loader/write path (~13%). |
| Fabric IRQ lines to the CPU? | **Work on silicon** (10-25 MHz): line n -> irq 16+n, maskable, wakes wfi, priority 19..16; rise -> handler clear ~1,100 clk with the handler in XIP flash. Full-chip Icarus sims that take a trap need tb config key `soc_trap_fix` (sv2v netlist loop, sim only). |
| WARMBOOT on this board? | Slot WARMBOOT needs FPGA_MODE=0 (SPI controller mode). With FPGA_MODE=1 reconfiguration = CPU rewrites the full bitstream via REG_BITSTREAM, as Doom already does. |

## 1. Upper bound of a fabric renderer (rvsim)

Method: a copy of rvsim with a hook (not in this repo, rvsim itself is unchanged) counts, per frame, drawer calls, pixels, texel rows touched and
cycles from entry to return, and fits per-call / per-pixel cost over column/span length buckets.
A model script then removes the drawer and I_FinishUpdate cycles, adds the command writes over
CPU_IF and models the fabric side. Window 300-900 s emulated (530 frames), step-1 build, 25.175 MHz.

| Drawer | calls/frame | px/frame | texel B/frame | cycles/frame | share | cost fit |
|---|---|---|---|---|---|---|
| R_DrawColumn | 737 | 32,005 | 36,860 | 5.18 M | 18.2% | 1,686 /call + 123 /px |
| R_DrawFuzzColumn | 16 | 508 | - | 0.15 M | 0.5% | |
| R_DrawSpan | 152 | 13,255 | - | 1.98 M | 6.9% | 1,754 /call + 129 /px |
| I_FinishUpdate | 1 | - | - | 0.78 M | 2.7% | |
| **all** | | | | **8.08 M** | **28.3%** | |

Column callers per frame: walls 491 calls / 27,596 px, masked/sprites 221 / 3,781, sky 25 / 629.
Per pixel the CPU pays a PSRAM texel read, a PSRAM colormap read and a PSRAM screen write
(QPI byte 37/37/25 cycles) plus fetch; all dc_*/ds_* globals live in PSRAM (~11 loads per call).

- **CPU side**: commands = 4 words per column ({x,yl,yh}, frac, step, {texture addr, light}),
  6 per span; 4 cycles per CPU_IF store + packing: +23 k cycles/frame (0.1%).
  **Step 1: 1.133 -> 0.813 s/frame (x1.39)**, 0.843 s if fabric time were fully serial.
- **Fabric side** (Pmod PSRAM, QPI 0xEB, SCK = clk/2, 6 wait cycles, CE# split at tCEM 8 us =
  43 B): a column reads the touched texel rows as one burst (avg 50 B), a span texel is a random
  byte read (~39 clk), 1 clk per fb pixel write: **0.76 M clk = 30 ms per frame**. Doom column data
  is contiguous, so even per-texel random span reads are affordable; bandwidth is not the limit.
- Needs on-fabric colormap (32 levels x 256 B = 8 KB = 2 SRAMs), so the framebuffer must shrink
  to <= 5 SRAMs (160x120 packed is 19.2 KB).

Bounds on the builds of that time (profile shares, 600 s, preliminary snapshots of builds in progress):

| Build (s/frame) | step 1 (1.126) | reduced pixels (0.754) | hot code in SRAM (0.844) | hot code in SRAM + Zb ext (0.914, provisional) |
|---|---|---|---|---|
| drawers + I_FinishUpdate share | 28.3% | 19.9% | 32.3% | 32.1% |
| drawer offload bound | 0.807 (x1.40) | 0.604 (x1.25) | 0.571 (x1.48) | 0.620 (x1.47) |
| seg-level offload bound | 0.53-0.58 | 0.45-0.48 | 0.37-0.42 | 0.38-0.42 |

The hooked rvsim on the reduced-pixel snapshot (low detail, 300-900 s): columns 370 calls / 15,101 px, spans 78 / 3,972
px, drawers + I_FinishUpdate 20.0% -> **0.730 -> 0.585 s/frame (x1.25)**, fabric busy 10.7 ms/frame.
(The per-call/per-px projection from the step-1 run predicted x1.18; I_FinishUpdate's share grew.)

**Seg-level offload** (fabric also runs R_RenderSegLoop inside R_StoreWallRange, R_GetColumn,
planes): R_StoreWallRange is 12-19% per build. The CPU needs results back: openings
(sprtopclip/sprbottomclip, up to 40 KB at 320 wide), maskedtexturecol, visplane top/bottom
(128 x 2 x 320 B) for R_CheckPlane/R_DrawPlanes, and drawsegs for sprite clipping. Either the fabric
owns planes and sprites too (FixedMul on MULADD, a per-column 1/scale divider, finetangent/finesine
tables of 16-40 KB in the Pmod, visplanes in PSRAM), or the CPU reads clip data back and keeps the
visplane bookkeeping. Far beyond 784 LC next to a framebuffer and a QSPI controller: not feasible.

## 2. Bigger lever: fabric instruction cache

fetch + XIP-miss cycles are 61% (step 1), 63% (reduced pixels), 47% (hot code in SRAM), 52% (+ Zb)
of all cycles. By subsystem on step 1: game logic 25 points, BSP/segs 16, columns 9, spans 4, other 7. A renderer can only
remove the column/span part; game logic and BSP need faster instruction memory.

Idea (built since as `CODE_STORE=fabric`, code window at 0x5080_0000): link `.text` at the fabric
window (0x5000_0000; the CPU's PMA marks that region `main`, so it is executable). A fabric cache answers fetches from fabric SRAM and fills 32-B lines from a Pmod
QSPI flash or PSRAM. Model: the rvsim XIP cache with N lines x 32 B (direct mapped), hit cost H
per fetch from the code window, miss cost M (rvsim what-if, not in this repo).

| s/frame | step 1 | reduced pixels | hot code in SRAM | + Zb |
|---|---|---|---|---|
| today (256 B SoC XIP cache, H2, M156) | 1.126 | 0.754 | 0.844 | 0.914 |
| 4 KB, H3, M180 | 0.713 | 0.507 | 0.654 | 0.637 |
| **8 KB, H3, M180** | **0.695 (x1.62)** | **0.470 (x1.60)** | 0.632 (x1.34) | 0.621 (x1.47) |
| 8 KB, H4, M180 (conservative) | 0.747 | 0.505 | 0.649 | 0.660 |
| 8 KB, H3, M90 (SCK = clk or critical word first) | 0.663 | 0.420 | 0.613 | 0.600 |
| 24 KB, H3, M180 | 0.654 | 0.408 | 0.613 | 0.598 |
| 8 KB, H2 (needs a combinational SRAM -> CPU path) | 0.638 | 0.424 | 0.611 | 0.549 |

- **Hit H = 3**: grant in the request cycle, data and tag SRAM read at that edge, compare and data
  registered, RVALID the next clock. H = 2 would need SRAM -> compare -> CPU in one clock, the path
  class that fails above 19 MHz on silicon (designer framebuffer read path).
- **Miss M ~ 180**: 32 B from a QSPI flash with 0xEB continuous read at SCK = clk/2: ~12 SCK
  address/mode/dummy + 64 SCK data = 152 clk + FSM/CS overhead (the Pmod QSPI engine: 154 clk). A PSRAM line
  (QPI 0Bh) is the same.
- **SRAM budget**: tags in their own SRAM, read in parallel with data. 4 KB = 2 SRAMs (fits next to
  a 160x120 framebuffer packed into 5 SRAMs); 8 KB = 3 SRAMs (framebuffer <= 4 SRAMs = 160x100
  letterbox, 16.0 KB); 24 KB = all 7 (no fabric framebuffer, e.g. LCD GRAM as framebuffer).
- **LC budget**: cache controller ~100-150 LC (tag compare, line fill FSM, SRAM port mux, CPU_IF
  split between code and framebuffer) + the Pmod QSPI engine's I-cache variant (88 flash / 125 PSRAM r/w) + framebuffer
  (designer design 330 LC) = ~520-605 of 784. The LCD framebuffer design lcd_fb is 660 LC, so I-cache + LCD
  needs a leaner LCD variant.
- **Miss**: the Pmod QSPI engine delivers a 32-B line in 154 clk (first byte 30 clk). With wrap bursts
  (PSRAM 32-B wrap, flash 77h burst-with-wrap) and critical word first the missed word arrives after
  ~42 clk; the M=90 rows approximate that.
- **Code store**: Pmod flash (read-only engine; programmed once via the Pmod's J2 header) or Pmod
  PSRAM (CPU copies ~250 KB through the fabric at boot, ~50 ms, needs the write path).
- One bitstream: no WARMBOOT, no retention or pin-state problem at runtime.
- After the I-cache, PSRAM data accesses dominate (55-75% of cycles): the next lever is data.
- Other instruction-heavy code: sight checks (P_CheckSight -> P_CrossBSPNode/P_CrossSubsector/
  P_DivlineSide) are 12-15%, mostly XIP misses; the I-cache covers them. Algorithmic changes would
  change game results (demo desync). __divdi3 is 2-3%.

## 3. Fabric SRAM retention across reconfiguration

### RTL (v1 fabric, `fabulous_tiles/tiles`, `rtl/fabric_config.sv`, `src/greyhound_ihp.sv`)
- Each 4 KB SRAM = two RM_IHPSG13_1P_1024x16 macros in `fabric_wrapper.sv`; BIST pins tied by the
  tile's TIE cells (constants, not configuration).
- IHP_SRAM_1024x32 BEL: `MEN_SRAM = MEN && CONFIGURED_top`; CLK_SRAM = UserCLK (free running);
  ADDR/DIN/BM/WEN/REN pass through from the switch matrix.
- `fabric_config.configured_o` drops when the BITSTREAM_START word is accepted (before the first
  frame strobe) and rises when the desync header arrives (after the last). Frame strobes only
  occur in S_DATA, while `busy_o` is high. So no SRAM access can happen while configuration
  latches change: retention is expected.
- WARMBOOT BEL: RESET = `fabric_config_busy`; BOOT only fires if CONFIGURED. CPU_IRQ is gated by
  CONFIGURED; GPIO pads and CPU_IF GNT/RVALID are **not** gated.
- Hazard 1: on the first clock after desync, MEN&WEN of the new design act on the SRAM. A new
  design whose write enable comes up active writes one word.
- Hazard 2: an access of the old design in the clock where CONFIGURED falls may be cut short;
  the CPU must stop fabric activity before it writes BITSTREAM_START.
- In periph mode the fabric drives GNT/RVALID: the CPU must not touch the fabric window while a
  bitstream loads (Doom's existing load path already works this way on silicon).
- Hazard 3 (SoC bus): the peripheral `obi_demux` counts down on any RVALID of the last selected
  port (`cnt_down = rsp[select_q].rvalid`). A fabric RVALID without a pending request underflows
  its 1-bit counter, `overflow` then blocks every request through the demux (XIP fetches too).
  During a reload this only matters if the last CPU access went to the fabric; in any design,
  RVALID must never rise without a request.
- Placement: nextpnr assigns logical SRAMs to physical SRAM tiles freely, differently per design.
  Data handed from one bitstream to the next is only found if both pin the SRAM BELs
  (a placement script, not in this repo: logical i on tile X10Y<2+2i>).

**Design rule for every bitstream loaded after another one** (Pmod engine, LCD, renderer, I-cache): every FF
that can raise SRAM MEN/WEN or drive a Pmod chip select/decoder input is reset by the WARMBOOT
RESET output (= config busy), so WEN is low and chip selects are high on the first configured clock.

### Reconfiguration path on this board
FPGA_MODE=1 (RP2040 streams the first bitstream): the SPI controller and the slot mechanism are
off (`spi_controller_start_i = 0`), REG_TRIGGER_SLOT does nothing. Reconfiguration = the CPU writes
a full bitstream word by word to REG_BITSTREAM (3,746 words). In the full-chip sim this takes
~108 clocks per word from XIP flash (405,709 clocks, 16 ms at 25 MHz). Slot WARMBOOT would need
FPGA_MODE=0 and bitstream slots in a flash on the fpga_* SPI bus.

### Test design (sim + silicon)
- Bitstreams (not in this repo): **ret_wr** (A, 210 LC): CPU
  reads/writes all 7 SRAMs, registered read path; **ret_rd** (B, 323 LC): SRAMs read-only (WEN tied
  low) + fabric checksum engine over all 7,168 words. Different logic, so different placement and
  routing. Both hold the Pmod idle (A2..A0 = 111, CLK low, D3..D0 inputs) on J6 and follow the
  design rule above.
- Test firmware `fabric_retention` (not in this repo): CPU loads A, writes a per-address pattern to all 28 KB,
  verifies; loads B, verifies by CPU and by the fabric checksum; then per round loads A, verifies
  (B must not have written), writes the complement, loads B, verifies. PASS = wfi (core_sleep),
  FAIL = spin; UART logs the phase and first mismatch. Silicon runs use RET_ROUNDS=8.
- Full-chip tb (test config not in this repo) also logs, per reconfiguration,
  CONFIG_BUSY vs frame strobes vs CONFIGURED, the Pmod pad OE/out while busy, and snapshots of
  all 7 SRAM macro models before/after the reload (retention independent of any read path). A
  per-clock OBI monitor checks every SRAM read against the CPU's own writes and ends the test on a
  stall (no GNT/RVALID, stuck demux overflow) with PC and demux state.
- Bench: flash (SoC power off), boot, core_sleep=1 => PASS. Any FPGA_MODE.

Full-chip sim result (RTL, icarus, 50 MHz tb clock):

| Load | CONFIG_BUSY | busy -> first strobe | last strobe -> busy low | SRAM words changed |
|---|---|---|---|---|
| 1: A (first configuration) | 408,048 clk | 1,052 clk | 328 clk | (empty) |
| 2: A -> B (A running) | 404,772 clk | 1,052 clk | 16 clk | **0 of 7,168** |
| 3: B -> A (B running) | 408,048 clk | 1,052 clk | 328 clk | **0 of 7,168** |
| 4: A -> B (complement pattern) | 404,772 clk | 1,052 clk | 16 clk | **0 of 7,168** |

- No frame strobe outside CONFIG_BUSY; CONFIGURED rises with busy falling.
- The first two full runs failed in the B phase because B read the wrong SRAMs: unpinned, A had
  logical SRAM 0 on physical 4 and B on physical 5. With the snapshots, B's first read of logical
  SRAM 0 returned word 0 of A's logical SRAM 2 (exactly B's placement), and all 7,168 words were
  still in place. With pinned BELs (both bitstreams identity): **full test PASS**
  (4 loads, wfi): every CPU read and the fabric checksum match after each reload (7,168 / 14,336 /
  7,168 SRAM reads per phase, 0 differing).
- **Silicon (bench 2026-11-16, no Pmod)**: `fabric_retention` (RET_ROUNDS=8, 18 loads, pinned
  bitstreams) **passes at 10, 15 and 20 MHz** (wfi after 17.15 M cycles at every clock). At 25 MHz it
  stops in the first B phase (2 config loads): fabric timing of ret_rd (CPU read path or checksum
  engine; the designer fb read path also fails >= 20 MHz on this die), not a retention loss.
  **SRAM contents survive full reconfiguration on silicon.**
- The reload with B running (load 3) shows 29,820 fabric RVALID pulses while busy (old design being
  overwritten, hazard 3 above); harmless only because the demux had not selected the fabric.

## 4. Pmod pin states during reconfiguration

### Fabric side (RTL)
`IO_1_bidirectional_frame_config_pass`: `T_top = ~T`, `I_top = I` straight from the W_IO switch
matrix; `greyhound_ihp.sv` passes them to the pads (`fabric_gpio_oe_o`, `fabric_gpio_o`) with no
CONFIGURED gating and no global tristate. While frames are rewritten, the old design keeps running
on UserCLK and the routing changes column by column: **OE and output of every fabric pad are
undefined for the ~16 ms of a CPU-driven load**. Before the first configuration after power-up the
configuration latches are random. Pull resistors cannot win against a driven pad.

### The QSPI flash + PSRAM Pmod (`qspi_flash_psram_pmod`)
Pins: 1 D3, 2 CLK, 3 D0, 4 A1, 7 D1, 8 D2, 9 A0, 10 A2 (on main-board J6: gpio16..23 in that order).
W25Q128JV flash + up to 6 APS6404L on one quad bus; chip select via 74AHC138 U1: A2..A0 = 000
flash, 001-110 RAM0-5, 111 none (Y7 unconnected). CS# lines and D2/D3 have 10 k pull-ups, A0-A2
none. The decoder enables are resistor-tied: G2A# (pin 4) via R1 to GND, G2B# (pin 5) via R2 to
GND, G1 (pin 6) via R3 to 3V3.

### Risks
- Random A2..A0 + CLK/D activity can select a chip and issue commands: PSRAM writes, QPI
  enter/exit, reset, wrap toggle; CS# held low >> tCEM (8 us) blocks PSRAM refresh.
- Flash program/erase needs WREN first, so random corruption is unlikely but possible; protect it
  with the status-register block-protect bits after programming (a write then also needs WRSR).
- After any reconfiguration the PSRAM mode (SPI/QPI, wrap) is unknown.

### Fixes
- **Baseline wiring**: SoC CONFIG_BUSY -> U1 G2A# (pin 4; R1 stays as
  pull-down). CONFIG_BUSY is on breakout header J1 pin 3 (J1: FPGA_MODE, FETCH_ENABLE,
  CONFIG_BUSY, CORE_SLEEP). All chip selects are then high exactly while frames are written.
- Power-up and reset before the first configuration are not covered by CONFIG_BUSY (it is low
  then). Option: an RP2040 GPIO on G2B#, released after the first bitstream is loaded.
- Bridged-decoder builds (direct CS) have no gate; they would need an OR gate with CONFIG_BUSY.
- Pmod engine init: assume nothing after configuration: CS high >= tCPH, QPI-form and SPI-form
  reset-enable/reset (0x66/0x99), wait tRST, then enter QPI (0x35); keep A2..A0 = 111 from the
  WARMBOOT RESET until init.
- Sim evidence of the pad activity (retention tb, Pmod decoder inputs A2..A0 while CONFIG_BUSY):
  first load: undriven/x 1,052 clk, x 71,488, idle 335,508; **reload with A running: idle
  335,000, code 000 = flash chip select 69,188 clk (17% of the load)**, x 584. No Pmod CLK edges in
  this sim (the old design held CLK low), on silicon random. A reload does select a chip, so the
  CONFIG_BUSY gate is needed wherever Pmod contents must survive.
- Silicon pin test (planned, not run; baseline wiring = CONFIG_BUSY on G2A#):
  ret_wr/ret_rd variants that include the Pmod QSPI engine. A writes a per-address pattern into a Pmod PSRAM
  (and reads the flash JEDEC ID), the CPU then reloads A/B N times with the Pmod idle, and B reads
  the PSRAM back and checksums it. Run once with the gate wire and once without: corruption or a
  wrong PSRAM mode without the gate shows the hazard, a clean pass with it shows the fix.

## 5. LC estimates

Fabric: 784 LC (1 LUT4 + 1 FF each), 7 SRAM, 4 CPU_IF, 7 MULADD, 32 IO. Measured designs (nextpnr
utilisation, bringup flow): designer framebuffer + VGA 330 LC (unregistered CPU read path, fails
>19 MHz), doom_vga 490, vga_fb50 538, vga_fb50h 573, LCD framebuffer lcd_fb 660; ret_wr 210, ret_rd 323.
Sketches (yosys synth only, not in this repo; LC ~ LUT count, FFs pack with LUTs):

| Block | LUT | FF | LC estimate |
|---|---|---|---|
| rs_core: column + span renderer core (no engine) | 435 | 253 | ~435-480 |
| rs_loader: asset loader core (no engine) | 86 | 89 | ~90 |
| Pmod engine: flash continuous read + init (minimal variant) | | | 102 (89) |
| Pmod engine: I-cache flash (32-B lines, 1 MB window) | | | 88 |
| Pmod engine: 1 PSRAM QPI 0Bh + init + tCEM split, read / read+write (SPI form: 132) | | | 138 / 149 |
| Pmod engine: I-cache PSRAM QPI (32 B, no split), read / read+write | | | 102 / 125 |
| Pmod engine: decoder bus flash + 6 PSRAM, read / read+write | | | 158 / 170 |
| I-cache controller | | | ~100-150 (estimate) |

rs_core's adders dominate (23-bit DDA x2, fb address, flat address: 131 carry LUTs). A column-only
core (spans stay on the CPU) would be ~250 LC. The Pmod QSPI engine (LC = LUT + carry + unpacked FF, yosys
synth; increments: write +11-15, init 24-49 (bit-bang init by the CPU ~16), continuous read
+12, tCEM split +22; psram_qspi r/w top passes scaled STA at 25.175 MHz with +0.71 ns) has no back-pressure
(1 byte per 4 clk must be consumed): a renderer column with magnified texels would need a stall
input (+6-10 LC) or a FIFO. Engine timing at SCK = clk/2 (SCK = clk is not possible: no DDR IO):
last byte at 30 + 4(n-1) clk (+28 per 43-B tCEM split, PSRAM only): 1 B 30 clk, 32 B 154 clk,
256 B (flash) 1,050 clk; peak 0.25 B/clk per bus.

| Bitstream | Contents | LC | Fits 784? |
|---|---|---|---|
| A loader | rs_loader + PSRAM r/w engine 149 + CPU_IF decode | ~260 | yes |
| B renderer | rs_core + PSRAM read engine 138 + fb/VGA (>= 330) + colormap port | ~920 | **no** (column-only core ~250: ~730, marginal) |
| combined A+B | B + loader + write path | ~1,020 | no |
| flash-only renderer | rs_core + flash engine 102 + fb/VGA | ~885 | no |
| I-cache, flash store | cache ctrl ~100-150 + flash I-cache engine 88 + fb/VGA 330 | ~520-570 | yes; **not with lcd_fb (660)** |
| I-cache, PSRAM store | cache ctrl + PSRAM I-cache engine r/w 125 + fb/VGA 330 | ~555-605 | yes; not with lcd_fb |

**Resource saving of the WARMBOOT split** = loader core + write path, ~90 + 15 LC, about 13% of the
fabric. A flash-only design (assets programmed once) saves the same without any
loader, reconfiguration, retention or pin-state risk. The split only matters if the renderer
bitstream fits and the combined one does not; with the measured framebuffer sizes the renderer
alone does not fit, so the split does not rescue it.

### LC optimisation of the renderer bitstream B (two-bitstream version)

`rs_lean` (optimised core) and `rs_top` (complete bitstream B without the Pmod engine: write-only
160x120 fb in 5 SRAMs, colormap in 2, VGA scan-out, CPU_IF decode, SRAM/CPU_IF BELs as ports);
yosys synth, LUT = LUT1-4 + carry LUTs. Engine = the Pmod QSPI engine numbers above.

| Block | before (LUT / FF) | after (LUT / FF) |
|---|---|---|
| renderer core (rs_core -> rs_lean) | 435 / 253 | 253 / 196 |
| fb + VGA + colormap port + CPU_IF (designer fb 330 LC -> rs_top shell) | >= 330 + colormap port | 337 |
| **rs_top total** (core + shell) | ~770 + port | **590 / 273** |
| rs_top without dither / column-only / both | | 548 / 506 / 462 |

| Bitstream B | LUT | margin to 784 |
|---|---|---|
| before: rs_core + fb/VGA + PSRAM QPI read engine 133 | ~920 | does not fit |
| rs_top + full PSRAM QPI read engine (138, init + tCEM split) | ~730 | ~55 (7%) |
| rs_top + lean engine (no tCEM split, CPU bit-bang init ~16: 83-108) | ~675-700 | ~85-110 (11-14%) |
| same, no dither | ~630-655 | ~17-20% |
| same, column-only (spans stay on the CPU) | ~590-615 | ~22-25% |

Traded: (1) the CPU computes the fb address, pixel count and row-relative frac (a few
instructions per command, inside the 0.1% command cost); (2) 10 fraction bits: drift <= 0.16 texel
over 160 px, so pixels can differ from the CPU drawers (not bit-exact); (3) flats on 4 KB
boundaries in the Pmod (natural for 64x64), column bursts <= 43 B (the CPU splits longer columns,
which also removes the engine's tCEM split); (4) the CPU cannot read the fb: fuzz columns
(spectres) need another effect, e.g. a dark colormap; screen wipes have no source; (5) no command
double-buffer: the next command stalls the CPU (GNT) until the renderer is idle (less overlap,
between the 0.813 and 0.843 s/frame cases on step 1); (6) optional: no dither (RGB222 only),
column-only (step-1 bound drops from x1.39 to about x1.25: spans are 6.9 of the 28.3 points).
No throughput loss otherwise: the core still writes one pixel per engine byte.

Not verified: LC = LUT count before packing (FFs < LUTs, so packing adds few LCs; nextpnr not
run), no STA. Paths to watch at 25 MHz: fb SRAM -> 5:1 mux -> pixel register, colormap SRAM ->
byte mux -> fb data, the 17-bit frac adder, and **GNT, which is combinational from CPU_IF REQ/ADDR**
(the SoC-boundary class that already limits the designer fb read path). Fallback: GNT tied high,
VGA fetches its word in any free cycle of its 16-clock window, and the CPU polls busy before
writing commands, fb or colormap (a few LCs, no comb path, ~1k status reads per frame).
Verdict: with the lean core and shell the renderer bitstream fits with ~10% margin; the split
still saves only the loader/write path. The x1.25 (reduced pixels) gain and the I-cache
competing for the same fabric are unchanged.

Retention is not needed by the renderer itself: the colormap must be rewritten by the CPU on every
palette change anyway, so nothing has to survive a reconfiguration except the Pmod contents.

## 6. Architecture and Pmod population

| Option | Pros | Cons |
|---|---|---|
| PSRAM + loader bitstream + reload | assets changeable at runtime; saves the write path in the renderer | boot-time load (~3 MB via CPU_IF), two bitstreams, pin gate needed, PSRAM mode unknown after reload, tCEM splits |
| **flash-only, read-only engine** | no loader, no reload, no tCEM, continuous read (-8 SCK/access), persistent | flash programmed once per asset set (J2 header) |
| one combined PSRAM bitstream | simplest flow | largest |

- Bandwidth is not a reason for two buses: one quad bus at SCK = clk/2 needs ~30 ms/frame for all
  columns and spans. Colormaps belong in fabric SRAM (per-pixel lookups). A second Pmod bus
  doubles engine LCs and costs 8 more IOs.
- IO budget: 4 Pmods x 8 IOs; VGA (J5) and the LCD take one each, the memory Pmod one, one spare.
- **Recommended population**: one Pmod with the W25Q128JV flash (16 MB: the I-cache
  code store, or all Doom textures/flats/patches) on J6. For the single-bitstream I-cache a bridged
  decoder (direct CS, 6 IOs, 88 LC engine) is fine: nothing volatile has to survive, and a flash
  write needs WREN first; set the block-protect bits after programming. Wherever PSRAM contents
  must survive a reconfiguration (loader/renderer split), fit the decoder and wire CONFIG_BUSY to
  G2A#. Add one APS6404L only for a PSRAM code store (CPU copies code at boot, normal firmware flow,
  needs the write path, 125 LC engine).
- Programming the Pmod flash via J2 (D0, D1, CLK, PROG_CSN; J3 selects PROG_CSN): the fabric pads
  must not drive the bus. An unpowered SoC clamps its pads low (seen with the boot flash), so load a
  bitstream with all Pmod pins as inputs (or unplug the Pmod) before the RP2040 programs it.
- **Verdict**: the fabric renderer does not fit next to a framebuffer (Section 5) and gives x1.25 on
  the reduced-pixel build; the WARMBOOT split saves ~13% LC, which does not change that. The
  fabric I-cache (x1.6, fits) is the better use of the fabric. It was built (icache_fb).

## 7. Fabric IRQ path (fabric CPU_IRQ -> CPU irq 16..19)

Path: user design -> `CPU_IRQ` BEL (tile X3Y15, `IRQ_top = IRQ & CONFIGURED`, combinational) ->
`fabric_irq_o[3:0]` -> SoC `irq = {.., uart0_irq, fabric_irq_i, 16'b0}` -> cv32e40x CLINT mode
(registered `irq_q`): fabric line n = mie/mcause bit 16+n, vector mtvec + 4*(16+n); priority 19 > 16.
Level-triggered: the handler must clear the source and make the clear reach the fabric before
`mret` (store buffer), e.g. by reading a fabric register back.

### Test design
- Bitstream **irq_test** (not in this repo, 190 LC): a CPU-armed delay timer
  raises any line mask (FIRE), CLR clears; LAT_ACC / LAT_CLR count clocks from the rise to the first
  CPU request and to the clear. J13.1 = any line high while running; RESULT: PASS = steady high,
  FAIL = bursts of <code> pulses. J13.7..10 = lines 0..3. One RVALID per request. Model tb
  PASS, 6/6 mutants killed.
- Test firmware `fabric_irq` (not in this repo, loads the bitstream itself): per line: run (line rises while the
  CPU spins), masked (all other fast irqs enabled: no entry until its own bit is set: catches a
  wrong line -> irq mapping), optional wake from wfi (`IRQ_WFI=1`); all 4 lines at once (order 19..16);
  line 0 without the read-back (re-entries logged). Checks entry counts, mcause, clear.
- Full-chip tb (test config not in this repo) logs per rise: vector fetch, first fabric request, clear.

### Results
- **Icarus hang (sim only)**: the first taken trap froze sim time (zero-delay loop; also with the
  irq forced at the SoC input, i.e. no fabric involved). Cause: in the sv2v SoC netlist the
  controller's `pipe_pc` block writes `ctrl_fsm_o[104-:32]` with a default and then the case value,
  and the FSM block reads `ctrl_fsm_o` and re-assigns `pipe_pc_mux_ctrl` (default, then branch): the
  two `always @*` blocks wake each other forever once a trap changes `pipe_pc_mux_ctrl`. Silicon is
  not affected. The tb config key `soc_trap_fix` simulates a copy without the redundant default
  (any test that takes interrupts or exceptions in the full-chip RTL sim needs it).
- **RTL PASS** (with soc_trap_fix, `IRQ_WFI` build, 50 MHz tb clock, code from XIP flash): every
  line taken with mcause 16+n, masked until its own mie bit is set, wakes the core from wfi; all 4
  at once are served 19, 18, 17, 16; J13.7..10 follow the lines. Clocks per event:

  | Phase | rise -> vector fetch | -> handler's 1st fabric access | -> clear |
  |---|---|---|---|
  | run (CPU spinning) | 2 | 1,082-1,238 | 1,095-1,251 |
  | wake from wfi | 5 | 1,025-1,337 | 1,038-1,350 |
  | all 4 at once (19 first .. 16 last) | 2 / 2,323 / 4,427 / 6,219 | | 1,253 .. 7,097 |

  The ~1,100 clk are XIP misses of the vector and the handler (code in flash): a handler that must
  react fast belongs in SoC SRAM (now the `IRQ_VEC=sram` build option). Without the read-back after the clear: still
  1 entry (the clear reached the fabric before `mret`); keep the read-back anyway (store-buffer
  timing differs with other code).
- **Silicon PASS** (bench 2026-11-16, v2 image, no Pmod): wfi at 10, 15, 20 and 25 MHz (1.05 M
  cycles each). J13.1 at 25 MHz shows the expected 10 pulses, then steady high: run 43.8-50.1 us
  (1,100-1,260 clk, as in the RTL sim), masked 1.99 ms (settle loop), all 4 lines 290 us
  (7,300 clk; RTL 7,097), no read-back 56 us. Before them: pad activity while the bitstream loads
  (Sec 4: pads undefined during a load). The v1 image had failed its own latency check (masked phase
  measured the settle loop; test bug, removed in v2) after taking and clearing 7 IRQs.
- **Verdict**: the fabric IRQ path works on silicon at up to 25 MHz: fabric line n -> CPU irq 16+n,
  maskable per line, wakes wfi, priority 19..16. Handler latency from XIP flash ~44 us at 25 MHz.

## Files
The test bitstreams, sketches, test firmware and testbench configs of this study are not in this repo.
