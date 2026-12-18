# Wolfenstein 3D on greyhound_v1 (feasibility port)

Wolf4SDL by Moritz "Ripper" Kroll et al. (engine fork `../../../engines/wolf4sdl`: mozzwald/wolf4sdl 5387b99 +
the Greyhound port commits; id Software's Wolf3D source, GPL-2.0-or-later, see `../../../NOTICE`) on
the CV32E40X. Board images: `make board BOARD_WIRING=...` (sound, pad, palette / fabric code window per design,
50.35 MHz fb444h); the attract loop (title, credits, high scores, demos) runs by itself without a pad.
Fabric design headers: pinned in `../../../bitstreams/greyhound/<pkg>/`, picked per design (`FB_PKG_*`).

## Game data (not in git)
Shareware v1.4 `*.WL1` (freely redistributable shareware): put them in `WL1_DIR` (default
`data/`; `*.WL1` is gitignored). `make` builds `gen/data.pak` (VSWAP re-laid by `tools/vswap_flash.py`,
read in place from flash) and appends it at 0x100000.

## Build / run
    make                       # wolf3d-full.bin (code + data pack, 4 MB flash)
    make emu EMU_MS=300000     # rvsim, frames in emu/
    make profile PROF_START_MS=100000 PROF_END_MS=300000
    tools/variant.sh NAME SRAM_LD W_SCREEN [make args]   # s/frame over demo frames 150..500 (rvsim -M)
    tools/ref_images.sh        # byte-identity gate: every board image vs its reference sha256

Knobs: `RAY_STEP` (2 = rays for the shown columns only), `SRAM_TEXT_LD` (hot sections in SRAM),
`DEMOTEST=1` (skip title pages), `FRAME_MARK=1` (rvsim frame timing, not for silicon), `PSRAM_MODE`.

## Changes to upstream
- `wl_draw.cpp`: AsmRefresh / VGAClearScreen noinline (own sections for SRAM), `RAY_STEP`.
- `id_sd.cpp` -> `sd_i2s.cpp` / `sd_null.cpp`, `id_pm.cpp` -> `id_pm_flash.cpp`; `sdl_winmain.cpp`
  and the host OPL emulator `dosbox/` not built (they stay in the engine fork, Makefile `WOLF_UNUSED`).
- SDL 1.2 subset: `sdl/`, `sdl_shim.cpp`; `compat.h` (newlib itoa clash).
