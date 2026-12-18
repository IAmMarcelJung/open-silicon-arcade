# HeiChips 2025: Doom on FazyRV ExoTiny

Doom for the FazyRV ExoTiny SoC on the HeiChips 2025 chip (IHP SG13G2; RV32I bit-serial core, QSPI flash + PSRAM,
SPI LCD), with a small eFPGA design (M4) that adds a multiply unit (CCX custom instruction) and a tic counter.
**Simulation only, not run on silicon** (chip and board not brought up yet).

| build (rvsim -xm, singletics demo) | s/frame | fps |
|---|---|---|
| soft multiply (quarter-square tables), 25 MHz | 1.148 | 0.87 |
| `EXO_CCX=1` (M4 fabric multiply), 25 MHz | 1.014 | 0.99 |
| `EXO_CCX=1`, 50 MHz | 0.523 | 1.91 |

## Layout
| path | what |
|---|---|
| `doom/` | board layer: `start.S`, `exotiny.ld`, `i_*.c`, LCD over the ExoTiny SPI master (`lcd.c`, `video_out.h`), newlib backend, `soft_math.c` (FixedMul / `__mulsi3` without M), `ccx.h` (M4 multiply), `vsim/` (Verilator run of the taped-out RTL); `doom.mk` = the build, shared with `platform/gf180/doom` |
| `rvsim/` | rvsim with the ExoTiny timing modes (`-xm` map + timing, `-xc` CCX unit, `-xt` fabric tic counter, `-xg` = `-xm` with the gf180 SoC periph: byte LCD SPI, gpo, palette port, debug-SPI console); `hashcmp.sh` = frame-hash check of two builds |
| `fabric/m4/` | M4 fabric design (`fabric/`), CCX multiply + tic RTL (`rtl/`), unit benches (`unit/`), full-chip sim (`sim/`) |
| `fabric/m2/tools/` | fabric tools M4 uses: tile RTL generator for the full-chip sim, nextpnr seed / pin search |
| `fabric/fetch_upstream.sh` | clones the HeiChips sources the fabric build and RTL sims need (not part of this repository) |

## Engine
The engine is `engines/doom_riscv`. ExoTiny builds set three feature switches: `FIXEDMUL_EXTERN` (FixedMul from
`soft_math.c`), `ROW_TABLES` (no run-time divides in the row mapping, `r_rows.c`), and `COL_UNROLL_PERIOD`
(column drawer unrolled over the 1-2-2 row steps). Other chips leave them off. `FixedDiv` uses the engine's
shift-subtract divide (`FIXEDDIV_SHIFT`, default on cores without a divide instruction; same quotients as the
64-bit libgcc division, host check `doom/tests/fixeddiv_test.c`).

## Building
    tools/fetch_wad.sh platform/heichips/doom/doom1.wad     # shareware DOOM1.WAD; the build strips it to doom1-min.wad
    make -C platform/heichips/doom [EXO_CCX=1] [EXO_TIME=2]  # doom-full.bin = code + WAD for the 16 MB flash
    make -C platform/heichips/doom emu [EMU_OPTS=-xc]        # rvsim -xm (frames in emu/)
    platform/heichips/rvsim/hashcmp.sh <ref dir> <new dir>   # same frames? (dirs with doom.elf + doom-full.bin)
    platform/heichips/fabric/fetch_upstream.sh               # before the fabric build, m4/unit, m4/sim, doom/vsim
    make -C platform/heichips/fabric/m4/fabric               # in the tapeout's user_designs nix-shell
`EXO_TIME=2` reads time from the M4 tic counter (rvsim `-xt`). This is the real-time demo, not the benchmark.

## Upstream (referenced, not copied)
- HeiChips/heichips25-tapeout `000939efd136a9b56b2cfd84ae67a1d7d8b9b803` (Apache-2.0): chip top, fabric macro, FABulous tiles.
  `fabric/m4/fabric/makefile.include` is adapted from its `user_designs/makefile.include`.
- HeiChips/heichips25-fazyrv-exotiny `4c1aee8eefc89ea84d3aee82c92389309357f5e2` (Apache-2.0) with FazyRV-ExoTiny
  `3dd0beb` (meiniKi, branch heichips25_ccx): the SoC RTL. FazyRV and ExoTiny RTL files are MIT (SPDX headers).
