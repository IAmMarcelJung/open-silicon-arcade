# PAD_UART: game pad -> SoC over UART (Wolf3D + Doom)

An external bridge MCU (Pico) reads a SNES pad and sends its state to the SoC UART RX (SER_RX, breakout J2 pin 3).
Bridge firmware (USB SNES pad on a Raspberry Pi Pico, CircuitPython), parts and wiring:
[`platform/greyhound/pad_bridge/`](../platform/greyhound/pad_bridge/README.md).
Works for both pad types: original 7-pin SNES pad (bridge reads latch/clock/data) or USB SNES-style pad (USB host
bridge maps HID buttons to the same mask). The SoC side never knows which.

## Line
- 8N1, 115200 baud (tested on silicon). SoC: EF_UART oversample 8, prescaler
  F_CPU/(115200*8)-1 = 26 -> 115741 baud at 25.000 MHz (+0.5 %), fine.
- Bridge drives TX idle-high BEFORE the SoC boots (undriven line = BRK through the 10k pull-down R7).

## Packet (4 bytes)
| byte | value |
|---|---|
| 0 | SYNC = 0xA5 |
| 1 | mask bits 0..7 |
| 2 | mask bits 8..15 (upper nibble = 0, reserved) |
| 3 | CRC-8 over bytes 1..2 (poly 0x07, init 0x00, no reflect, no xor-out) |

Mask = 16-bit SNES shift order, bit i = i-th bit clocked out after latch, 1 = PRESSED (wire is active-low:
bridge inverts):

| bit | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12..15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| button | B | Y | Select | Start | Up | Down | Left | Right | A | X | L | R | 0 (reserved) |

Receiver accepts a packet only if SYNC matches, byte 2 upper nibble is 0 and the CRC matches; otherwise it drops
one byte and hunts for the next SYNC (self-resync; the nibble rule rejects the false SYNC case mask_lo = 0xA5).

## Timing
- Bridge sends a packet on every mask change (after its own debounce, poll >= 120 Hz) and a keepalive every 50 ms
  (20 Hz) when nothing changed. Load ~ 80 B/s at idle.
- RX timeout: no valid packet for 200 ms -> all buttons released (unplugged bridge / broken line).
- FIFO: EF_UART RX FIFO = 16 B = 4 packets. Drain at least every ~150 ms (keepalive) and keep human-rate changes in
  mind: Wolf3D drains per frame (~60 ms) -> fine. Doom frame ~285 ms -> drain from a periodic IRQ (audio tick) or
  per tic in the game loop; else overruns are frequent (handled, but adds up to one keepalive of latency).
- (A 50 Hz keepalive was tried: works, but 16 B FIFO = 80 ms at 50 Hz -> Doom must drain from an IRQ.
  The bridge uses 20 Hz: change `KEEPALIVE_S` in the bridge only, the SoC side does not care.)

## Shared code (every platform)
- `common/pad_proto.h`: button bits and the byte-fed packet decoder (SYNC hunt, CRC, resync from a misframed
  packet's bytes): Greyhound `pad_uart.c` polls its FIFO into it, DI-OWAS `platform/di-owas/uart_input.c` feeds it
  from the UART RX interrupt.
- Button maps: Doom `common/doom/pad_doom.c` (Greyhound `i_pad.c`, DI-OWAS `i_input.c`), Wolf3D
  `common/wolf3d/pad_wolf.h` (Greyhound `sdl_shim.cpp`, DI-OWAS `wolf_input.cpp`).

## SoC driver (common/pad_uart.c/.h)
- `pad_init()`: prescaler, RX enable, flush. `pad_poll()`: drain FIFO, parse, update state; call per frame/tic or
  from an IRQ. `uint16_t pad_state(void)`: current mask (0 after timeout). `pad_errors()`: counters (CRC, OR, FE, BRK).
- EF_UART HW bug: RX_FIFO_LEVEL is 4 bits for a 16-deep FIFO -> a FULL FIFO reads level 0; RIS bits are sticky
  until written to IC. Driver: level 0 + RXF still set after its IC = 16 bytes. Overrun drops the NEW byte, so the
  FIFO holds an older contiguous run: parsed, then SYNC re-hunt (no flush, never blocks, never sticks; worst case
  stale state until the next keepalive). BRK (line held low: bridge off, R7 pull-down) -> all released at once.
- rvsim: `-u` RX model injects a byte stream (file with timestamps) -> tests for parse, resync, timeout, overrun.
- Games: build knob `PAD=1` (default 0, the Wolf3D `BOARD_WIRING=v4*` images set it). PAD=0 = identical binary. Input is ignored during
  demo/timedemo playback (fps runs unaffected).

## Button map
Wolf3D: D-pad move/turn, A fire, B use, Y run, L/R strafe, Start = Esc/menu, Select = next weapon (No in prompts),
menus: D-pad + A = Enter, B/Start = back. Doom: same layout, but X = next weapon and Select = automap.

## SER_RX sharing
Board RP2040 GPIO8 and the bridge TX share SER_RX (both push-pull).
- 1 kohm series resistor in the bridge TX wire (an accidental overlap gives bad bytes, no damage).
- Pad mode: board scripts set GPIO8 to input (high-Z) and must not drive it idle-high (knob, default off = bench
  behaviour unchanged).
- RULE: the bridge TX wire stays UNPLUGGED during boot experiments and all bench runs. With the SoC off the bridge
  back-powers the SoC IO ring through the RX pad (~2.5 mA through 1 kohm). Plug it in only for play / pad tests.
