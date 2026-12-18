# gf180 lean SoC: Doom

Doom for a lean SoC on the gf180mcu FABulous FPGA (wafer.space run 1): an RV32I core with Zmmul (nb core,
nibble-serial), QSPI flash + PSRAM with the ExoTiny memory map, and `gf_periph` (LCD SPI with byte writes, gpo,
optional LCD palette port).
The SoC RTL is in its bitstream package (`bitstreams/gf180/doom_dec-1dee29ee/rtl/`), this directory is the firmware.
The Mclk/frame numbers below come from a cycle-exact simulator of the nb core that is not in this repo.
Runs on silicon with the decoder Pmod (`doom_dec-1dee29ee`, below): chip 1 at 125/24 = 5.21 MHz, a second die only at
125/25 = 5.00 MHz.

## Fabric bitstream and clock
The SoC bitstream is `bitstreams/gf180/doom_dec-1dee29ee/doom_dec.bit` (sha256 `1dee29ee`, md5 `9fe9e376`) for the
Pmod in J3 (below): RTL, pins and the recipe are in that package, `bitstreams/gf180/build.sh doom_dec-1dee29ee`
rebuilds it byte for byte (`docs/BUILD.md`). The RTL has the I$ decode cycle (every path from SRAM Q gets 2 clks).
The build registers the outputs of unused RegFiles and multipliers (`common/tools/loop_fasm.py`): left combinational,
they form loops that flip register bits of the design on the chip.
Placement: seed 20 of 96, placer timing with the worst LUT pin, the fabric's ripple clock (the clock enters at the
bottom row and reaches the top rows ~32 ns later, ~2.9 ns per tile, `bitstreams/gf180/fabric/timing/`) and setup arcs
on the GF_SRAM inputs (`build.sh` TM wpclks, the fabric model has no arcs on the GF_SRAM pins). Model EFF 180.6 ns
incl. pad paths and the SRAM border.
Clock = the RP2040 PWM, 125 MHz / N. Chip 1: 125/24 = 5.21 MHz runs (demo gameplay ~2.5 s/frame = 0.400 fps),
125/23 = 5.43 MHz and 125/22 = 5.68 MHz fail although the model gives 180.6 ns. A second die fails 125/24 and runs at
125/25 = 5.00 MHz (900 s soak, demo gameplay 2.44 s/frame = 0.410 fps). **Use 125/24, or 125/25 on a die that fails
125/24.** The PSRAM needs >= 5.0 MHz (tCEM), so 125/25 is the last step. `F_CPU` (10 MHz in the Makefile) only scales
the LCD start-up delays, which get longer (safe) at a slower clock.
On chip 1 two SRAM paths limited the RTL before the decode cycle (the I$ read enable CEN, and the fetched instruction
on SRAM Q into the decode in one clk) to ~4.5 MHz, below the PSRAM floor.
Sign-off margin (rule: the model is never optimistic): every path class x1.03 (`TIMING_DERATE` in
`common/tools/sram_bels.py`), the GF_SRAM border x`SRAM_DERATE` on top (1.0: no chip 1 board point needs more; with
TM wpclks the placer would see it as extra setup on the SRAM inputs). Chip 1, 2026-12-09: every failing clock of the
board-tested bits is predicted to fail with >= 1 % margin. `doom_dec-1dee29ee`: derated EFF 186.0 ns, signs off at
125/24. The model has no die-to-die margin: the second die needs 125/25.

RegFile first-silicon test (the core keeps RF + PC in RegFile tiles): `rf_test/`. Partial reconfiguration test
(packets with only some frames into a running design, `gf180_board.load_partial`): `pr_test/`. First LCD picture
(RP2040 drives the ILI9341 through the fabric, Doom's pins): `lcd_test/`. Doom's own LCD block (`gf_periph`) driving
the LCD from the fabric, with a CRC of the bits reported to the Pico: `lcd_rtl/`.
Oscillation of the loops through unused blocks, measured with probes on them (control: the same bitstream with
`loop_fasm.py`): `osc_test/`. Upstream `st7735_bounce` (Jonas K., "5 MHz is the fastest") rebuilt with the loop fix,
its SPI stream checked by the Pico (CRC per frame, no display): `bounce/`.
Clock arrival per fabric row (the user clock ripples tile to tile from the bottom row, the base tt3v30 timing model
assumes an ideal clock, only the `TM=wpclk` placer model adds the ripple), from up / down LUT chains with a capture
flop in every row: `skew_test/`.
Where the skew probe's ~50 ns per-chain constant comes from (pad length 0..3, one chain vs all toggling, LUT ring
oscillators without a clock): `skew2_test/`.
Whether RegFile / GF_SRAM contents survive loading another bitstream (same design, blank config, other designs,
clock stopped): `retention_test/`.

The build is the HeiChips ExoTiny Doom (`platform/heichips/doom/doom.mk`: `FIXEDDIV_SHIFT`, row tables, singletics,
the same `i_*.c`) with `MARCH=rv32i_zmmul` (default: the engine's `FixedMul` and all multiplies are `mul`/`mulh`) or
`MARCH=rv32i` (core without the multiplier: soft multiply as on HeiChips), and this board's files:
| file | what |
|---|---|
| `doom/gf180.h` | periph map: gpo `0x2000_0000` (bit0 LCD D/C, bit1 dbg_sel), LCD SPI byte `0x4000_0000`, palette port: pixel index `0x8000_0000`, palette data `0xA000_0000`, palette address `0xE000_0000` |
| `doom/lcd.c` | ILI9341 start-up and window over the byte SPI (the SoC holds a periph write while the SPI is busy: no polling); console = the debug SPI (dbg_sel) |
| `doom/text_layout.ld` | `MARCH=rv32i_zmmul`: hot functions at nb I-cache residues (2 KB direct-mapped, 16 B lines; `make text-layout`, `common/tools/layout_text.py` with this cache's geometry): 60 functions, I$ misses -57 %, generated, don't edit |
| `doom/text_layout_rv32i.ld` | the same for `MARCH=rv32i`: 47 functions, I$ misses -63 % |
| `doom/video_out.h` | `PAL=1` (default): `I_SetPalette` writes the 256 RGB565 entries (address, hi, lo), a pixel is one index byte; `PAL=0`: RGB565 table, 2 SPI bytes per pixel |

fps levers `FPS=1` (default; `FPS=0` = all off, each also alone), same LCD image (rvsim -xg frame-hash per gametic),
nb core cycle-exact sim at 125/24 = 5.21 MHz, low detail: off 13.34 Mclk/frame = 2.56 s = 0.391 fps;
+ `VIDEO_ROWASM` (LCD row senders in asm, loads and loop work in the SPI busy gaps) 12.76; + `ST_NUM_SKIP` (status
numbers redrawn only on change; vanilla erases and redraws them every frame) 12.19; + `VIDEO_BAR_SKIP` (status bar
sent only when its screens[0] rows, the palette or the view over them changed) 11.74; + `SLOPEDIV_SHIFT` (exact
SlopeDiv without the libgcc divide) 11.66 Mclk = 2.24 s = 0.447 fps. With `VIDEO_BORDER_SKIP` (view border sent only
when it changed) and `VIDEO_HUD_FULL` (HUD message rows at all 320 columns) as in the default build: 11.16 Mclk =
2.14 s = 0.467 fps. On chip 1 the default build shows ~2.5 s/frame = 0.400 fps in a later demo window (other frames).

View detail `FULLRES` (nb core cycle-exact sim, at 125/24 = 5.21 MHz, `FPS=0`): 0 (default) = low detail, 160 columns doubled, 13.35 Mclk/frame = 2.56 s = 0.390 fps; 1 = high detail, all 320 columns, shown rows doubled, 18.34 Mclk = 3.52 s = 0.284 fps; 2 = full res, slowest, also all 200 rows, 320x200 1:1, 21.42 Mclk = 4.11 s = 0.243 fps.

Full-screen pictures `VIDEO_PIC_FULL` (default 1 with `VIDEO_SCALE=2`, `VIDEO_FULL=1`, `FULLRES` 0/1): outside the level (title, demo screens, intermission, finale) all 320x200 pixels stretched to the whole 320x240 LCD (1 in 6 LCD rows repeats a source row); title frame 11.99 Mclk (11.90 doubled), in-game unchanged (13.34 vs 13.35 Mclk/frame); `FULLRES=2` already sends them 1:1.

## Flash and start (RP2040 on the board)
The Pmod in J3 (Bank0) is a QSPI flash + PSRAM Pmod with an address decoder (`qspi_flash_psram_pmod`), fitted with
flash + one PSRAM (U4), 74AHC138 not fitted, CS bridged
(loader package `flash_loader_dec-*`):
| Pmod pin | pad | use |
|---|---|---|
| 1  | fpga[12] | SD3 |
| 2  | fpga[10] | SCK |
| 3  | fpga[8]  | SD0 |
| 4  | fpga[6]  | decoder A1: unused, high-Z |
| 7  | fpga[13] | SD1 |
| 8  | fpga[11] | SD2 |
| 9  | fpga[9]  | A0 = flash CS (U1.1-U1.15 bridged, jumper J3 MODE on 1-2) |
| 10 | fpga[7]  | A2 = PSRAM U4 CS (U1.3-U1.13 bridged) |

The loader routes the RP2040 CS to the PSRAM while GP8 (fpga[47]) is high, the other CS stays high.
`gf180_board.py` loads a bitstream while chosen GPIOs stay driven. Writing the flash needs no files on the Pico:

    platform/gf180/flash/flash.sh doom-full.bin        # MPREMOTE="mpremote connect PORT resume" if needed
    platform/gf180/flash/flash.sh --id                 # IDs only: PASS / FAIL per chip, nothing written
`flash.sh` streams the image over USB through the loader bitstream (`flash/`: RP2040 SPI1 to the flash, wires only,
2 MHz). A Doom run leaves both chips in QPI mode (`nb_seq`: flash 38h, PSRAM 35h); no power cycle is needed: with GP9
high the loader drives SD3 = SD1 = MOSI, SD2 = SD0 = 1 (QPI framing, nibbles Fh / 5h) and `pico/flash_pmod.py`
bit-bangs exact SCK counts: flash 8 SCK of FFh (continuous-read mode bits), FFh in 2 SCK (QPI exit), ABh (release
power-down), 66h / 99h; PSRAM F5h in 2 SCK (QPI exit), 66h / 99h. Then it prints PASS / FAIL for the flash's JEDEC ID
(EF 40/70 18) and the PSRAM's read ID (APS6404L: 0D 5D), so the bridges show on the board
before anything is written. A flash FAIL stops; a PSRAM FAIL is reported and the flash is still written. Then the
script sets the quad enable bit (non-volatile, the SoC needs it), writes only
changed sectors and verifies by sha256.
Board (chip 1, decoder Pmod, 2026-12-08): `flash.sh --id` flash EF 70 18 PASS, PSRAM 0D 5D PASS; `flash.sh doom-full.bin`
quad enable bit set, 3786397 bytes, 925 of 925 sectors written in 176 s, FLASH OK.
Then, with `pico/{gf180_board,doom_start}.py` and the Doom bitstream on the Pico:

    import doom_start; doom_start.run()                # bitstreams/doom_dec.bit: CPU in reset while loading, 5.21 MHz, then start
    doom_start.run(div=25)                             # 5.00 MHz: a die that fails 125/24
    doom_start.run("bitstreams/other.bit", divs=(24,))   # a bitstream without a CLK_DIVS entry: its package's divisors
`doom_start.CLK_DIVS` holds the allowed divisors per bitstream file name (first = default, doom_dec: 24 and 25). Only
integer divisors from `DIV_MIN` to `DIV_MAX` = 25 (125/25 = 5.00 MHz, PSRAM floor 5.0 MHz) are accepted. An odd
divisor gives a duty of 50 % +- 4 ns (half a 125 MHz period).
Tests without a board: `flash/sim/run_tests.sh <outdir>` (the loader in iverilog against flash + PSRAM models,
pcf = `syn/gen_pcf.py`, both Pico scripts against chip models in `pico_mock.py`, `flash.sh` with a stub mpremote).

## Building and checking
    tools/fetch_wad.sh platform/heichips/doom/doom1.wad   # once: the shareware WAD (the build reads it from there)
    make -C platform/gf180/doom [PAL=0|1] [MARCH=rv32i_zmmul|rv32i]   # doom-full.bin = code + doom1-min.wad (from platform/heichips/doom/doom1.wad)
    make -C platform/gf180/doom emu         # rvsim -xg: ExoTiny timing, gf180 periph decoded, frames in emu/
    make -C platform/gf180/doom text-layout # retrain this MARCH's layout (after code changes; TEXT_LAYOUT=/dev/null = link order)
Every link checks the image (libgcc included): no `div`/`divu`/`rem`/`remu` (the nb core has no divide and does
not trap them) and all code below `CODE_LIMIT` = 256 KB (the I-cache's cached range); `make elf-check` repeats it.
The LCD frames (rvsim `-xg -m <I_FinishUpdate> -K <gametic> -H`) equal the HeiChips build's frame for frame with
`PAL=0` and `PAL=1`, with either `MARCH`. `-xg` uses ExoTiny timing: its cycle counts are not the gf180 core's.
