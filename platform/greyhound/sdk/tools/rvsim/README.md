# rvsim — Greyhound board emulator

`rvsim` runs a firmware image (RV32IMAC + Zcb/Zcmp + Zba/Zbb/Zbs) on a cycle model of the
board: XIP flash with the SoC's 8 x 32 B cache, SRAM, PSRAM behind EF_PSRAM_CTRL, UART, fabric
config and framebuffer. Fetch and bus costs are calibrated against the SoC RTL (memory and ISA test
firmware, not in this repository). `rvsim` without arguments lists all options;
`make emu|profile|dhist|frames|check-decode` (`../../emu.mk`) wrap it.

Flash chip size: `-b bytes` (power of 2, <= 16 MB, default 4 MB = W25Q32JV). Images larger than the chip are
rejected; flash addresses wrap at the chip size, as the chip ignores the upper address bits. `emu.mk` passes
the build's `FLASH_SIZE` knob (`EMU_FLASH_SIZE`).

FRAME_MARK store (`FABRIC_BASE + 0x400004`): counted (`FRAME_MARK writes`, `-M` log), never written into the
framebuffer (no alias onto fb word 1).

## What-if options

| option | models |
|---|---|
| `-I size,line,ways,hit,miss[,code_base]` | fabric I-cache (icache_fb): code window `FABRIC_BASE + 0x800000` = image bytes from `code_base` (a preloaded Pmod flash), or with `code_base` = `psram` the Pmod PSRAM at power-up (0xFF = illegal instructions) that only the image's boot copy fills (CODE_LOAD=copy), control register at `+0x400000` (read: ready, write 1: invalidate). `hit`/`miss` = cycles per bus transfer; framebuffer accesses cost `hit` too. RGB444 palette (fb444_d1, p4dp): entry i written at `+0x400400 + 4 i` (0x0RGB), ctrl word 2 `+0x400008` [0] PAL_EN; while PAL_EN is set, `-F` dumps show the fb bytes through the palette (no dither). icache_fb RTL: `-I 8192,32,1,3,162` |
| `-Y lo,hi` | with `-I`: fetches from flash `[lo,hi)` go through the fabric I-cache instead of XIP, as if that code were linked into the code window (no relink needed) |
| `-I ...,code_base,first` | early restart: the missed word arrives after `first` cycles, the rest of the line streams in (wrap order); the memory engine stays busy until the line is complete |
| `-L lines` | XIP cache lines (default 8; rev2 SoC: 16) |
| `-i size,line,ways,hit[,miss]` | chip revision: hard I-cache in front of flash (miss default: hit + 28 + 4 * line) |
| `-d size,line,ways,hit,wb\|wt\|wbna,wbuf[,fill,wline,wword,first,wc]` | chip revision: PSRAM D-cache. wb = write-back + write-allocate (dirty victim posted after the fill), wt = write-through without allocate, wbna = write-back without write-allocate; `wbuf` posted writes on a PSRAM busy timeline (a fill waits for them). fill/wline/wword = cycles beyond the hit, 0 = priced in the controller's current mode (QPI burst at sck = clk/2); `first` = early restart; `wc` = write combining: a word write joins the youngest posted write that has not started (same line, bytes touching) for `wc` cycles per added byte (0 = off). Stats line: writes posted/merged, D$ fill waits for the engine |
| `-J` | the D-cache uses the fabric I-cache's memory engine (fabric D-cache on the same Pmod) |
| `-A cost[,mode]` | engine contention: a new line fill on the fabric engine aborts the streaming tail of the last early-restart fill (the burst ends after `cost` cycles, that line is dropped: valid only once complete; posted writes behind it move up). mode 1: only a D-cache fill aborts an I-cache tail. A second engine for the D-cache = `-V`/`-d` without `-J` |
| `-V base,size` | with `-d`: fabric data window (icache_fb plan: `0x50C00000`, 2 MB = Pmod PSRAM from 0) served by the D-cache (cause `fabric_data`; SoC PSRAM is then uncached). Firmware copies .data / zeroes .bss through it at boot; control register `+0x400000` write bit 1 invalidates the D-cache, status bit 1 = engine busy, bit 2 = write buffer empty; other control words (`+0x400004` FRAME_MARK, LCD registers) are no-op writes, FRAME_MARK writes are counted. `-D` also dumps the window (`dhist.txt.fdata.<base>`) for `dhist.py` |
| `-l srams` | lcd_fifo (fb-less SPI LCD design, not in this repository) at `FABRIC_BASE + 0x400000` (alone: ADDR[9:2] decode): CTRL +0x008 ([2] AUTO [3] START [5:4] DIV [6] CLR_OVF), CMD +0x00C, FIFO +0x010, IRQ +0x014 ([0] enable [13:8] QMAX) (4 palette indices per word, 40 words per row), palette +0x200..0x3FC; any read = STATUS ([6] IRQ level, [13:8] queued rows, [21:16] words in the partial row, [29:24] slots). 16 row slots per SRAM; a row leaves after 2 x 320 x 16 SPI bits (20480 clocks at DIV 0), SPI pauses when starved. Level IRQ on fabric_irq[0] (mcause 16) while enabled and queued rows <= QMAX. `-F`/`-H`/`-k` use the panel image (rows shown so far, RGB565) |
| interrupts | cv32e40x CLINT mode as in greyhound_soc.sv: platform irq 16-19 = fabric_irq[3:0], 20 = UART (not modelled), highest id first, mie mask 0xFFFF0888, vectored mtvec = base + 4 * id; `wfi` sleeps until an enabled irq is pending (cause `sleep`), and ends the run only when nothing can wake it |
| `-O step[,wrap]` | early restart timing: words arrive `step` cycles apart after the first (`-I`/`-d` first); without wrap the line streams from word 0 (no critical-word-first: missed word k at first + k * step), wrap 1 = from the missed word. Default: critical word first, the other words spread evenly to line end |
| `-Z` | with `-J`: a D-cache store waits while an early-restart line stream runs on the engine, then posts (icache_fb RTL) |
| `-2` | parallel I/D ports: the fetch port runs up to 2 words ahead and overlaps data/exec; an insn takes at least 1 cycle |
| `-g bytes` | `-D` granule (default 16; e.g. `EMU_OPTS="-g 4" make dhist` separates neighbouring scalars) |
| `-x lo,hi[,lo,hi..]` | with `-I`: PSRAM reads by insns in these pc ranges go through the fabric I-cache (what-if: their read-only data copied into the code window, offset 0x80000 + PSRAM offset); PSRAM writes drop that line |
| `-W ranges.txt [-w cycles]` | PSRAM ranges ("lo hi" per line) held in fabric RAM at `cycles` per access (default 3) |

`rdcycle`/`csrr mcycle` return the count including the current insn's fetch (RTL: a timed window that starts with an rdcycle does not see that rdcycle's own XIP miss; the RTL test firmware's timings match).

`-P` profiles code-window pcs at their VMA (`0x508xxxxx`), so ELF symbols map unchanged.
Misses of the fabric I-cache show up as cause `icache_miss`, fabric RAM accesses as `fabric_ram`,
hard I-cache fills as `xip_miss`, D-cache traffic as `psram`. Wasted fetches after taken branches
go through the cache too (the bus can't cancel them).

In `make emu|profile|dhist|frames`: `EMU_ICACHE=size,line,ways,hit,miss` sets `-I` plus `-Y` over the
flash code of `EMU_ELF` (`text_range.py`); `EMU_FABRIC_DATA=base,size` sets `-V` with the fabric D-cache
`EMU_FABRIC_DCACHE` (default 8 KB 2-way, hit 4, write-through, 2-entry buffer, fill 162) on the I-cache's engine
(`-J`); `EMU_OPTS` passes any other options.

