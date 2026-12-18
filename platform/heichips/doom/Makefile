# Makefile — Doom for FazyRV ExoTiny (HeiChips 2025). Engine = engines/doom_riscv (fork) with the switches
# FIXEDMUL_EXTERN (soft_math.c), ROW_TABLES, COL_UNROLL_PERIOD.
#   make                 # doom-full.bin = code at 0 + doom1-min.wad at WAD_FLASH_OFFSET
#                        # (doom1-min.wad = doom1.wad stripped; tools/fetch_wad.sh platform/heichips/doom/doom1.wad)
#   make emu [EMU_MS=]   # rvsim -xm: frames in emu/, s/frame at the I_FinishUpdate marker
#   make profile         # + cycles per function and soft-math calls per frame -> emu/
#   EXO_CCX=1            # m4 fabric multiply via CCX (rvsim needs -xc: EMU_OPTS=-xc)
#   EXO_TIME=1           # rdcycle time (rvsim only; v1-style real-time tics) instead of singletics
#   EXO_TIME=2           # m4 fabric tic counter on GPI (rvsim needs -xt: EMU_OPTS=-xt)
include doom.mk
