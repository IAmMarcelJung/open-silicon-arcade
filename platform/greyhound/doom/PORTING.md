# How the Doom port works

Doom on Greyhound v1 (CV32E40X + FABulous eFPGA) is built from the engine fork in
[`engines/doom_riscv`](../../../engines/doom_riscv), a fork of [smunaut/doom_riscv](https://github.com/smunaut/doom_riscv).
Build options and board use: [`README.md`](README.md). Optimisation steps with measurements: [`perf/PERF.md`](perf/PERF.md).
How the port got here: [`docs/HISTORY.md`](../../../docs/HISTORY.md).

## Boot and entry point

- The CV32E40X fetches the vector table at flash 0 and jumps to `_start` at 0x80 (`../start.S`, shared with Wolf3D).
  `_start` copies the hot code and data (`.sram_text`) into SRAM, resets the PSRAM to SPI, copies `.data` and zeroes
  `.bss` in PSRAM, then calls `main`.
- `main` (`i_main.c`) sets the PSRAM bus mode (QPI by default), loads the fabric bitstream embedded in the firmware
  through `REG_BITSTREAM` (`../../../common/fb.c`, with resync, hash check and retry from `../../../common/fab_cfg.c`),
  checks the framebuffer, starts the on-screen console (`../../../common/fbcon.c`), optionally shows the boot menu
  (`MENU=1`) and calls `D_DoomMain`.
- Memory: code and the WAD in the 4 MB boot flash (XIP), `.data`, `.bss`, screens and the zone heap in the 2 MB
  PSRAM (`I_ZoneBase` takes what `_sbrk` has left minus a newlib malloc reserve), stack, palette map and the hot code
  and data picks (`sram_text*.ld`) in the 8 KB SRAM. With `CODE_STORE=fabric` most code runs from the fabric
  I-cache window instead (README "Code in the fabric I-cache window").

## Video

The CPU writes pixels into a framebuffer inside the fabric design, which scans it out to VGA (or an SPI LCD with
`VIDEO_OUT=lcd|lcd-lean`). The default design is `vga_framebuffer_periph` (160x120, 1 byte/px, dithered RGB222),
the board default image uses `icache_fb_p8di3` (same framebuffer plus I-cache and audio). Pinned bitstreams:
[`bitstreams/greyhound`](../../../bitstreams/greyhound). `i_video.c` maps Doom's 320x200 to 160x120
(fullscreen, `VIDEO_FLAGS=` gives a 160x100 letterbox). The engine draws only the shown pixels (low detail, shown rows).
With `FB_RENDER=1` it draws straight into the fabric framebuffer, otherwise `I_FinishUpdate` copies `screens[0]`.
There is no vsync, so frames can tear.

## WAD

`make` strips the shareware `doom1.wad` (`tools/strip_wad.py`) and appends it to `doom.bin` at `WAD_FLASH_OFFSET`
(`greyhound_v1.h`, set by the Makefile): 0x60000 without sound, 0x30000 with `SOUND=1` (`SND_LAYOUT=c`), 0x50000 with
`SND_LAYOUT=flash`. `libc_backend.c` serves it as the read-only file `doom1.wad` from the memory-mapped flash
(`../../../common/libc_rofs.c`). `WAD_XIP` and `WAD_FAB` keep chosen lumps in flash or in the fabric window instead of
the zone.

## Timer, sound and input

- `I_GetTime` (`i_system.c`): 35 Hz tics from the `rdcycle` counter (`CYCLES_PER_TIC` = `F_CPU` / 35, 32-bit wrap
  handled). `F_CPU` defaults to 25.175 MHz, the VGA pixel clock.
- Sound (`SOUND=1`): `i_sound_pwm.c` replaces the fork's `riscv/s_sound.c`. 8 mono channels are mixed in a fabric
  interrupt handler in SRAM and sent to the fabric audio block (PWM or I2S, `AUDIO_OUT`). Samples are read in place
  from the WAD in flash. No music. Without `SOUND=1` the fork's silent `riscv/s_sound.c` is linked.
- Pad (`PAD=1`): `i_pad.c` polls a SNES pad bridge on UART RX once per tic from `I_StartTic`
  ([`PAD_UART.md`](../../../common/PAD_UART.md)). Without it Doom runs its demo loop.

## Differences from upstream doom_riscv

- Platform layer here instead of the fork's `src/riscv` files: `i_main.c`, `i_system.c`, `i_video.c`,
  `libc_backend.c`, `start.S`, the linker scripts and the generated shareware `d_main.c` (`tools/shareware_d_main.py`,
  upstream hard-wires the retail WAD).
- Engine changes in the fork, each behind a build switch: drawing only the shown pixels, rendering into the fabric
  framebuffer, lumps read in place or from the fabric window, placement hooks for hot code and data in SRAM, faster
  drawers and fixed-point helpers, frame and phase strobes for timing, and `NO_SAVELOAD` (no writable files).
- Build: `riscv-none-elf-gcc`, `-march=rv32imac_zicsr_zcb_zcmp_zba_zbb_zbs` (Zc and Zb of the CV32E40X), `-O2 -flto`.
