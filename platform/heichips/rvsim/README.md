# rvsim with the FazyRV ExoTiny modes (HeiChips 2025)

This is the Greyhound rvsim ([`../../greyhound/sdk/tools/rvsim`](../../greyhound/sdk/tools/rvsim/README.md): base
options, profiling, what-ifs) plus cycle modes for the FazyRV ExoTiny SoC. `rvsim` without arguments lists the base
options. `make -C platform/heichips/doom emu|profile|text-layout` builds and runs it (`../doom/doom.mk`: `EMU_MAP`
selects the map, `EMU_OPTS` adds options). `platform/gf180/doom` uses it through the same `doom.mk`.

| option | models |
|---|---|
| `-x` | ExoTiny timing on the Greyhound map: per instruction class fetch-to-fetch cycles from RTL traces (uncached QSPI word fetch + 4-bit serial execute) |
| `-xm` | `-x` + the ExoTiny address map (QSPI flash and PSRAM, regs, SPI master with the LCD) |
| `-xc` | M4 fabric multiply unit (CCX custom instruction, RTL in [`../fabric/m4/rtl/`](../fabric/m4/rtl/)) |
| `-xt` | M4 fabric tic counter on GPI (`EXO_TIME=2`, [`../fabric/m4/rtl/tic_counter.sv`](../fabric/m4/rtl/tic_counter.sv)) |
| `-xu` | prints each UART byte with its cycle (calibration) |
| `-xg` | `-xm` with the gf180 lean SoC periph (LCD SPI with byte writes, gpo, palette port, debug-SPI console). Functional only: no gf180 cycle timing |

Tools: `hashcmp.sh` (frame-hash check of two builds), `profile.py` (same as Greyhound's), `callers.py` (calls per
frame by caller from `-C`), `calib/run.sh` (ExoTiny RTL benchmark kernels, rvsim `-xu` cycles against the RTL counts).
