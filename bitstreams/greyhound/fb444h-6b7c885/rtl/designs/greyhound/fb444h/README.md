# fb444h — store-only fb444 for a 50.35 MHz CPU clock

Framebuffer + VGA + palette + I2S audio as `icache_fb/fb444` (register map unchanged for stores), with a
half-rate core: CPU clock 50.35 MHz, every core FF advances on `ce` (every 2nd clock): pixel clock
25.175 MHz exact, audio rates as at 25.175 MHz. Tops (pin plan v4):

| top | display | SRAMs | other |
|-----|---------|-------|-------|
| `fb444h_d1` | PmodVGA: J2 -> J3 (Bank0), J1 -> J5 (Bank1), palette SRAM | 5 fb + 1 palette | I2S2 J13 (Bank3), FRAME_MARK J6.4 (GPIO19), J6 inputs |
| `fb444h_t5` | TinyVGA in J5 (Bank1), RGB222 dither | 5 fb | same |

Build: `make TOP=fb444h_d1|fb444h_t5 [SEED=n]` (nix develop in user_designs). Sim: `make -C tb [d1|t5]`,
mutants `make -C tb mutate`.

## Bus behaviour (what firmware sees)

- **Stores only.** No framebuffer read-back. Any load (any address) returns the status word
  `[0] ready = 1, [10:8] audio status`, but see "Loads" below.
- GNT comes in every second CPU clock; after an fb write the next GNT is 2 clocks later (one fb write per
  4 clocks, so the scan-out keeps every other SRAM cycle). RVALID is the clock after the handshake.
- fb writes reach the SRAM 4 clocks after the handshake (write stage), with nothing outstanding on the bus.
- Code window (ADDR[23]) writes are ignored.

## Firmware delta (C / Wolf3D, vs fb444 at 25.175 MHz)

| knob | fb444 @25.175 | fb444h @50.35 |
|------|---------------|---------------|
| `F_CPU` | 25175000 | 50350000 (Pico clock) |
| `FABRIC_CLK_DIV` (i_sound_pwm.c AUD_RATE) | 1 | 2 (audio core runs on ce) |
| `AUD_TICK_CLKS` | 2048 | 2048 (core clocks; Fs 12.29 kHz unchanged) |
| `FB_READBACK` | 0 | 0 (required) |
| fb ready poll in `fb_init` | read ctrl | **skip** (ready after config, see Loads) |
| audio refill | IRQ (fabric_irq[1]) | IRQ, unchanged |

Loads: silicon half-rate designs failed on CPU<->fabric LOADS at every clock. fb444h
needs no load: keep the firmware free of fabric reads (status via IRQ only) until a load probe passes.

## Timing (scaled STA, 19.86 ns, silicon = fabric x1.5 + SoC x0.75)

Build with the checked seeds: `fb444h_d1 SEED=6` (worst +1.70, VGA class +3.25, 462 LC) and
`fb444h_t5 SEED=27` (worst +2.74, 430 LC). The seed spread is large (-10..+2.7 ns): nextpnr places
without a timing model, so any other seed (or RTL change) needs the scaled STA and a seed sweep again.
Rules fix (desk check 2026-11-23): paths into full-rate FFs and into the CPU irq input are one clock.
With it, t5 seed 27 FAILS: `g_aud.aud_irq` -> CPU_IRQ -> SoC is -1.95, because the irq FF is unpinned
and routes ~10 tiles up column X3. d1 seed 6 is unchanged (worst +1.70, irq +2.77). Fix options are in
the package README.
Known false endpoints: unused DSP tiles (cut in the rules), unused RegFile tiles, and unused LUT inputs
that default to a J-wire carrying a SoC signal (STA times LUT select arcs whose INIT ignores that input).

## Structure notes

- One EN and one SR net per LUT4AB tile: pinned FFs are grouped by control set (fb444h_place.py).
- ce tree: `fr_ce` (LUT4 + LUTFF, pinned in the handshake tile X9Y14) -> `ce_copy` per region; regions far
  away go through `ce_far` and `ce_relay` (`q <= !src || rst`). A plain copy of a copy is constant 0
  while the master toggle is held in reset, so its FFs would never see ce during reset.
- fb_vga `CE_COPIES=1`: one relay per original always block.
