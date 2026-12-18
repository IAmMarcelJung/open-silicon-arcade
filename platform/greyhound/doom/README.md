# Doom on the Greyhound SoC

Runs shareware Doom on Greyhound v1 (CV32E40X + FABulous eFPGA), shown on VGA, with sound (`SOUND=1`, I2S or
PWM out of the fabric) and SNES pad input (`PAD=1`, below). Port internals: [`PORTING.md`](PORTING.md).

- **Code + WAD** live in the 4 MB boot flash (`W25Q32JV`, XIP); the RP2040 programs it while the
  SoC is unpowered (jumpers or relay, see [`docs/BOARD.md`](../../../docs/BOARD.md)).
- **RAM**: `.data`, `.bss`, screens and the zone heap are in the 2 MB APS1604M PSRAM (uncached, QPI,
  33-49 clk per read with `PSRAM_FREAD=1`, below); stack + palette map in the 8 KB SRAM.
- **Video**: the designer's `vga_framebuffer_periph` (160x120, 1 byte/px). Its bitstream is
  embedded in the firmware and loaded by the CPU (`REG_BITSTREAM`); no Pico bitstream. Doom's
  320x200 is 2x2 subsampled to 160x100 with the palette mapped to the fabric's dithered format.
- **Console**: stdout is drawn on screen (`../../../common/fbcon.c`; the UART TX pad does not work on the die we
  tested).
  `I_Error` and CPU traps print in red at the top and then `wfi` (core_sleep goes high).

## Straps

`FPGA_MODE` = high, `FETCH_ENABLE` = high (breakout J12/J13).

## Run it

```sh
make            # doom-full.bin: doom.bin padded to 0x60000 + stripped WAD (fails if > 4 MB)
make emu        # offline: run the image in ../sdk/tools/rvsim (frames in emu/, console in emu/console.txt)
make flash      # SoC unpowered: program code + WAD (~3.6 MB; back up the flash first, see below)
make flash-code # SoC unpowered: program only doom.bin, the WAD stays
make fw-probe   # SoC powered: boot; core_sleep going high = Doom stopped (I_Error / trap)
```

Board default image (pin plan v3: I2S2 J3, FRAME_MARK J13.1, VGA J5, PSRAM Pmod J6; sound; 25.175 MHz; wiring in
[`docs/BOARD.md`](../../../docs/BOARD.md)): `make board-default` = `BOARD_DEFAULT` in the Makefile
(fabric code copy, FB_RENDER, layout c, `WAD_FAB=8`) with the defaults `PSRAM_FREAD=1` and `FB_CFG_RETRY=1`.

Before the first `make flash` on a board whose flash content matters, save exactly the sectors `doom-full.bin`
spans: [`docs/BOARD.md`](../../../docs/BOARD.md) "Back up and restore the boot flash".

## Frame timing log (FRAME_LOG)

`make clean; make FRAME_LOG=N doom-full.bin` (default 0 = off, image unchanged) logs `FT <gametic> <frames> <cycles>`
over the UART every N frames (`I_FinishUpdate` entry to entry, mcycle, without the line's own UART time; gametic
= at the start of the group, rvsim's `-K` key). `frame_mark()` in `i_video.c` is the per-frame hook, `log_putc` the one
output function. The UART TX pad does not work on the die we tested, so on silicon use the FRAME_MARK strobe below.

```sh
make frame-log FRAME_LOG=1        # emulator: build, run, average the FT lines over rvsim's window, compare with its s/hit
make frame-log-avg FRAME_LOG_FILE=<captured log>   # s/frame + fps of any log (last half of the frames)
python3 tools/frame_log.py join <silicon log> <emu log>   # per gametic ratio (FRAME_LOG=1 in both)
```

### Silicon frame time: strobe + logic analyzer (FRAME_MARK)

`make clean; make FRAME_MARK=1 doom-full.bin` writes 0 to FABRIC_BASE+0x400004 once per `I_FinishUpdate`; a bitstream
with that strobe register toggles Pmod J13 pin 1 (GPIO24). Wire J13 pin 1 to analyzer CH0 and J13 pin 5 to its GND
(3.3 V logic; 1 MHz sampling is plenty for ~0.3 s frames). Every edge is one frame boundary.

```sh
make la-fps LA_DRIVER=<sigrok driver> [LA_SECONDS=60 LA_RATE=1m LA_CHANNEL=D0]   # sigrok-cli capture + report
make la-fps-avg LA_FILE=<capture.vcd|KingstVIS.csv>                               # report from an existing capture
```

Report = same format as `frame_log.py avg` (last half of the intervals). The Kingst LA1010 may not be in libsigrok
(`kingst-la2016` covers the LA2016/LA1016; check `sigrok-cli -L` and the firmware files from KingstVIS); then capture with
KingstVIS and export CSV ("Time[s],Channel 0,..."; changes only keeps it small) and use `la-fps-avg`.
The write value must stay 0: ADDR[22] is also icache_fb's control bit (W[0]=1 invalidates the cache).

**Kingst LA1010 on a Linux host** (steps not yet run on the board; sigrok support for the LA1010 is unconfirmed, so use path B if A fails):

- A, sigrok: `sudo apt install sigrok-cli`, then `sigrok-cli --scan`. The sigrok wiki lists the whole Kingst LA series
  under one driver, `kingst-la2016`, with the LA1010 marked untested (<https://sigrok.org/wiki/Kingst_LA_Series>). The driver needs
  FX2 firmware + FPGA bitstreams extracted from the vendor's Linux KingstVIS package with sigrok-util's
  `sigrok-fwextract-kingst-la2016`, copied into `~/.local/share/sigrok-firmware/` (or `/usr/share/sigrok-firmware`). USB access needs
  a udev rule for the analyzer or sudo. If `--scan` lists no `kingst-la2016` device, go to B. If it does:
  `make la-fps LA_DRIVER=kingst-la2016 LA_CHANNEL=D0 LA_RATE=1m LA_SECONDS=60`.
- B, KingstVIS CSV: capture in KingstVIS on CH0 (J13 pin 1) with GND on J13 pin 5, threshold 3.3 V logic, sample rate 1 MHz
  (any >= 100 kHz resolves frames of ~0.3 s), duration/depth >= 60 s (>= 60 M samples), no trigger. Export (File > Export Data) as CSV with
  channel 0 only and the time column in seconds (header `Time[s],Channel 0`); export transitions only if the dialog offers it, else the file is
  ~60 M lines (slow but works). Then `make la-fps-avg LA_FILE=<export.csv>`; for several channels add
  `python3 tools/la_fps.py avg <csv> --channel "Channel 0"`.
- First check on silicon: build `FRAME_MARK=1`, flash, expect ~one edge per frame (about 3-4 per second with the board default image); a flat line = the
  bitstream lacks the strobe register, or J13 pin 1 is not the strobe pad.

## Hot code and data in SRAM

The functions and static variables listed in `sram_text.ld` (generated, committed) live in the 8 KB internal SRAM:
`greyhound.ld` puts them in `.sram_text` (loaded from flash; picked `.bss` objects are zeros in the image), `start.S` copies them and reads the last word back (drains buffered stores; no fence/fence.i, both freeze the RTL sim).
`gp` points into SRAM, so hot data takes one-instruction gp-relative accesses.
The link fails if less than 3 KB stays free for the stack. `SRAM_TEXT_LD=/dev/null` keeps code in flash and data in PSRAM.

```sh
make sram-text [SRAM_BUDGET=4864]  # profile + PSRAM data histogram of an all-flash build, pick by saved cycles per byte, rebuild, check
                                   # SRAM_DATA=0: code only
make sram-sweep                    # s/frame + frame check per budget -> gen/sram-sweep/summary.txt
make pad-sweep                     # s/frame per sub-line shift of all flash code = layout noise (~2%)
make text-layout                   # hot flash functions at XIP cache residues chosen on an rvsim trace
make code-layout                   # both: sram-text, then text-layout
```

The flash code that stays shares an 8 x 32 B direct-mapped XIP cache, so only each function's start
address mod 256 matters. `text_order.ld` (generated, committed) puts the hot ones at residues picked by
`common/tools/layout_text.py` (`rvsim -R` trace replayed by `common/tools/layout_eval.c`). `TEXT_ORDER_LD=/dev/null` = link order.
Redo `make code-layout` after any change to code or flags, then commit `sram_text.ld` and `text_order.ld`.

### Code in the fabric I-cache window (`CODE_STORE=fabric`)

With the icache_fb bitstream, code can run from the fabric code window (0x50800000, 1 MB, cached from a
Pmod flash). `make CODE_STORE=fabric` links the sections listed in `fabric_text.ld` (generated, committed)
there and writes `doom-fabric.bin` / `doom-fabric.hex` (one byte per line) for Pmod flash address 0;
`doom.bin` keeps the vectors, start.S, the trap handlers, the SRAM picks and the boot path. The boot path
is everything that runs before fb_init's cache-ready wait: `tools/fabric_text.py` follows calls from
`_start` (stops at main's later calls: `FABRIC_STOPS`), and `fabric-check` verifies it on every fabric build.

Fabric builds select the icache_fb bitstream themselves (`-DFB_ICACHE_FB -DFB_ICACHE_TOP=icache_fb_$(FABRIC_DESIGN)`;
another `FB_DESIGN_FLAGS` design is an error). Its header `icache_fb/icache_fb_<variant>.h` is pinned in
`bitstreams/greyhound/<package>/` for p8di3, p8di4f, p4dp and p8dpn (`FB_PKG_*` in the Makefile, rebuilt by
`bitstreams/greyhound/build.sh`). The Makefile's default designs f8, p8d and p4dc (table) are earlier design points
with rvsim models but no pinned bitstream, so board builds set `FABRIC_DESIGN`. The code store decides how the code
gets there (`CODE_LOAD`):

| `CODE_LOAD` | design | code store | how |
|---|---|---|---|
| `pmod` (default) | f8 | Pmod flash | program `doom-fabric.bin` at Pmod flash address 0 |
| `copy` | p8d | Pmod PSRAM | `doom-full.bin` carries it at `FABRIC_LOAD_OFFSET` (0x3C0000); `fabric_data_init` copies it through the window at boot, invalidates, waits ready |
| `copy` (default with `DATA_STORE=fabric`) | p4dc (+ D$) | Pmod PSRAM | as p8d, plus the data window: code, `.fabric_data`, `.fabric_bss`, then one invalidate of both caches |

The boot copy is flash-only code (`FABRIC_FLASH`: kept out of the window, checked by `fabric-check`).
p8d holds timing at about 20 MHz: `make CODE_STORE=fabric CODE_LOAD=copy F_CPU=20000000` (rvsim runs at `F_CPU`).

```sh
make fabric-text                   # regenerate fabric_text.ld (after code changes), build, check
make CODE_STORE=fabric emu|frames  # rvsim: icache_fb model (FABRIC_ICACHE) on doom-emu.bin (Pmod image appended)
make fabric-layout [CODE_STORE=fabric DATA_STORE=fabric]  # after code/flag changes: window lists + SRAM pick
```

Fabric builds get their own SRAM pick (`sram_text_fabric.ld`, `sram_text_fabric_data.ld`): SRAM code then
saves I$ misses plus the window hit cost per fetch. The rvsim reference is the "VGA compromise" fabric
(I$ 4 KB direct-mapped, D$ 4 KB 2-way write-through, hit 4, miss 162); the committed picks are made there.

### Data in the fabric D$ window (`DATA_STORE=fabric`, needs `CODE_STORE=fabric`)

`make DATA_STORE=fabric` puts every per-object `.data`/`.bss` section the boot path doesn't touch
(`fabric_data.ld`, `fabric_bss.ld`, from `make fabric-data`) and the whole heap (zone, screens, malloc) into the
fabric data window (0x50C00000, 2 MB, Pmod PSRAM, write-through). The window answers only after the ready wait,
so `fabric_data_init` (start.S) copies/zeroes it when icache_fb's `fb_init` calls it; hot statics stay in SRAM,
boot-path statics stay in SoC PSRAM. `fabric-check` also rejects boot-path references into the window.
rvsim `-H` hashes all fabric memory and icache_fb clears only the shown fb, so their frame hashes
differ from vga_framebuffer_periph builds: compare against an FB_ICACHE_FB reference or the shown pixels
(`tools/frames_diff.py diff`).

### Read-only WAD data in the fabric code window (`WAD_FAB=<mask>`, needs `CODE_LOAD=copy`)

The icache_fb code window caches every read, data loads included, so read-only data copied into it (Pmod PSRAM above
the code) costs an I$ hit (4 clk) instead of a SoC PSRAM read (33-49 clk). `WAD_FAB` bits: 1 flats, 2 wall patches,
4 sprites (copied on first use after `I_InitGraphics`; init-time header reads stay XIP), 8 COLORMAP (copied in
`W_FabEnable`, light tables rebuilt), 16 composite textures (copied once built, `engine/r_data.c`). Bump allocation,
32 B-aligned, never freed (no I$ invalidate needed); a full window falls back to XIP. Window stores are 32-bit only.
The I$ is 8 KB direct-mapped: lumps beyond COLORMAP + composites mostly evict code (rvsim: 8 -> 31 gains ~1 %).

### SoC PSRAM fast read (`PSRAM_FREAD=1`, default)

QPI reads with 0Bh + 4 wait cycles instead of EBh + 6 (APS1604M): 2 sck = 4 clk less per read (`common/psram.c`).

### Interrupt vectors in SRAM (`IRQ_VEC=sram`)

Fast IRQs 16-19 (fabric_irq[0..3]) call weak `fabric_irq0_handler` .. `fabric_irq3_handler`. With `IRQ_VEC=sram`
start.S puts a 128 B vector table at the start of `.sram_text` (mtvec points there after the copy), so the
handlers must sit in `.sram_text.*`; exceptions/ecall reach the flash handler through mscratch. The pick budget
shrinks by `IRQ_SRAM_RESERVE`. Interrupts stay off until firmware sets mie / mstatus.MIE.
`gen/layout.txt` stamps TEXT_PAD and all compile/link flags: changing any knob relinks.

### Code in flash with sound (`SND_LAYOUT=flash`, RGB444 design 1)

For a lean fabric with no I$ (fb + palette + audio_i2s + FRAME_MARK on the icache_fb register map), all
code runs from the boot flash. `SND_LAYOUT=flash` puts the WAD at 0x50000. The code is ~300 KB, so it does not
fit below layout c's 0x30000. The 43-sfx `doom1-snd.wad` then ends at 4,118,574 B (75 KB below 4 MB).
Flash-code sound builds use their own `sram_text_snd_fb.ld` (the IRQ handler shrinks the pick: 4276 B, stack
room 3404 B) and `text_order_snd_fb.ld`. FB_RENDER=1 only. `make d1-image` builds it
(design fb444_d1, header pinned in `bitstreams/greyhound/fb444d1-*`); `make d1-emu` runs rvsim; `make d1-layout`
redoes the pick + text order after code/flag changes.
rvsim 600 s: 0.329 s = 3.04 fps (fr8-cr 0.253 s = 3.96 fps); XIP misses 31 % of cycles.

### Hardware palette and code window size (`FB_PALETTE`, `FAB_CODE_BITS`)

The RGB444 designs show the fb byte through a 256-entry palette of 0x0RGB entries. With `FB_PALETTE`
set, `I_SetPalette` uploads PLAYPAL (gamma applied, 4 bits per channel) and `palette_map` becomes
the identity, so the renderer is unchanged and costs the same.
- `pal_en` (D1 fb444_d1, `D1_PAL`): write-only entries at ctrl +0x400 + 4*i. PAL_EN is in ctrl word 2;
  `PMODVGA_SWAP=1` covers a Pmod plugged the other way round. `D1_PAL=none` keeps the RGB332 view for the
  monitor A/B.
- `tag` (D2 p8dp, default there): entries are halfwords in the I$ tag tail (+0x4C02 + 4*i). The fb is always
  in palette mode, so `fb_init` loads an RGB332-look palette for the boot console. The tag invalidate then
  clears lanes 0-1 only (`sh`), which keeps the palette.
Error and trap screens reload the console palette. `FAB_CODE_BITS` is the icache_fb code window: 20 = 1 MB
by default, 18 = 256 KB for the trimmed p8di4/p8di4f/p8dp lines. It sizes the WAD_FAB window, a link check
and the FABRIC_VERIFY probes. Those lines have no tCEM split, so never run their PSRAM below ~21 MHz.
rvsim (p8di3 header standing in): D2 `tag` + 18 bits 0.252 s = 3.97 fps; D1 `pal_en` 0.329 s = 3.04 fps. rvsim
decodes the ctrl block without ADDR[10], so in the model the D1 palette writes alias onto the audio registers.

## Build-time fixes for the shareware WAD

- `tools/strip_wad.py` drops sound/music lumps (fits 4 MB) and bumps the demos' version byte
  109 -> 110 (the linuxdoom 1.10 engine rejects 1.9 demos otherwise).
- `tools/shareware_d_main.py` generates `gen/d_main_shareware.c` from `doom_riscv/src/riscv/d_main.c`,
  which hard-wires retail `doomu.wad` (Freedoom / `DOOM_WARP`: `gen/d_main_<mode>[-<map>].c`).
- `alloca.h` shadows newlib's: `W_AddFile` allocas the ~18 KB WAD directory, more than the stack.

## Freedoom (`FREEDOOM=1|2`)

[Freedoom](https://freedoom.github.io) 0.13.0 is a free (BSD 3-clause) IWAD: `freedoom1.wad` = Doom episodes
E1-E4 (36 maps), `freedoom2.wad` = Doom II maps MAP01-MAP32. Both are 28.8 MB, so `$(GAMES)/tools/wad_subset.py`
cuts them to `FD_MAPS`: only the wall textures, patches, flats and sprites those maps reach (engine tables read from
the engine sources), sfx resampled to 11025 Hz (`FD_SFX_RATE`; the mixer runs at 12.3 kHz), no music.

```sh
../../../tools/fetch_freedoom.sh                       # freedoom1.wad + freedoom2.wad here (sha256-checked)
make doom-full.bin <image vars> FREEDOOM=1             # E1M6 (its DEMO1 map) alone: fits the 4 MB layouts
make doom-full.bin <image vars> FREEDOOM=2             # MAP03 (DEMO1) alone
make doom-full.bin <image vars> SND_LAYOUT=big FLASH_SIZE=16777216 FREEDOOM=1 FD_MAPS=E1M1-E1M9   # 16 MB flash
make doom-full.bin ... DOOM_WARP=E1M7                  # start that map at once, god mode (rvsim per-map runs)
```

- Game mode (`FD_MODE`, generated d_main): phase 1 subsets of episode 1 run as shareware (episode menu: E1 only),
  more episodes need `FD_MODE=retail` (the menu then offers all four; a missing one = `I_Error`). Phase 2 =
  commercial. The WAD keeps one demo on a kept map; the other DEMOn lumps alias it.
- Sizes with the 43 board sfx: E1M6 3.12 MB, MAP03 3.30 MB (4 MB layout slot 3.63 MB); E1 8.07 MB, E1+E2 12.6 MB,
  MAP01-MAP11 10.4 MB; the whole games stay ~21 MB (maps alone 9-10 MB): no 16 MB image holds a whole game.
- Memory: Freedoom subsets carry up to 2.4 k lumps (shareware 1.2 k); W_Init / R_InitTextures take ~40 B per lump
  from the newlib reserve, so `FREEDOOM` builds use `MALLOC_RESERVE_KB=160` (zone 1348 KB instead of 1444 KB).
  About one map in five needs more zone than that (`Z_Malloc` fails at level load) or traps at level start.
- The end of a subset is not handled: exiting the last kept map loads the next one (`W_GetNumForName` error).
- Freedoom's licence asks binary redistributions to reproduce its copyright notice: ship `COPYING.txt` from the
  release zip with any published image.

## Boot menu (`MENU=1`) and Quit Game

`MENU=1` shows a boot menu after the bitstream loads, before Doom starts (`../../../common/menu/menu.c`): logo, a title line,
the game list (only DOOM for now), hint and countdown. D-pad up/down moves, A or Start starts; without a press the
first game starts after `MENU_TIMEOUT_S`, a press stops the countdown. Menu **Quit Game** restarts through the flash
reset vector (`QUIT_RESTART=1`, default; 0 = vanilla, the CPU sleeps on the last frame) and comes back to this menu,
which then waits for a press. `MENU=0` (default) boots straight into Doom with an unchanged binary.

| variable | default | |
|---|---|---|
| `MENU` | 0 | 1 = boot menu |
| `MENU_TITLE` | `GREYHOUND - IHP SG13G2` | one line under the logo, at most 26 characters |
| `MENU_LOGO` | (empty) | empty = the FABulous logo drawn at fb resolution (rectangles + font, `menu.c`); or a PNG (e.g. `$(COMMON)/menu/logos/fabulous.png`), scaled to `MENU_LOGO_W`, its dominant flat colours (at most 4) at 2 bits per pixel |
| `MENU_LOGO_W` | 152 | PNG logo width in fb pixels (multiple of 4) |
| `MENU_BG` / `MENU_FG` / `MENU_HI` | (empty) | empty = `common/menu/menu_colours.h`, the colours of every platform's menu (`0000AA` / `FFFFFF` / `FFAA00`): background (also the logo's own), text, bar + countdown + logo gold; RRGGBB only to try others (shown as the nearest exact TinyVGA RGB222 colour: no dither) |
| `MENU_TIMEOUT_S` | 5 | seconds to auto-start the first game; 0 = wait for a press |
| `MENU_TAGLINE_FONT` | `sans10` | built-in logo tagline "eFPGAs made easy" under the wordmark: `sans10` (DejaVu Sans 10 px) or `bold9` (DejaVu Sans Bold 9 px); 1-bit bitmaps in `common/menu/menu_tagline.h` (`common/menu/menu_tagline.py`, generated once from DejaVu, committed) |
| `LOADING_ANIM` | 1 | after the pick the menu stays up: "STARTING DOOM" + a bar driven by the boot console events (`loading_pct.h`, measured in rvsim with `LOADING_PROFILE=1`, `tools/loading_table.py`); the console text goes to UART only, I_Error / traps show on screen; 0 = the boot console as before |
| `LOADING_GRID` | 1 | with `LOADING_ANIM`: the logo's chip grid fills gold with the bar |
| `CFG_SKIP_SAME` | 1 | (with `FB_CFG_RETRY=1`) Quit restarts without reloading the same bitstream: `I_Quit` leaves a one-shot record (magic, bitstream hash, ~hash) in SRAM `.sram_noinit`, `start.S` latches and clears it, `fb_init` skips the load only if it names this image's bitstream (`CFG S` in the boot log); power-up, the reset button and any mismatch load as usual. The video keeps running from the game through the menu. 0 = always load; `CFG_SKIP_TEST=badhash` = test build that hands over a wrong hash |

`common/menu/menu_cfg.py` (Pillow only for a PNG logo) turns them into `gen/menu_cfg.h`. Logo, font and their licences: the shared
`common/menu/` (README "Origins and licences", NOTICE). The DI-OWAS menu (`platform/di-owas/gamemenu`) uses the same font and
logo tools.

## Load / Save (`SAVELOAD=0`)

The port has no writable files, and `G_DoSaveGame`'s buffer (`screens[1] + 0x4000`, up to `SAVEGAMESIZE`) would run
past the four screens into the zone. With `SAVELOAD=0` (default) the menu's Load Game / Save Game and the quick
save / load keys show "LOAD / SAVE IS NOT AVAILABLE ON GREYHOUND. PRESS A." and never reach the file code
(the engine's `NO_SAVELOAD` switch, text `NO_SAVELOAD_MSG` in `doom_platform.h`; DI-OWAS uses it too); `SAVELOAD=1` = stock `m_menu.c`.

## Pad input (`PAD=1`)

SNES pad via a bridge MCU on UART RX ([`PAD_UART.md`](../../../common/PAD_UART.md), driver `../../../common/pad_uart.c`). `PAD=0`
(default) builds the same binary as before. `i_pad.c` polls once per tic from `I_StartTic`. No UART irq
reaches the CPU, and the audio irq only runs while a sound plays. The engine's `NetUpdate` calls inside
`R_RenderPlayerView` keep the poll gap at ~70-200 ms in play, below the 16 B FIFO window (200 ms at the
20 Hz keepalive). Level loads and wipes (~3 s) overrun; the driver resyncs on the next packet.
Short taps (one packet between two polls) still give one tic down (`pad_take_seen`).

| context | D-pad | A | B | Y | X | L / R | Select | Start |
|---|---|---|---|---|---|---|---|---|
| game | move / turn | fire | use | run | next weapon | strafe | automap (on release) | menu |
| menu | navigate | Enter | back | | | | | Esc |
| y/n prompt | | yes | no | | | | | Esc |
| demo / title | | | | | | | | menu |

Select + L / R, anywhere: sound effects volume one step down / up (Options menu scale 0..15, not saved;
`make set-volume VOL=n` stores the boot value, `../../../common/CONFIG.md`). L/R don't reach the game while Select is
held. Select's own action fires on release, and only when no L/R came in between.
Key codes are picked at press time and released as pressed, so a context change mid-press leaves no key
stuck. `make pad-emu <image vars>`: scripted session (`tools/pad_script.py`: demo filter, menu ->
new game, walk, taps, automap, menu) under rvsim `-u`, build `PAD_LOG=1` (events/poll gaps on UART TX),
PASS/FAIL.

## Troubleshooting

- **`unexpected JEDEC ID`** — the SoC is still powered; pull the supply jumpers (see `../../../docs/BOARD.md`).
- **Red `I_Error` / `TRAP` text** — reproduce with `make emu` (same image, same memory map).
- **Different `doom1.wad`** — `make` re-strips it; update the `flash_fs[]` length in `libc_backend.c`.
- **Boot stops with `config_busy` stuck at 1** — the fabric_config FSM leaves busy only on the end-of-bitstream
  header word, so one extra word on the config bus shifts the framing and busy never falls (a lost word mostly ends
  the load early instead). `FB_CFG_RETRY=1` (`../../../common/fab_cfg.c`): resync words before each load, a busy check
  before the last word, a hash of the streamed words against a second flash read, up to 4 loads. Boot screen line
  `CFG <outcome per load> TRIES n B0 <busy at entry> BS <busy after resync>` (K ok, T timeout, E early end, H hash,
  L lockup = busy stays 1 through the resync: only a SoC reset helps), held `FB_CFG_HOLD_MS`. `make fab-cfg-test
  [FAB_CFG_BS=<bitstream .h>]` checks it against a model of the FSM. On by default (hold 0); silicon: recovered a
  bad flash read at boot (`CFG HK`); CPU-side boot stops still need a reset (no power cycle).
