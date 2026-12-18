#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""fd2png.py [--rgb222] OUT_DIR RAW...: owsim frame dumps (-D, 320x200 palette indices) -> PNG at 4:3 (640x480).

Palette: Wolf3D's game palette (wolf4sdl/wolfpal.inc, 6-bit RGB). --rgb222 shows the colours as the vga_soft
scan-out does (each channel rounded to 2 bits, as sdl_shim.cpp SDL_SetPalette). Fades and the damage/bonus
flashes change the palette at run time; the dumps always use the base palette.
"""
import os
import re
import sys

from PIL import Image

W, H = 320, 200


def load_palette(rgb222):
    inc = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wolf4sdl", "wolfpal.inc")
    vals = [int(v) for v in re.findall(r"RGB\(\s*(\d+),\s*(\d+),\s*(\d+)\)", open(inc).read()) for v in v]
    pal = []
    for v in vals:
        c = v * 255 // 63
        if rgb222:
            c = (c * 3 + 127) // 255 * 85
        pal.append(c)
    return pal


def main():
    args = sys.argv[1:]
    rgb222 = "--rgb222" in args
    args = [a for a in args if a != "--rgb222"]
    out, raws = args[0], args[1:]
    pal = load_palette(rgb222)
    os.makedirs(out, exist_ok=True)
    for path in raws:
        im = Image.frombytes("P", (W, H), open(path, "rb").read()[:W * H])
        im.putpalette(pal)
        name = os.path.splitext(os.path.basename(path))[0] + ("_222" if rgb222 else "") + ".png"
        im.convert("RGB").resize((640, 480), Image.NEAREST).save(os.path.join(out, name))
        print(os.path.join(out, name))


if __name__ == "__main__":
    main()
