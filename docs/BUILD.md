# Building the images (and checking them byte for byte)

Everything here was replayed from a fresh clone in a clean Debian 13 (trixie) container. Every reference image
below rebuilds byte-identical with the toolchain named here. Board setup, flashing and wiring: [`BOARD.md`](BOARD.md).

## 1. Host tools
With Nix, `nix develop .#greyhound` (README "Toolchains (nix)") brings the tools of sections 1 and 2 except ffmpeg
and the SDL packages (`.#host`). Without Nix, on Debian / Ubuntu:

    sudo apt install make git curl ca-certificates xz-utils python3 7zip unzip gcc libc6-dev
    sudo apt install python3-pil                              # DI-OWAS logos, PNG menu logos
    sudo apt install ffmpeg                                   # optional: `make emu` also writes emu/final.png
    sudo apt install g++ libsdl1.2-dev libsdl-mixer1.2-dev    # only for the Wolf3D host SDL build (section 6)

- `7zip` (`7z`) and `curl`: `tools/fetch_wad.sh` (the Doom shareware archive is LHA inside a zip); older Debian /
  Ubuntu releases call the package `p7zip-full`.
- `unzip`: `tools/fetch_wl1.sh`, `tools/fetch_freedoom.sh`.
- `gcc`: the host C compiler builds rvsim (`platform/greyhound/sdk/tools/rvsim`) and NEORV32's `image_gen`.

## 2. RISC-V toolchain (pinned)
**xPack GNU RISC-V Embedded GCC 15.2.0-1** (`riscv-none-elf-`), from
<https://github.com/xpack-dev-tools/riscv-none-elf-gcc-xpack/releases/tag/v15.2.0-1>:

    curl -sSfL https://github.com/xpack-dev-tools/riscv-none-elf-gcc-xpack/releases/download/v15.2.0-1/xpack-riscv-none-elf-gcc-15.2.0-1-linux-x64.tar.gz \
      | tar -xz -C ~/opt
    export PATH=~/opt/xpack-riscv-none-elf-gcc-15.2.0-1/bin:$PATH
    riscv-none-elf-gcc --version    # xPack GNU RISC-V Embedded GCC x86_64) 15.2.0

The reference hashes are built with exactly this version: another GCC gives working images, but different bytes.
xPack 14.2.0-3 does not build these images at all (its assembler rejects the Zcmp instructions, e.g.
`unrecognized opcode cm.mva01s`, and the LTO link fails). `flake.nix` pins this release.

## 3. Clone

    git clone --recurse-submodules <open-silicon-arcade repository URL>
    cd open-silicon-arcade

The engines are submodules (`engines/doom_riscv`, `engines/wolf4sdl`). `.gitmodules` uses relative URLs, so the
engine forks live next to this repository under the same owner (`../doom_riscv.git`, `../wolf4sdl.git`). In an
existing clone: `git submodule update --init`.

## 4. Game data (never in git)
Each script downloads one release, checks its sha256 and the extracted files, and copies only the data:

    tools/fetch_wad.sh        # id's Doom 1.9 shareware DOOM1.WAD -> platform/greyhound/doom/doom1.wad
    tools/fetch_wl1.sh        # Wolf3D shareware v1.4 *.WL1 (8 files) -> platform/greyhound/wolf3d/data/
    tools/fetch_freedoom.sh   # optional: Freedoom 0.13.0 freedoom1/2.wad (BSD) -> platform/greyhound/doom/

Both scripts take another output (`tools/fetch_wad.sh platform/di-owas/doom/doom1.wad`,
`tools/fetch_wl1.sh platform/di-owas/wolf3d/data`). The image hashes depend on these exact files.

## 5. Greyhound images and their reference hashes
Hashes = the first 8 hex digits of `sha256sum` of the named file, as of the loop-fix re-pin of the fabric
bitstreams (below; the images differ from the high-Z pin only inside the embedded bitstreams). The gate scripts named below
hold the current values: any change to code, flags or bitstreams changes them. Each `make` line starts from a clean game
directory (`make -C <dir> clean`), as the gates do.

### Fabric bitstreams (`bitstreams/greyhound/<package>`, embedded in the images as C headers)
`nix develop .#greyhound -c bitstreams/greyhound/build.sh` rebuilds all 7 packages (8 bitstreams: `fb444h` has two
tops) and checks each against its package's `SHA256SUMS`. After nextpnr the flow sets the T mux of every pad the
design leaves free to VCC0 (output off) in the routed fasm (`common/tools/hiz_fasm.py`, placement and routing
unchanged) and fails the build unless all 32 fabric pads are design IOs or high-Z (`common/tools/hiz_check.py`).
Then it registers the outputs of every RegFile and MULADD the design leaves free (`common/tools/loop_fasm.py`, 35
config bits: none of the 8 designs uses one of the 14 RegFiles
or 7 MULADDs) and fails the build on any combinational loop through an unused block (`common/tools/loop_check.py`).
Left combinational, those blocks close loops through the default mux inputs; on IHP they oscillate in SPICE and reach
(ignored) inputs of used LUTs, and on gf180 the same loops flipped used flip-flops on the chip. Each package also
holds `loops/<header>`: the same routed fasm without that patch, byte-identical to the pin before the fix, for a board
A/B only (`make ... FB_PKG_icache_fb_p8di4f=p8di4f-5eea6dc2/loops`, combos also `SEL_PKG_p8di4f=...`).

| package | top | bit sha256 | bit md5 | `loops/` bit sha256 | `loops/` bit md5 |
|---|---|---|---|---|---|
| `fb444d1-7ba4927c` | `fb444_d1` | `7ba4927c` | `3440df35` | `b9843b9a` | `82082fe9` |
| `fb444h-6b7c885` | `fb444h_d1` | `6e27e6b7` | `99a344a2` | `080452d5` | `dd43c983` |
| `fb444h-6b7c885` | `fb444h_t5` | `e9dbcfd4` | `69851183` | `15f958fe` | `3d0b8943` |
| `p4dp-43be1852` | `icache_fb_p4dp` | `43be1852` | `79c0d3f5` | `c736d509` | `01fb1990` |
| `p8di3-2d396287` | `icache_fb_p8di3` | `2d396287` | `ade6212b` | `f6fa744b` | `95264970` |
| `p8di4f-5eea6dc2` | `icache_fb_p8di4f` | `5eea6dc2` | `f6b20495` | `8a624a94` | `03f06fd8` |
| `p8dpn-7381f79b` | `icache_fb_p8dpn` | `7381f79b` | `cd9b150a` | `a22fd1ca` | `6588c321` |
| `vga_framebuffer_periph-bab5ed3c` | `vga_framebuffer_periph` | `bab5ed3c` | `8774e7f3` | `5ba6ec54` | `68646fdb` |

### Doom (`platform/greyhound/doom`, output `doom-full.bin`)
| image | command (in `platform/greyhound/doom`) | wiring (BOARD.md) | sha256 |
|---|---|---|---|
| board default: p8di3 design, 25.175 MHz, sound | `make board-default` | v3 | `08658b77` |
| p8di4f design (TinyVGA) | `make doom-full.bin $FR FABRIC_DESIGN=p8di4f` | v4-p8di4f | `a49816f2` |
| p4dp design (PmodVGA) | `make doom-full.bin $FR FABRIC_DESIGN=p4dp` | v4-p4dp | `19544746` |
| p8dpn design (PmodVGA) | `make doom-full.bin $FR FABRIC_DESIGN=p8dpn` | v4-p8dpn | `25c32b3c` |
| fb444_d1, palette | `make d1-image D1_PAL=pal_en` | v4-d1pal | `107f3230` |
| fb444h_d1, 50.35 MHz | `make fb444h-image` | v4h-d1 | `75c89c05` |
| fb444h_t5, 50.35 MHz | `make fb444h-image FB444H_TOP=fb444h_t5` | v4h-t5 | `5fe83ac3` |

with

    FR="CODE_STORE=fabric CODE_LOAD=copy FRAME_MARK=1 SOUND=1 AUDIO_NXT=1 AUDIO_OUT=i2s IRQ_VEC=sram SND_LAYOUT=c FB_RENDER=1 FB_READS=0 PSRAM_FREAD=1 WAD_FAB=8 FB_CFG_RETRY=1 FB_CFG_HOLD_MS=0"

(the same list as `tools/ref_images.sh`). For the game pad add `PAD=1` (a different image, no reference hash;
bridge: `platform/greyhound/pad_bridge/`).
`platform/greyhound/doom/tools/ref_images.sh` rebuilds all 11 Doom reference images and compares them.

### Wolfenstein 3D (`platform/greyhound/wolf3d`, output `wolf3d-full.bin`)
`make board BOARD_WIRING=<wiring>` (no wiring = v3):

| wiring | v3 | v4-d1pal | v4-p8di4f | v4-p4dp | v4-p8dpn | v4h-d1 | v4h-t5 |
|---|---|---|---|---|---|---|---|
| sha256 | `11b1e0e3` | `cf773ba6` | `d506383d` | `c332bec1` | `e7731424` | `36224c1e` | `bc4cd11f` |

`platform/greyhound/wolf3d/tools/ref_images.sh` rebuilds these 7 plus the two combo parts.

### Both games on one flash (`platform/greyhound`, output `boot_select/combo.bin`)
| image | command (in `platform/greyhound`) | sha256 |
|---|---|---|
| 8 MB, both board defaults (v3 wiring), no menu: hold Start at reset for the other game | `make combo` | `62425db5` |
| 16 MB, FABulous boot menu, p8di4f (v4-p8di4f wiring), pad | `make combo-menu` | `a4429f4b` |
| 8 MB, the same menu combo | `make combo-menu COMBO_FLASH=8388608` | `daa3567e` |

The flash chip must be at least `COMBO_FLASH` bytes. The settings record sits at the end of the flash.
`platform/greyhound/tools/ref_combos.sh` rebuilds these three and compares them (`WL1_DIR=...` as for Wolf3D).

## 6. Emulator (rvsim)
rvsim (`platform/greyhound/sdk/tools/rvsim`, built on first use) runs an image on a cycle model of the board;
frames land in `emu/`. Measured with the commands below:

    make -C platform/greyhound/doom emu EMU_MS=60000                          # default flash build: 0.325 s/frame = 3.08 fps
    make -C platform/greyhound/wolf3d emu SOUND=1 FRAME_MARK=1 EMU_MS=120000  # = the v3 board image: 0.060 s/frame = 16.55 fps
    platform/greyhound/doom/tools/frames_gate.sh                              # 10 Doom images, 300 s each (~5 min)

The frame gate compares frames and speed with `platform/greyhound/doom/tools/ref_frames`; board-default / p8di4f
run at 0.257 s/frame = 3.89 fps there.

## 7. Wolfenstein 3D on a PC (engine host SDL build)
Needs the SDL packages from section 1. The engine is configured for the shareware v1.4 data (`version.h`: `UPLOAD`).

    make -C engines/wolf4sdl DATADIR=./      # -> engines/wolf4sdl/wolf3d (objects in the engine tree)
    mkdir wl1-lower && for f in platform/greyhound/wolf3d/data/*.WL1; do
        cp "$f" wl1-lower/$(basename "$f" | tr A-Z a-z); done
    (cd wl1-lower && ../engines/wolf4sdl/wolf3d)  # the data file names must be lower case
    make -C engines/wolf4sdl clean           # before the next chip build, which shares the engine tree

## 8. DI-OWAS images
NEORV32 SDK: <https://github.com/stnolting/neorv32> at commit `90a4c867` (v1.13.6-3), the version the DI-OWAS chip
uses:

    git clone https://github.com/stnolting/neorv32 && git -C neorv32 checkout 90a4c867
    export NEORV32_HOME=$PWD/neorv32         # or NEORV32_HOME=... in platform/di-owas/local.mk (untracked)

Then the commands in the README ("Building (DI-OWAS)"). The game menu build compiles `image_gen` into
`$NEORV32_HOME/sw/image_gen/`, so that checkout must be writable. Outputs:

| file | sha256 |
|---|---|
| `platform/di-owas/doom/build/doom.bin` | `87f5b4a1` |
| `platform/di-owas/wolf3d/build/wolf3d.bin` | `51771b56` |
| `platform/di-owas/gamemenu/build/flash.img` | `0c989776` |

Also `doom_exe.bin` `bbefd5b6`, `wolf3d_exe.bin` `fac7c634` (the UART-bootloader images). The gate builds all five
with these commands and holds the current values:

    platform/di-owas/tools/ref_images.sh     # data from the fetch scripts; elsewhere: WAD_SRC=<doom1.wad> WL1_DIR=<dir>

## 9. gf180 bitstreams (wafer.space run 1, gf180mcu FABulous FPGA)
`nix develop .#gf180 -c bitstreams/gf180/build.sh` rebuilds every package in `bitstreams/gf180/` from its RTL and
checks it against the package's `SHA256SUMS`, with the same high-Z pad gate and loop gate as for Greyhound. Each
package's `SOURCE.txt` describes its design and build. `tools/check_bitstreams.sh` checks every pinned package of both
chips against its `SHA256SUMS` without a rebuild.

Doom (`doom_dec-1dee29ee`) runs on silicon: chip 1 at 125/24 = 5.21 MHz (RP2040 PWM), about 2.5 s/frame = 0.40 fps.
125/22 = 5.68 MHz, the clock of the first timing model, fails on chip 1. A second chip needs 125/25 = 5.00 MHz.
Firmware, clocks, flashing and the test designs: [`platform/gf180/README.md`](../platform/gf180/README.md).

| packages | what | README |
|---|---|---|
| `doom_dec-1dee29ee`, `doom_dec_tied-3a6762a3`, `flash_loader_dec-93c85f9c` | Doom SoC, the same with the free RegFiles' write enables tied off, RP2040 access to the Pmod flash and PSRAM | [`platform/gf180`](../platform/gf180/README.md) |
| `rf_a0b0-016ca355`, `rf_a1b1-46c55c43`, `rf_dump-376ad2c7` | RegFile test | [`rf_test`](../platform/gf180/rf_test/README.md) |
| `pr_a-5ec55947`, `pr_b-7e34ee86` | partial reconfiguration | [`pr_test`](../platform/gf180/pr_test/README.md) |
| `lcd_test-68c488a2`, `lcd_rtl-37ccec6e` | LCD pass-through, LCD driven by Doom's `gf_periph` | [`lcd_test`](../platform/gf180/lcd_test/README.md), [`lcd_rtl`](../platform/gf180/lcd_rtl/README.md) |
| `osc-860a21a9` | loops through unused blocks | [`osc_test`](../platform/gf180/osc_test/README.md) |
| `bounce-56c528fd` | upstream `st7735_bounce` | [`bounce`](../platform/gf180/bounce/README.md) |
| `skew-db883bf7`, `skew2-0c016a66`, `skew2b-cdd89b2c` | clock-skew probes | [`skew_test`](../platform/gf180/skew_test/README.md), [`skew2_test`](../platform/gf180/skew2_test/README.md) |
| `loopsw-a2755ddc`, `loopsw_scope-84193451`, `loopsw_scope_reg-f1a73a26` | loop switch | [`loopsw_test`](../platform/gf180/loopsw_test/README.md) |
| `retention-833074c9`, `tieoff-e3d3dfb3` | retention across reconfiguration, board check of the tie-off tool | [`retention_test`](../platform/gf180/retention_test/README.md) |
