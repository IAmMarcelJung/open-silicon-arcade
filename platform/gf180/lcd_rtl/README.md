# gf180 LCD RTL test

The fabric drives the LCD with Doom's own LCD block: `gf_periph` (PAL = 1, the file of the Doom package
`bitstreams/gf180/doom_dec-1dee29ee/rtl/gf_periph.sv`, not a copy) behind a small sequencer that stands in for the CPU.
The pass-through test (`../lcd_test`) checked the wires and the panel with the RP2040 as the SPI master; this one checks
the fabric's side of Doom's display path (byte SPI, D/C and CS by gpo, palette RAM, pixel bytes) without the QSPI Pmod.
**Board (chip 1): the CRC check passes up to a clock period of 122-123.5 ns (8.10-8.20 MHz)**, the tt3v30 model
(8.30 MHz) is 1-2.5 % optimistic for it (`../skew_test/README.md`, `../bounce/README.md`).

## Design
`rtl/lcd_rtl_seq.sv` writes to `gf_periph` exactly as Doom's SoC does: a periph write starts only while `spi_busy` = 0
and its strobe comes 4 clk later (`nb_seq`). Microcode, in Doom's order and with Doom's values (`../doom/lcd.c`):

1. LCD reset released with the design reset (`cpu_rst_n` = LCD RESET#, as Doom), wait;
2. SWRESET, wait, SLPOUT, wait, MADCTL `0x28` (landscape, BGR), COLMOD `0x55` (RGB565), DISPON
   (waits = 76800 x 64 clk: 865 ms at 125/22 = 5.68 MHz, still >= 120 ms at 40 MHz);
3. 256 palette entries into the palette port (address, hi, lo per entry, as `I_SetPalette`);
4. CASET / PASET full screen, RAMWR, clear to black with raw bytes (as `lcd_init`);
5. then forever: CASET / PASET / RAMWR, the test picture as one palette index per pixel (as Doom's frames).

The D/C changes are gpo writes, CS# stays low (gpo `dbg_sel` = 0), as in Doom. Inside the fabric, a CRC-16
(CCITT, init FFFF) of every LCD bit ({D/C, SDO} at each SCK rise, after `gf_periph`'s registers) goes to the RP2040 on a
UART (GP9, clk / 16 baud) once per segment: start-up + clear, then each picture frame. `pico/lcd_rtl_crc.py` holds the
expected values (`sim/lcd_rtl_model.py crc-table`), so the Pico tells "the fabric sent exactly the right bits" without a
camera. Report: `A4 | kind` (0 start-up, 1 frame), frame number (8 bits), CRC lo, CRC hi, `5A`.

| signal | fabric pad | where | as Doom |
|---|---|---|---|
| LCD SDI (MOSI) | fpga[41] | J13.1 Bank3 | yes |
| LCD D/C | fpga[39] | J13.2 Bank3 | yes |
| LCD RESET# | fpga[37] | J13.3 Bank3 (= `cpu_rst_n`) | yes |
| LCD CS# | fpga[35] | J13.4 Bank3 | yes |
| LCD SCK | fpga[40] | J13.7 Bank3 | yes |
| `cpu_rst_n` (in) | fpga[45] | RP2040 GP10 | yes |
| debug SPI SCK / SDO / SEL (LCD mirror) | fpga[44] / [43] / [42] | RP2040 GP11 / GP12 / GP13 (inputs) | yes |
| status UART TX | fpga[46] | RP2040 GP9 (UART1 RX) | test only |

Clock: RP2040 PWM on GP0, 125 MHz / even N. Every other pad high-Z. Wiring of J13: `../lcd_test/README.md` (same LCD,
same pins).

Bitstream `bitstreams/gf180/lcd_rtl-37ccec6e/lcd_rtl.bit` (sha256 `37ccec6e`, md5 `c416b14c`), rebuilt byte for byte by
`bitstreams/gf180/build.sh lcd_rtl-37ccec6e`. 461 / 480 LC, 1 / 6 GF_SRAM (the palette). nextpnr Fmax 8.30 MHz with the
tt3v30 model (seed 6, best of 12: 6.49 .. 8.30 MHz) = LCD SCK 4.15 MHz (SCK = clk / 2). The worst paths (~120 ns) are the
reset release fan-out, `spi_busy` into the sequencer state and `gf_periph`'s own palette SPI counter: the test's limit is
about the limit of Doom's LCD logic in this fabric. At 125/22 = 5.68 MHz SCK is 2.84 MHz.
A frame is 2996265 clk (39 clk per pixel, as Doom's palette pixel write): 0.527 s/frame = 1.90 fps at 5.68 MHz.

## Run
    platform/gf180/lcd_rtl/run.sh              # 125 MHz / 22 = 5.68 MHz (Doom's first planned clock), 3 frames
    platform/gf180/lcd_rtl/run.sh 16 5         # 125 MHz / 16 = 7.81 MHz, 5 frames
    platform/gf180/lcd_rtl/run.sh sweep        # 125 MHz / 22, 20, 18, 16, 14, 12, 10 (5.68 .. 12.5 MHz)
`MPREMOTE="mpremote connect PORT resume"` if needed. `run.sh` streams `../pico/gf180_board.py`, `pico/lcd_rtl.py`,
`pico/lcd_rtl_crc.py` and the bitstream over USB (`mpremote mount`); from the REPL with them on the Pico:
`import lcd_rtl; lcd_rtl.run()` / `lcd_rtl.run(div=16)` / `lcd_rtl.sweep()`. The design reset (GP10) is held low while
loading; each clock step of the sweep resets the design (and the LCD), so every step draws from a cleared panel. After a
run the picture keeps streaming; the sweep ends back at 5.68 MHz.

Expected Pico output (`run.sh`; times from the reset release, they follow from the clock):

    config done: lcd_rtl.bit, fabric clock 5.682 MHz
      start-up + clear: CRC b1a6 OK, 3163 ms
      frame 0: CRC 9289 OK, 3691 ms
      frame 1: CRC 4872 OK, 4218 ms
      frame 2: CRC 939a OK, 4745 ms
    PASS 5.682 MHz (SPI 2.84 MHz): 527 ms/frame = 1.90 fps (clk count: 527 ms)

`run.sh sweep`: one line per clock, e.g. `PASS 7.812 MHz (SPI 3.91 MHz): 384 ms/frame = 2.61 fps (clk count: 384 ms)`; a
failing clock prints `FAIL` and the wrong reports (`CRC ... WRONG`, `TIMEOUT after n of 4 reports`, `junk bytes`).

## Expected picture
On the panel: white while in reset and ~2.6 s after (start-up waits), a black wipe top to bottom (clear, 0.57 s), then
the picture drawn top to bottom, again every 0.53 s with the frame number in the header boxes.

Frame 0 is exactly the pass-through test's picture `../lcd_test/expected.png` (bit for bit, checked in simulation):

![frame 0](../lcd_test/expected.png)

From frame 1 on, 8 green boxes on the right of the black header show the frame number in binary (MSB left, lit = 1,
counting up, wraps after 255); frame 37 = `00100101`:

![frame 37](expected_frame37.png)

- white border, 2 px, on all four sides; `TOP LEFT` readable in the top left corner;
- 8 colour bars, left to right: white, yellow, cyan, green, magenta, red, blue, black;
- 4 ramps, top to bottom: red, green, blue, grey; each dark on the left, full on the right, in 32 steps;
- every pixel comes through the palette RAM (GF_SRAM, entry = {R, G, B enable, level}): 133 of the 256 entries used.

| Pico / panel | meaning |
|---|---|
| no reports (`TIMEOUT after 0`) | design not running: configuration, clock or reset (GP10) |
| reports with the right CRCs, panel white | the fabric's bit stream is right: wires / J13 / panel (`../lcd_test` checks those) |
| reports with the right CRCs, picture wrong | bits lost between the fabric's registers and the panel: pads, wires, SCK / SDI skew at this clock |
| `CRC ... WRONG` | the fabric's LCD logic (gf_periph, palette RAM, sequencer) misbehaves: timing at this clock or a fabric fault |
| `junk bytes`, start report missing | UART / clock: the baud is the fabric clock / 16 |
| boxes stop counting | streaming stalled (the Pico would see the reports stop too) |
| `TOP LEFT` mirrored, colours swapped, portrait | as in `../lcd_test/README.md`: Doom's frames would show the same |

## Tests without a board
    platform/gf180/lcd_rtl/sim/run_tests.sh <outdir>
- `tb_lcd_rtl.sv` (iverilog: the top, `gf_periph`, a GF_SRAM model; waits shortened with `WAIT_PRE` = 2) logs every LCD
  byte, LCD reset edge and UART byte; `check.py` compares each segment's byte stream with `lcd_rtl_model.py`, the
  reports (kind, frame number, CRC = model = `pico/lcd_rtl_crc.py`), the start-up waits, and the picture an ILI9341 model
  shows after each frame (frame 0 = `../lcd_test/expected.png`); also: debug mirror = LCD pins, CS# low at every bit,
  unused pads high-Z. ~4 min.
- `pico/lcd_rtl_crc.py` is the model's current output (`lcd_rtl_model.py crc-table`).
- `pico_mock.py`: `pico/lcd_rtl.py` + `gf180_board.py` against fake machine modules and a fake fabric (reset held
  during the load, baud = clock / 16, PASS on good reports, FAIL on a wrong CRC, a missing report or junk; the sweep).

Pins: `syn/gen_pcf.py > syn/lcd_rtl.pcf` (pad map in `../tools/gf180_pads.py`).
