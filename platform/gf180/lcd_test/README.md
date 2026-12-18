# gf180 LCD pass-through test

First picture on the LCD through the gf180 fabric, before Doom: checks the wiring, the display and the pin order.
The bitstream is wires only (no clock): RP2040 GPIOs in, Doom's LCD pins on J13 (Bank3) out, every other pad high-Z.
The RP2040 runs the ILI9341 itself (SPI1) with Doom's settings from `../doom/lcd.c`: MADCTL `0x28` (landscape, BGR),
COLMOD `0x55` (RGB565). **Board: the picture matched `expected.png` on chip 1 (2026-12-07, 4 MHz SPI) and on a second die
(2026-12-16).**

Display: KMRTM28028-SPI (ILI9341, 320x240, SPI only). LED and VCC on 3.3 V (J13.12 / J13.6), MISO and touch not wired.

| signal | RP2040 | fabric pad in | fabric pad out | J13 (Bank3) | model wire |
|---|---|---|---|---|---|
| SCK | GP10 (SPI1 SCK) | fpga[45] | fpga[40] | J13.7 | 15.9 ns |
| MOSI (LCD SDI) | GP11 (SPI1 TX) | fpga[44] | fpga[41] | J13.1 | 23.8 ns |
| D/C | GP12 | fpga[43] | fpga[39] | J13.2 | 23.9 ns |
| CS# | GP13 | fpga[42] | fpga[35] | J13.4 | 19.7 ns |
| RESET# | GP8 | fpga[47] | fpga[37] | J13.3 | 19.8 ns |

Bitstream `bitstreams/gf180/lcd_test-68c488a2/lcd_test.bit` (sha256 `68c488a2`, md5 `eaca4882`), rebuilt byte for
byte by `bitstreams/gf180/build.sh lcd_test-68c488a2`. Wire delays: sum of the routed pips in the tt3v30 model (on
chip 1 the tt3v30 model was within 1-3 % of silicon, `../skew2_test/README.md`). SCK leads MOSI by ~8 ns: no issue at
a few MHz.

## Run
    platform/gf180/lcd_test/run.sh            # SPI 4 MHz; MPREMOTE="mpremote connect PORT resume" if needed
    platform/gf180/lcd_test/run.sh 500000     # slow fallback (lcd_test.BAUD_SLOW); at most 10 MHz (ILI9341)
`run.sh` streams `../pico/gf180_board.py`, `pico/lcd_test.py` and the bitstream over USB (`mpremote mount`). The
loader holds RESET# low, CS# high, SCK / MOSI / D/C low while the fabric is configured; then RESET# pulse, 120 ms,
SWRESET, 120 ms, SLPOUT, 120 ms, MADCTL, COLMOD, DISPON, one full frame. It prints `LCD test picture sent, SPI 4.00
MHz, <n> ms`. From the REPL with the three files on the Pico: `import lcd_test; lcd_test.run()`.

## Expected picture
![expected](expected.png)

`expected.png` (320x240) is what the panel shows when everything is right, seen with the long side horizontal:

- white border, 2 px, on all four sides (the outer columns and rows reach the glass);
- black band at the top with `TOP LEFT` in white, readable (not mirrored), in the top left corner;
- 8 colour bars, left to right: white, yellow, cyan, green, magenta, red, blue, black;
- 4 ramps, top to bottom: red, green, blue, grey; each dark on the left, full on the right, in 32 smooth steps.

| on the panel | cause |
|---|---|
| white only (backlight) | no commands arrive: wiring, CS#/RESET# order, bitstream not loaded (fpga_busy) |
| noise / garbage | SCK and MOSI swapped, or a bad wire: try `run.sh 500000` |
| right shape, wrong place / some pixels shifted | D/C wrong (J13.2) or bits lost: try the slow rate |
| `TOP LEFT` mirrored or upside down, or picture portrait | MADCTL / panel orientation: Doom's frame would be wrong the same way |
| red <-> blue and yellow <-> cyan swapped | the panel is RGB, not BGR: Doom's colours would be swapped too |
| ramps with jumps instead of smooth steps | byte order or a stuck MOSI bit |

## Tests without a board
    platform/gf180/lcd_test/sim/run_tests.sh <outdir>
`tb_lcd_test.sv` (iverilog, RTL: each input reaches its pin alone, unused pads high-Z) and `pico_mock.py`
(`pico/lcd_test.py` + `gf180_board.py` against an ILI9341 model: pins held during the load, reset and start-up delays,
Doom's MADCTL / COLMOD, one full frame, bars, ramps, border, text). The model's frame must equal `expected.png`.
Pins: `syn/gen_pcf.py > syn/lcd_test.pcf` (pad map in `../tools/gf180_pads.py`).
