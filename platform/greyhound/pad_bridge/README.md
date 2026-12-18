# Pad bridge: USB SNES pad -> Greyhound (Wolf3D / Doom)

A separate Raspberry Pi Pico reads a USB SNES-style pad and sends its buttons to the Greyhound SoC UART RX
(protocol: [`../../../common/PAD_UART.md`](../../../common/PAD_UART.md)). The game image needs `PAD=1` (every Wolf3D
`BOARD_WIRING=v4*` image has it; Doom: add `PAD=1`).

- `code.py`: the bridge (CircuitPython). Tested pad: `081f:e401` ("USB gamepad"). A layout for the common DragonRise
  `0079:0011` pad is included but unverified (check it with `LEARN`, below).
- `pad_sniff.py`: laptop-side checker of the bridge's UART output (needs `pyserial`).

## UNPLUG RULE
The bridge TX wire (to breakout J2 pin 3) stays **unplugged while you flash, boot-test or power-cycle the board**.
With the SoC off, the bridge would power the SoC IO ring through the RX pad. Plug it in only to play.

## Parts
- Raspberry Pi Pico (RP2040) or Pico 2 (RP2350), not the Greyhound main board's own RP2040.
- USB-A breakout board (female socket) for the pad, 1 kohm resistor, jumper wires (keep D+/D- short, < 10 cm).
- Power: the Pico's micro-USB (USB charger or laptop). It also powers the pad.

## Wiring
| Pico pin | Pico name | goes to | note |
|---|---|---|---|
| 21 | GP16 | USB-A breakout D+ | direct wire |
| 22 | GP17 | USB-A breakout D- | direct wire (must be D+ pin + 1) |
| 40 | VBUS | USB-A breakout VBUS (5 V) | 5 V from the Pico's micro-USB |
| 38 | GND | USB-A breakout GND | |
| 1 | GP0 (UART0 TX) | 1 kohm -> Greyhound breakout **J2 pin 3 (SER_RX)** | unplug rule above |
| 3 | GND | Greyhound breakout **J2 pin 1 (GND)** | |

J2 is the 3-pin "UART" header on the breakout board: pin 1 GND, pin 2 TX, pin 3 RX. The bridge never powers the
Greyhound board: only TX (through 1 kohm) and GND go there.

## Flashing the bridge (once)
1. Hold BOOTSEL and plug the Pico into a computer: a drive `RPI-RP2` (Pico) or `RP2350` (Pico 2) appears.
2. Download the CircuitPython UF2, version 9.2 or newer, for "Raspberry Pi Pico" (RP2040) or "Raspberry Pi Pico 2"
   (RP2350) from circuitpython.org and copy it to that drive. The Pico restarts as `CIRCUITPY`.
3. Copy `code.py` to `CIRCUITPY`. It runs at every power-on.

## Test without the Greyhound board
1. Plug the pad into the USB-A breakout and the Pico into the computer.
2. Open the Pico's serial console (`mpremote` or `screen /dev/ttyACM0 115200`). You see `pad 081f:e401 known` (or
   `UNKNOWN -> fallback layout`) and one `mask xxxx` line per button change.
3. Bits: B=0001 Y=0002 SELECT=0004 START=0008 UP=0010 DOWN=0020 LEFT=0040 RIGHT=0080 A=0100 X=0200 L=0400 R=0800.
4. Wrong or missing buttons: set `LEARN = True` in `code.py` (saved = restart), press each button, and add a table
   entry to `PADS` from the printed `report ...` lines and the pad's VID:PID (`lsusb`).
5. Optional, checks the UART output: a 3.3 V USB-serial adapter, RX <- 1 kohm <- GP0, GND <- GND, then
   `python3 pad_sniff.py /dev/ttyUSB0` prints the decoded buttons and about 20 packets/s at idle.

## Playing
1. Wire the bridge as above, but leave the TX wire (GP0 -> J2 pin 3) open.
2. Power the board and boot the game (`make -C platform/greyhound play-wolf WOLF_WIRING=...` or `play-doom`).
3. `make -C platform/greyhound/wolf3d pad-mode` (or `.../doom pad-mode`): the main board's RP2040 releases its
   GPIO8 (SER_RX) to high-Z, so it does not drive the line against the bridge. Then plug in the TX wire.
4. Power the bridge. Wolf3D: the demo runs until you press a button; Start = menu, A = select / fire, B = open doors,
   Y = run, L/R = strafe, Select = next weapon, X = "no" in prompts. Doom: see `../doom/README.md` "Pad input".
5. Before you flash or power-cycle the board again: unplug the TX wire.
