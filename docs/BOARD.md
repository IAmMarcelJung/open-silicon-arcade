# Greyhound board: setup, wiring, flashing

This page is about the **Greyhound** boards only. DI-OWAS images are loaded by the NEORV32 UART bootloader or the
game menu (README "Building (DI-OWAS)"); HeiChips runs in simulation (`platform/heichips/README.md`). Neither uses the
RP2040, the relay or the Pmod wiring below. The gf180 board (wafer.space run 1) has its own page:
[`platform/gf180/README.md`](../platform/gf180/README.md) "Flash and start". Building the images: [`BUILD.md`](BUILD.md).

## Hardware you need (Greyhound)
- Greyhound **main board** (<https://github.com/mole99/greyhound-main-pcb>): RP2040 (runs MicroPython, programs the
  boot flash, clocks and resets the SoC) and the Pmod sockets J3 / J5 / J6 / J13 (the eFPGA GPIOs). The SoC boots
  from a 4 MB QSPI flash (W25Q32JV) and uses a 2 MB QSPI PSRAM (APS1604M).
- Greyhound **breakout board** with the chip (<https://github.com/mole99/greyhound-breakout-pcb>): supply jumpers
  J4 / J5, strap jumpers J12 / J13, UART header J2.
- Pmods for the wiring you pick (next section):
  - TinyVGA (<https://github.com/mole99/tiny-vga>), RGB222: v3, v4-p8di4f, v4h-t5; or Digilent PmodVGA (RGB444, two
    headers): v4-d1pal, v4-p4dp, v4-p8dpn, v4h-d1;
  - Digilent Pmod I2S2 (sound): every board image;
  - QSPI PSRAM Pmod for the fabric code cache: v3, v4-p8di4f, v4-p4dp, v4-p8dpn. A QSPI PSRAM Pmod with direct
    chip select on pin 9, e.g. gatecat's qspi-soc-pmod (<https://github.com/gatecat/qspi-soc-pmod>) with an
    APS6404L (8 MB) as RAM0 and its 74AHC138 decoder (U1) not placed, U1 pads 1 -> 14 bridged.
- Optional: a USB relay to switch the SoC supplies (dcttech "USB-Relay-2", `16c0:05df`), else move the jumpers by
  hand; a logic analyzer for FRAME_MARK; the pad bridge parts (`platform/greyhound/pad_bridge/README.md`).

## Pmod sockets and GPIO banks
Each Pmod socket is one eFPGA GPIO bank of 8 pins. Pmod pins 1-4 (top row) are the bank's GPIOs n+0..n+3, pins 7-10
(bottom row) n+4..n+7; pins 5 / 11 = GND, 6 / 12 = 3.3 V.

| socket | bank | GPIO | pin 1 .. 4 | pin 7 .. 10 |
|---|---|---|---|---|
| J3 | Bank0 | GPIO0-7 | GPIO0-3 | GPIO4-7 |
| J5 | Bank1 | GPIO8-15 | GPIO8-11 | GPIO12-15 |
| J6 | Bank2 | GPIO16-23 | GPIO16-19 | GPIO20-23 |
| J13 | Bank3 | GPIO24-31 | GPIO24-27 | GPIO28-31 |

Main-board J5 (Pmod, Bank1) and J13 (Pmod, Bank3) are not the breakout's J5 (core supply jumper) and J13 (strap).

## Wiring per image (`BOARD_WIRING`)
The image and its eFPGA bitstream fix the wiring. Wolf3D: `make board BOARD_WIRING=<name>`; Doom: the matching
target in [`BUILD.md`](BUILD.md) section 5; `play-doom` = v3.

| wiring | design | J3 = Bank0 | J5 = Bank1 | J6 = Bank2 | J13 = Bank3 | clock |
|---|---|---|---|---|---|---|
| v3 (Doom board-default, Wolf3D default) | p8di3 | Pmod I2S2 | TinyVGA | PSRAM Pmod | J13.1 (GPIO24) FRAME_MARK; J13.2 / J13.3 (GPIO25 / 26) inputs | 25.175 MHz |
| v4-p8di4f | p8di4f | empty | TinyVGA | PSRAM Pmod, J6.4 (GPIO19) = FRAME_MARK | Pmod I2S2 | 25.175 MHz |
| v4-p4dp, v4-p8dpn | p4dp, p8dpn | PmodVGA header J2 | PmodVGA header J1 | PSRAM Pmod, J6.4 (GPIO19) = FRAME_MARK | Pmod I2S2 | 25.175 MHz |
| v4-d1pal | fb444_d1 | PmodVGA header J2 | PmodVGA header J1 | J6.4 (GPIO19) FRAME_MARK, other pins inputs (PSRAM Pmod not used, may stay) | Pmod I2S2 | 25.175 MHz |
| v4h-d1 | fb444h_d1 | PmodVGA header J2 | PmodVGA header J1 | as v4-d1pal | Pmod I2S2 | 50.35 MHz |
| v4h-t5 | fb444h_t5 | empty | TinyVGA | as v4-d1pal | Pmod I2S2 | 50.35 MHz |

Plain `make` Doom images (`vga_framebuffer_periph`, no sound): TinyVGA in J5 only.

Pin details (from the bitstreams' constraint files):
- TinyVGA in J5: pins 1-4 R1 G1 B1 VS, 7-10 R0 G0 B0 HS (the module's own pinout: just plug it in).
- PmodVGA: its header J2 in J3 (pins 1-4 G0-G3, 7 HS, 8 VS) and header J1 in J5 (pins 1-4 R0-R3, 7-10 B0-B3).
  The fb444 designs (v4-d1pal, v4h-d1) also accept the Pmod turned round (`PMODVGA_SWAP=1`, Doom README).
- Pmod I2S2: top row = CS4344 DAC (pin 1 MCLK, 2 LRCK, 3 SCLK, 4 SDIN), bottom row = CS5343 ADC (unused: MCLK held
  low, the rest inputs). Line out on the DAC jack.
- PSRAM Pmod in J6: pin 1 D3, 2 CLK, 3 D0, 4 A1, 7 D1, 8 D2, 9 A0, 10 A2. With the decoder bridged, pin 9 (A0)
  drives RAM0 CS# directly. In the v4 plans pin 4 (A1) carries FRAME_MARK instead (measure it on the Pmod's empty U1
  pad 2 or the J6.4 header pin). The Pmod's 3.3 V is not switched with the SoC supplies: the PSRAM keeps power and
  its QPI mode across `soc-off`, and the design's init resets it out of QPI first.
- FRAME_MARK toggles once per frame (logic analyzer, 3.3 V, GND on pin 5 of the same socket); frame timing tools:
  `platform/greyhound/doom/README.md` "FRAME_MARK".

## Straps and SoC supply (breakout)
- Straps, set by jumpers: `FPGA_MODE` (SoC GPIO2) = **high** (peripheral mode: the RP2040 feeds the bitstream) and
  `FETCH_ENABLE` (SoC GPIO3) = **high** (the CPU runs). Both jumpers go on **pins 1-2** (silkscreen "High"):

  | breakout | silkscreen | strap | pins 1-2 ("High") | pins 2-3 ("Low") |
  |---|---|---|---|---|
  | J12 | MODE | `FPGA_MODE` (pin 2) | 10 kohm R1 to the breakout 3.3 V = high | 10 kohm R2 to GND = low |
  | J13 | FETCH | `FETCH_ENABLE` (pin 2) | 10 kohm R3 to the breakout 3.3 V = high | 10 kohm R4 to GND = low |

  No other pull-up or pull-down sits on these nets (breakout or main board): without a jumper the strap floats, so
  always fit both. The pull-ups hang off the breakout's switched 3.3 V (after J4), so the straps read low while the
  SoC is off. The main board's RP2040 (U6) has them on its GPIO2 / GPIO3 and only reads them (`soc-on` / `boot` use
  `FETCH_ENABLE` as the "SoC powered" signal). Breakout header J1 carries `FPGA_MODE` (pin 1), `FETCH_ENABLE` (2),
  `CONFIG_BUSY` (3) and `CORE_SLEEP` (4).
- Supplies: J4 pins 2-3 = 3.3 V (SoC IO pads + 1.2 V LDO input), J5 pins 2-3 = 1.2 V core (LDO output). Pin 1 of J4 /
  J5 is GND: never connect it. Jumpers fitted = SoC powered.
- The RP2040 programs the boot flash only while the SoC is **unpowered** (the SoC's flash pads go high-Z, the flash
  chip stays powered). So every flash cycle is: SoC off -> program -> SoC on -> boot.

### By hand (jumpers)
    make -C platform/greyhound/doom soc-quiesce   # Pico pins safe: reset low, clock off, the rest high-Z
    # pull J4 + J5 jumpers, then:
    make -C platform/greyhound/doom flash-img FLASH_FILE=doom-full.bin
    make -C platform/greyhound/doom soc-quiesce   # again before refitting
    # wait at least 10 s with the SoC off, refit J5 then J4, then:
    make -C platform/greyhound/doom boot          # F_CPU=50400000 for the v4h images (see "Clock" below)

### With the USB relay (`make soc-off` / `soc-on`, `play-doom` / `play-wolf`)
Wiring: relay channel 1 (COM + NO) across J4 pins 2-3, channel 2 (COM + NO) across J5 pins 2-3, jumpers removed.
Relay idle or unpowered = SoC **off**; the SoC powers up only on `soc-on`. Host tool: `sudo apt install usbrelay`;
your user needs access to the HID device (`plugdev` group or a udev rule for `16c0:05df`). Several relay boards:
`SOC_RELAY_ID=<id>` (`platform/greyhound/sdk/board/soc_power.sh detect`).
`soc-off` quiesces the Pico's SoC pins (reset low, clock stopped, the rest high-Z), switches IO then core off,
checks that the `FETCH_ENABLE` strap line went dead, and parks reset and the flash / FPGA bus LOW for the off time.
`soc-on` waits until the SoC has been off for at least 10 s (shorter off times left the fabric configuration stuck
on the bench), releases the parked pins, switches core then IO on, checks the strap line and holds the SoC in a
clocked reset for `boot`. `boot` refuses to start while the strap line reads off.

## RP2040 setup (MicroPython)
1. Flash MicroPython **1.23 .. 1.29** for the Raspberry Pi Pico (<https://micropython.org/download/RPI_PICO/>) onto
   the main board's RP2040 in BOOTSEL mode: hold button **SW3 ("BOOT")** while you plug in the main board's USB (or
   while you reset the RP2040), then copy the UF2 to the `RPI-RP2` drive. SW3 pulls the RP2040 boot flash's CS
   (`QSPI_SS`) to GND through 1 kohm (R14). The RP2040 has no reset button: its RUN pin is on the 2-pin header **J10**
   (pin 1 GND, pin 2 RUN, 10 kohm pull-up R36); shorting J10 resets it. Button **SW2 ("RESET")** next to SW3
   is the Greyhound SoC's reset, not the RP2040's: it pulls `project_rst` (also driven by RP2040 GPIO1) to GND
   through 1 kohm (R13).
2. Host tools: `pip install mpremote mpy-cross==<the same version as the board's MicroPython>`. `utils.py` goes onto
   the RP2040 precompiled (`.mpy` format 6.3, armv6m): `make -C platform/greyhound/doom push-utils` (`soc-off`, `soc-on`,
   `flash-img` and `fw-probe` do it first).
3. Check: `mpremote` opens the board's REPL.
4. Optional: `make -C platform/greyhound/doom push-main` installs `sdk/board/main.py`, which boots the SoC at every
   RP2040 power-up (it does not boot with the SoC rail off); `pico-main` hard-resets the RP2040 to run it.

## Flash and boot
    make -C platform/greyhound play-doom                        # board-default (v3): build, soc-off, flash, soc-on, boot
    make -C platform/greyhound play-wolf WOLF_WIRING=v4-p8di4f  # Wolf3D board image for that wiring

Single steps (in `platform/greyhound/doom` or `.../wolf3d`): `soc-off`, `flash-img FLASH_FILE=<image>`, `soc-on`,
`boot` (`F_CPU=<Hz>`), `fw-probe` (boot and watch `config_busy` / `core_sleep`), `soc-status`, `flash-reset`
(flash software reset, SoC off).
- Images start at flash address 0 and must end below the settings record at `0x3FF000` (4 MB flash; the last 4 KB
  sector, `common/CONFIG.md`). `flash-img` rewrites only the sectors the image covers, so the record survives.
  `make set-volume VOL=n` in the game's directory writes it where that build reads it; for a combo pass the same
  `FLASH_SIZE` as for the image (`8388608` / `16777216`).
- Combo images (`BUILD.md` section 5) need a flash chip of at least their size (8 or 16 MB).
- Clock: the RP2040 drives the SoC clock. From 30 MHz up it runs its own clock at exactly 4x (or 2x) the SoC clock,
  so only frequencies with an RP2040 PLL setting work: the v4h images (built for 50.35 MHz) boot with
  `F_CPU=50400000` (4 x 50.4 = 201.6 MHz is a PLL point, 4 x 50.35 is not; +0.1 %; not yet run on a board).
  Wolf3D picks that clock itself for `BOARD_WIRING=v4h-d1|v4h-t5` (`boot`, `soc-on`, and `play-wolf WOLF_WIRING=...`);
  Doom needs `F_CPU=50400000` on the `boot` line.

### Back up and restore the boot flash
Before the first flash on a board whose flash content matters. SoC off first; in the image's directory
(`platform/greyhound/doom` or `wolf3d`, after building the image):

    make soc-off flash-backup              # flash-backup.bin (git-ignored); BACKUP=<file> for another name
    # restore later (SoC off):
    make soc-off flash-restore             # programs BACKUP back

`flash-backup` saves exactly the 4 KB sectors flashing `FLASH_FILE` (the image) would erase; `flash-restore`
programs the backup, which restores them (sdk/pico.mk, recipes as greyhound-ihp-v1's pico.mk).
These two targets are not yet run on a board.

## Game pad
USB SNES pad through a separate Pico: [`platform/greyhound/pad_bridge/`](../platform/greyhound/pad_bridge/README.md)
(protocol: `common/PAD_UART.md`). Images need `PAD=1`.
