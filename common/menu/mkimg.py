#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""mkimg.py IN.png OUT.bin WIDTH [--format rgb222|rgb332] [--dither none|bayer|fs] [--key-bg VALUE] [--preview OUT.png]:
menu logo converter. Scales an image to WIDTH (aspect kept) and quantises it to a direct-colour 8-bit pixel format:
  rgb222  byte = 0 0 R1 R0 G1 G0 B1 B0 (DI-OWAS menu, identity palette)
  rgb332  byte = R2 R1 R0 G2 G1 G0 B1 B0
--dither none = nearest level per channel. --key-bg replaces the (bluish) background by VALUE (a pixel byte of the
chosen format) and keeps the light/yellow foreground. OUT.bin = u16 width, u16 height, then width*height bytes.
--preview writes the quantised image 2x scaled."""
import argparse, struct
from PIL import Image

FORMATS = {"rgb222": (2, 2, 2), "rgb332": (3, 3, 2)}   # bits per channel R, G, B (packed R high, B low)

ap = argparse.ArgumentParser()
ap.add_argument("src"); ap.add_argument("out"); ap.add_argument("width", type=int)
ap.add_argument("--format", default="rgb222", choices=sorted(FORMATS))
ap.add_argument("--dither", default="bayer", choices=["none", "bayer", "fs"])
ap.add_argument("--preview")
ap.add_argument("--key-bg", type=lambda v: int(v, 0), help="replace the (bluish) background by this pixel value; keeps white/yellow")
a = ap.parse_args()
bits = FORMATS[a.format]
top = [(1 << b) - 1 for b in bits]                     # highest level per channel
im = Image.open(a.src).convert("RGB")
h = round(im.height * a.width / im.width)
im = im.resize((a.width, h), Image.LANCZOS)
B4 = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]
px = [[list(im.getpixel((x, y))) for x in range(a.width)] for y in range(h)]
out = bytearray()
for y in range(h):
    for x in range(a.width):
        r, g, b = px[y][x]
        if a.dither == "bayer":
            t = (B4[y % 4][x % 4] + 0.5) / 16 - 0.5        # -0.5 .. 0.5 of one level
            q = [max(0, min(m, int(c * m / 255 + 0.5 + t))) for c, m in zip((r, g, b), top)]
        else:
            q = [max(0, min(m, int(round(c * m / 255)))) for c, m in zip((r, g, b), top)]
            if a.dither == "fs":
                for i, c in enumerate((r, g, b)):
                    e = c - q[i] * 255 / top[i]
                    for dx, dy, w in ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1)):
                        if 0 <= x + dx < a.width and y + dy < h:
                            px[y + dy][x + dx][i] += e * w / 16
        v = q[0] << (bits[1] + bits[2]) | q[1] << bits[2] | q[2]
        if a.key_bg is not None:
            r0, g0, b0 = im.getpixel((x, y))
            fg = (r0 > 140 and g0 > 110) or min(r0, g0, b0) > 150    # yellow lettering, white dots/text
            v = v if fg else a.key_bg
        out.append(v)
open(a.out, "wb").write(struct.pack("<HH", a.width, h) + out)
if a.preview:
    def rgb(v):
        q = (v >> (bits[1] + bits[2]) & top[0], v >> bits[2] & top[1], v & top[2])
        return tuple(round(c * 255 / m) for c, m in zip(q, top))
    pv = Image.new("RGB", (a.width, h))
    pv.putdata([rgb(v) for v in out])
    pv.resize((a.width * 2, h * 2), Image.NEAREST).save(a.preview)
print("%s: %dx%d %s, %d bytes" % (a.out, a.width, h, a.format, len(out) + 4))
