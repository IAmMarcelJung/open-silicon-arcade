#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""mkflash.py: SPI flash image for the DI-OWAS game menu, plus the flash writer payload.
  mkflash.py -o OUTDIR --menu menu/neorv32_exe.bin --writer flashwr/neorv32_raw_exe.bin NAME=image.bin[@load] ...
Flash layout (gamemenu/gamedir.h): 0x000000 menu (NEORV32 bootloader executable), 0x010000 game directory,
0x020000 optional menu banner ("LOGO" + tools/mkimg.py output),
games from 0x100000, each at a 64 KB boundary. Outputs OUTDIR/flash.img and OUTDIR/flashwr_payload.bin
(= writer padded to 64 KB + header "GIMG" length CRC32 + flash.img; fast_run.py loads it at 0x20000000)."""
import argparse, os, struct, zlib

GAMEDIR_ADDR, LOGO_ADDR, GAMES_ADDR, SECTOR, GAMEDIR_MAX = 0x010000, 0x020000, 0x100000, 0x10000, 8

ap = argparse.ArgumentParser()
ap.add_argument("-o", "--out", required=True)
ap.add_argument("--menu", required=True)
ap.add_argument("--writer", required=True)
ap.add_argument("--logo", help="menu banner from tools/mkimg.py (u16 width, u16 height, RGB222 pixels), stored at 0x020000")
ap.add_argument("games", nargs="+", help="NAME=image.bin[@load address, default 0x20000000]")
a = ap.parse_args()

menu = open(a.menu, "rb").read()
assert len(menu) <= GAMEDIR_ADDR, "menu too large"
img = bytearray(menu) + bytes(GAMEDIR_ADDR - len(menu))
entries, addr = [], GAMES_ADDR
assert len(a.games) <= GAMEDIR_MAX
for g in a.games:
    name, rest = g.split("=", 1)
    path, load = (rest.split("@") + ["0x20000000"])[:2]
    data = open(path, "rb").read()
    entries.append(struct.pack("<16sIIII", name.encode()[:15], addr, len(data), int(load, 0), zlib.crc32(data)))
    img += bytes(addr - len(img)) if len(img) < addr else b""
    assert len(img) == addr
    img += data
    print("%-8s flash 0x%06x size %8u load %s crc %08x" % (name, addr, len(data), load, zlib.crc32(data)))
    addr = (len(img) + SECTOR - 1) // SECTOR * SECTOR
if a.logo:
    logo = b"LOGO" + open(a.logo, "rb").read()
    assert LOGO_ADDR + len(logo) <= GAMES_ADDR, "logo too large"
    img[LOGO_ADDR:LOGO_ADDR + len(logo)] = logo
    print("logo     flash 0x%06x size %8u" % (LOGO_ADDR, len(logo)))
gdir = struct.pack("<II", 0x52494447, len(entries)) + b"".join(entries)
img[GAMEDIR_ADDR:GAMEDIR_ADDR + len(gdir)] = gdir
os.makedirs(a.out, exist_ok=True)
open(os.path.join(a.out, "flash.img"), "wb").write(img)
writer = open(a.writer, "rb").read()
assert len(writer) <= 0x10000, "writer too large"
payload = writer + bytes(0x10000 - len(writer)) + struct.pack("<IIII", 0x474D4947, len(img), zlib.crc32(img), 0) + img
open(os.path.join(a.out, "flashwr_payload.bin"), "wb").write(payload)
print("flash.img %u bytes (%.1f MB), payload %u bytes" % (len(img), len(img) / 2**20, len(payload)))
