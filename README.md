# open-silicon-arcade

Games on open silicon. Doom and Wolfenstein 3D ports for RISC-V test chips: Greyhound (IHP SG13G2, cv32e40x +
FABulous eFPGA), [DI-OWAS](https://github.com/DI-OWAS), and HeiChips 2025 (FazyRV ExoTiny; Doom, simulation only:
[`platform/heichips`](platform/heichips/README.md)). Doom also runs on the wafer.space gf180mcu FABulous FPGA, on a
small RISC-V soft core in its fabric. No game data is included: fetch the shareware data locally (`tools/fetch_wad.sh`
for Doom).

Based on [doom_riscv](https://github.com/smunaut/doom_riscv) by Sylvain Munaut and
[Wolf4SDL](https://github.com/mozzwald/wolf4sdl), on the [Greyhound chip](https://github.com/mole99/greyhound-ihp-v1)
and the [gf180 FABulous fabric](https://github.com/mole99/gf180mcu-fabulous-fpga) by Leo Moser with their bring-up
tools. Full credits: [Thanks](#thanks) and [`NOTICE`](NOTICE).

## Layout
| path | what |
|---|---|
| `engines/doom_riscv` | Doom engine: fork of smunaut/doom_riscv (upstream 02b0d80) + port commits (submodule) |
| `engines/wolf4sdl` | Wolf3D engine: fork of Wolf4SDL + port commits (submodule) |
| `common/` | code shared by several platforms or games: Greyhound game support (framebuffer, console, fabric config, pad, settings record), `doom/` and `wolf3d/` glue of every chip (no-sound stub, Wolf3D loading progress) |
| `platform/greyhound/{doom,wolf3d,boot_select}` | Greyhound platform layers, multi-game boot selector |
| `platform/greyhound/Makefile` | `make play-doom` / `play-wolf` / `combo`: build, flash and boot via the RP2040 |
| `platform/greyhound/sdk/` | the parts of the Greyhound chip firmware the games need: BSP subset, `config.mk`, `toolchain.mk`, `pico.mk`, `emu.mk`, `makehex.py`, `tools/rvsim`, `board/` flashing helpers |
| `common/menu/` | game menu shared by the chips: list, selection, countdown and input events (`menu_core.c`, platform backends draw and read input), loading progress engine (`menu_load.c`: bar and logo fills), colours of every platform's menu, loading and sign-on screens (`menu_colours.h`, the one source), 8x16 font (`font8x16.h`, `mkfont.py`), logo converter (`mkimg.py`), logos; Greyhound backend (`menu.c`, `menu_cfg.py`, `menu.mk`; Doom `MENU=1`, multi-game selector `boot_select`) |
| `common/tools/` | code placement tools shared by the chips: SRAM pick (`pick_sram_text.py`, also the symbol/map parser of `layout_text.py`), hot functions at direct-mapped cache residues (`layout_text.py` + `layout_eval.c`; Greyhound XIP, gf180 I-cache) |
| `platform/di-owas/{doom,wolf3d,gamemenu}` | DI-OWAS platform layers (NEORV32, octal PSRAM, vga_soft display); SPI flash game menu, flash writer, flash image builder |
| `platform/heichips/` | HeiChips 2025 FazyRV ExoTiny: Doom board layer, rvsim ExoTiny modes, M4 fabric design (`platform/heichips/README.md`) |
| `platform/gf180/` | gf180 lean SoC: a RISC-V soft core in the gf180mcu FABulous FPGA (wafer.space, runs on the chip): Doom = the HeiChips build with this SoC's LCD layer and palette port (`platform/gf180/README.md`) |
| `bitstreams/{greyhound,gf180}/<pkg>/` | pinned eFPGA bitstreams or headers (`SHA256SUMS`), design RTL and recipe (`SOURCE.txt`); `bitstreams/<chip>/build.sh` rebuilds them |
| `tools/` | cross-game scripts (WAD fetch/strip, pad stream, `check_bitstreams.sh`: every package against its `SHA256SUMS`); game tools live in `platform/<chip>/<game>/tools/` |

## Toolchains (nix)
`flake.nix` pins every tool, one shell per chip (flakes enabled). x86_64-linux only: the xPack GCC is pinned for that
platform; aarch64 and macOS are not set up.

    nix develop .#greyhound   # xPack riscv-none-elf GCC 15.2.0-1, python3 + Pillow, make; yosys/nextpnr/fasm for the fabric
    nix develop .#gf180       # gf180 fabric flow (its own yosys/nextpnr pins), iverilog, GCC, RP2040 tools
    nix develop .#heichips    # HeiChips 2025 fabric flow (its own yosys/nextpnr pins), iverilog, verilator, GCC
    nix develop .#di-owas     # GCC, python3 + Pillow; NEORV32_HOME = public neorv32 90a4c867 (no chip checkout needed)
    nix develop .#host        # SDL 1.2 (sdl12-compat) + SDL_mixer 1.2 for the PC Wolf3D build
    nix develop .#greyhound -c bitstreams/greyhound/build.sh   # rebuild all pinned bitstreams, byte-identical check

The GCC is the xPack release binary the reference images are built with (images byte-identical). Flashing tools
in the greyhound shell: mpy-cross 1.27.0 (.mpy v6.3) and mpremote 1.25.0.

## Building (Greyhound)
Clone with the engine forks (submodules `doom_riscv` and `wolf4sdl`, next to this repository under the same owner):

    git clone --recurse-submodules <url of this repository>
    git submodule update --init                       # in an existing clone

Full steps, host packages and every reference hash: [`docs/BUILD.md`](docs/BUILD.md); board wiring, flashing and the
SoC power switching: [`docs/BOARD.md`](docs/BOARD.md).
How the project got here (the history before publication): [`docs/HISTORY.md`](docs/HISTORY.md).
Prerequisites: xPack `riscv-none-elf-gcc` **15.2.0-1** on PATH (other versions give other bytes; 14.x fails), make,
python3, a host `gcc` (rvsim), `curl` + `7z` + `unzip` (data scripts).

### Doom
    tools/fetch_wad.sh                                # id's shareware DOOM1.WAD -> platform/greyhound/doom/doom1.wad
    make -C platform/greyhound/doom board-default     # board image doom-full.bin (p8di3 design, 25.175 MHz, sound)
    make -C platform/greyhound/doom emu EMU_MS=60000  # default flash build in rvsim
    make -C platform/greyhound play-doom              # build + flash + boot
    platform/greyhound/doom/tools/ref_images.sh       # byte-identity gate (11 reference images)
    platform/greyhound/doom/tools/frames_gate.sh      # behaviour gate: rvsim frames + speed vs tools/ref_frames
    tools/fetch_freedoom.sh                           # free Freedoom IWADs (BSD) -> platform/greyhound/doom/
    make -C platform/greyhound/doom doom-full.bin FREEDOOM=1   # Freedoom map subset (doom/README.md "Freedoom")

### Wolfenstein 3D
    tools/fetch_wl1.sh                                # shareware v1.4 *.WL1 -> platform/greyhound/wolf3d/data/ (WL1_DIR)
    make -C platform/greyhound/wolf3d board [BOARD_WIRING=v3|v4-d1pal|v4-p8di4f|v4-p4dp|v4-p8dpn|v4h-d1|v4h-t5]
    make -C platform/greyhound/wolf3d emu SOUND=1 FRAME_MARK=1 EMU_MS=120000   # the v3 board image in rvsim
    make -C platform/greyhound play-wolf [WOLF_WIRING=...]   # no wiring = v3, the board's current wiring
    platform/greyhound/wolf3d/tools/ref_images.sh     # byte-identity gate (7 board images + 2 combo parts)

### Wolfenstein 3D on a PC (the engine's host SDL build, reference for the ports)
Needs a C++ compiler, make, SDL 1.2 and SDL_mixer 1.2 (Debian/Ubuntu: `libsdl1.2-dev` = sdl12-compat on SDL2,
`libsdl-mixer1.2-dev`). The engine is configured for the shareware v1.4 data (`version.h`: `UPLOAD`).

    make -C engines/wolf4sdl DATADIR=./                # engines/wolf4sdl/wolf3d (objects in the engine tree)
    # in a directory with the shareware files, names in lower case (vswap.wl1, audiot.wl1, ...):
    <games>/engines/wolf4sdl/wolf3d
    make -C engines/wolf4sdl clean

### Both games on one 8 MB flash
    make -C platform/greyhound combo                  # boot_select/combo.bin: hold Start at reset for the other game
    platform/greyhound/tools/ref_combos.sh            # byte-identity gate (combo, combo-menu 16 MB / 8 MB)
    make -C platform/greyhound combo-menu             # 16 MB flash, FABulous boot menu (p8di4f); COMBO_FLASH=8388608: 8 MB

Settings record (common/CONFIG.md): each image reads it from the last sector of the FLASH_SIZE it was built for
(single-game images: 0x3FF000; combos: 0x7FF000 / 0xFFF000). `make -C platform/greyhound/{doom,wolf3d} set-volume
VOL=n` writes there for the build's `FLASH_SIZE` (pass the combo's `FLASH_SIZE=...` for a combo), on any chip size.

`platform/greyhound/sdk/` is a copy of the greyhound-ihp-v1 firmware parts the games need (see "Origins and
licences"): upstream changes are not picked up automatically.

## Building (DI-OWAS)
Prerequisites: `riscv-none-elf-` GCC, python3 (+ Pillow for logos), a host `gcc`, and the NEORV32 SDK
(<https://github.com/stnolting/neorv32> at `90a4c867`, the DI-OWAS chip's version; `docs/BUILD.md` section 8):
`NEORV32_HOME=<neorv32 checkout>` on the command line or in `platform/di-owas/local.mk` (untracked). Images run
from the octal PSRAM at 0x20000000, loaded by the NEORV32 UART bootloader or from the SPI flash (game menu).

    tools/fetch_wad.sh platform/di-owas/doom/doom1.wad
    make -C platform/di-owas/doom DOOM_OPT=1 DOOM_VGA=1    # build/doom.bin, build/doom_exe.bin
    tools/fetch_wl1.sh platform/di-owas/wolf3d/data        # shareware v1.4 *.WL1 (WL1_DIR)
    make -C platform/di-owas/wolf3d WOLF_OPT=1             # build/wolf3d.bin, build/wolf3d_exe.bin
    make -C platform/di-owas/gamemenu flash LOGO=di-owas \
      GAMES="DOOM=../doom/build/doom.bin WOLF3D=../wolf3d/build/wolf3d.bin"
                                                          # build/flash.img + build/flashwr_payload.bin (flash writer)
    platform/di-owas/tools/ref_images.sh                  # byte-identity gate (doom, wolf3d, flash.img + 2 exe images)

The game menu boots from the SPI flash, starts a game (pad A/Start or Enter) and gets it back on Select+Start, F12 or
the game's own Quit. The byte-identity gate above needs only this repository. The speed and frame-CRC bench
`platform/di-owas/wolf3d/tools/bench.sh` needs owsim (`OWSIM=<binary>`), the DI-OWAS instruction-set simulator,
which is not part of this repository.

## Chip-specific code
- Bug fixes: in the engine, unconditional (they help every chip).
- Speed-ups and options: in the engine, behind switches named by FEATURE, never by chip (FAST_COL, FAST_SPAN, FASTPOST,
  LOWDETAIL; not DIOWAS_/GREYHOUND_). Each platform Makefile enables the features that pay off on its chip.
- Hardware access and platform glue (startup, linker script, video, UART, timer, memory layout, SRAM placement): only in
  platform/<chip>/, selected by the platform's file list / linker script.
- Hot inner loops with a chip-specific implementation (e.g. asm): the engine declares the function and keeps a generic C
  version; a platform may provide its own in platform/<chip>/ and drop the generic one via its file list. Never copy whole
  engine files into a platform.
- Gates per commit: Greyhound and DI-OWAS reference images byte-identical (`ref_images.sh`); DI-OWAS frame CRCs and
  s/frame unchanged (owsim bench, above).

## How this was made
The chip adaptations, the bare-metal Wolf3D port, the performance work and the tooling were written by AI coding
agents (Claude Code), directed by a human, as an experiment in how far agents can take a project from simulation to
silicon. The engines, chips and bring-up tools they build on are human work ([Thanks](#thanks)). In the engine forks
the agents' changes are separate commits on top of the unchanged upstream history. Setup, gates, board bench and
lessons: [`docs/PROCESS.md`](docs/PROCESS.md). The path step by step: [`docs/HISTORY.md`](docs/HISTORY.md).

## Origins and licences
Every file states its copyright and licence (SPDX header, else `REUSE.toml`; `reuse lint` is clean); licence texts
in `LICENSES/`, sources and credits in `NOTICE`.
- Own code (platform layers, `common/`, tools, the fork commits): Copyright Marcel Jung, Apache-2.0, except the files
  derived from engine code, which keep the engine licence (GPL-2.0-or-later) and the upstream copyright lines.
- Doom engine: id Software's Doom source via smunaut/doom_riscv, GPL-2.0-or-later (`LICENSES/GPL-2.0-or-later.txt`).
  Derived platform files: the `i_*.c` / `libc_backend.c` of the Greyhound, HeiChips and DI-OWAS Doom layers and
  `common/libc_rofs.c` (the newlib system calls of every game, Wolf3D included).
- Wolfenstein 3D engine: id Software's Wolf3D source, GPL-2.0-or-later (id relicensed it under the GPL, sources in
  `NOTICE`; `engines/wolf4sdl/license-id.txt` is the original licence, kept for history) via Wolf4SDL by Moritz
  "Ripper" Kroll et al., fork mozzwald/wolf4sdl 5387b99 + Greyhound port commits. Its host SDL build uses the
  DOSBox OPL2 emulator (`dosbox/dbopl.cpp`, GPL-2.0-or-later, from Wolf4SDL svn r262), not built for the chips.
  `signon.cpp` is our own sign-on screen (Apache-2.0, generated by `common/menu/mksignon.py`).
- Greyhound start-up code (`platform/greyhound/start.S`, both games): doom_riscv's start.S (GPL-2.0-or-later) +
  greyhound-ihp-v1's `vectors.S` (ETH Zurich, Apache-2.0) and `crt0.S` (SiFive / ETH Zurich, BSD-2-Clause).
- Greyhound board support and chip firmware (`platform/greyhound/sdk/`: BSP, make fragments, rvsim's base) by
  Leo Moser (mole99), from mole99/greyhound-ihp-v1, Apache-2.0; its EF_UART driver by Efabless (Apache-2.0) and
  `makehex.py` from picorv32 (public domain). Board flashing helpers (`sdk/board/`) from mole99/greyhound-ihp-bringup,
  Apache-2.0. Imported with their git history.
- `sdk/board/winbond.py`: brainelectronics/micropython-winbond 0.5.4 (MIT, `LICENSES/MIT.txt`), based on crizeo's
  MicroPython forum code; added to greyhound-ihp-bringup by Stefan Huwar.
- Default video design `vga_framebuffer_periph` (bitstream header in `bitstreams/greyhound/`) by Leo Moser.
- HeiChips platform (`platform/heichips/`): written for this port (Doom board layer derived from the Greyhound one, rvsim
  from greyhound-ihp-v1); the `riscv.ld` scripts are adapted from heichips25-fazyrv-exotiny (Apache-2.0). HeiChips
  upstream sources are fetched, not copied (`platform/heichips/fabric/fetch_upstream.sh`, URLs and commits in
  `platform/heichips/README.md`).
- DI-OWAS platform (`platform/di-owas/`), gf180 platform (`platform/gf180/`, except the st7735_bounce design) and
  `common/menu/`: written for this repository.
- gf180 fabric flow (`bitstreams/gf180/fabric/`): yosys maps, primitives, bitstream generator and fabric description
  from Leo Moser's mole99/wsrun1-fpga-bringup and mole99/gf180mcu-fabulous-fpga (Apache-2.0), with our own timing
  model. `platform/gf180/bounce/`: Jonas K.'s st7735_bounce design from mole99/wsrun1-fpga-bringup, unchanged.
  Wolf3D shares the SDL subset, page manager and data tools of `platform/greyhound/wolf3d`.
- Combined images: a Doom or Wolf3D image is GPL (engine GPL-2.0-or-later; with the Apache-2.0 platform files that
  means GPL-3.0-or-later: ship https://www.gnu.org/licenses/gpl-3.0.txt with an image; no source file here is
  GPL-3.0, so the text is not in `LICENSES/`). A two-game flash holds two separate GPL programs and the Apache-2.0
  boot menu side by side.
- Menu font `common/menu/font8x16.h`: rendered from DejaVu Sans Mono Bold, Bitstream Vera licence
  (`LICENSES/Bitstream-Vera.txt`). Logos in `common/menu/logos/`: see `NOTICE`.
- Game data (WADs, Wolf3D data files) is not part of this repository; Wolf3D data stays id Software copyright. Freedoom (`tools/fetch_freedoom.sh`) is BSD
  3-clause; an image built from it carries Freedoom data, so ship the release's `COPYING.txt` with it.

## Thanks
Thanks to [Leo Moser](https://github.com/mole99) for the [Greyhound chip](https://github.com/mole99/greyhound-ihp-v1),
its [bring-up tools](https://github.com/mole99/greyhound-ihp-bringup) and the
[gf180 FABulous fabric](https://github.com/mole99/gf180mcu-fabulous-fpga) with its
[bring-up flow](https://github.com/mole99/wsrun1-fpga-bringup), to Jonas K. for the st7735_bounce design and the
FABulous timing work in nextpnr, and to Stefan Huwar for the bring-up helpers. Thanks to
[Sylvain Munaut](https://github.com/smunaut) for [doom_riscv](https://github.com/smunaut/doom_riscv), to
[id Software](https://github.com/id-Software) for releasing the Doom and Wolfenstein 3D sources, and to the
[Wolf4SDL](https://github.com/mozzwald/wolf4sdl) authors. Thanks to [Meinhard Kissich](https://github.com/meiniKi)
for [FazyRV](https://github.com/meiniKi/FazyRV) and the [HeiChips](https://github.com/HeiChips) team, the
[FABulous](https://github.com/FPGA-Research/FABulous) team and the [DI-OWAS](https://github.com/DI-OWAS) project, and
to [wafer.space](https://wafer.space) and [IHP](https://github.com/IHP-GmbH/IHP-Open-PDK) for making open silicon
possible.

Built with [yosys](https://github.com/YosysHQ/yosys), [nextpnr](https://github.com/YosysHQ/nextpnr),
[FABulous](https://github.com/FPGA-Research/FABulous), [OpenROAD](https://github.com/The-OpenROAD-Project/OpenROAD) /
[OpenSTA](https://github.com/parallaxsw/OpenSTA), [MicroPython](https://micropython.org) and [Nix](https://nixos.org).
Full sources and licences: `NOTICE`.
