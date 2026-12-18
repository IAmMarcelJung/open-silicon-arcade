#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""menu_colours.py [rgb222|hex] NAME: the menu colours of menu_colours.h (the single source) for tools and Makefiles.
NAME = bg, fg, hi or hi_dim. rgb222 prints the RGB222 byte (0x..), hex the RRGGBB value."""
import os
import re
import sys

HEADER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "menu_colours.h")
CH_MAX, CH_FULL = 3, 255


def colours():
    """{'bg': (r, g, b), ...} from menu_colours.h."""
    src = open(HEADER).read()
    out = {}
    for name, v in re.findall(r"#define MENU_RGB_(\w+)\s+0x([0-9A-Fa-f]{6})u", src):
        n = int(v, 16)
        out[name.lower()] = (n >> 16 & 0xFF, n >> 8 & 0xFF, n & 0xFF)
    return out


def rgb222(c):
    lvl = lambda v: (v * CH_MAX + CH_FULL // 2) // CH_FULL
    return lvl(c[0]) << 4 | lvl(c[1]) << 2 | lvl(c[2])


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("rgb222", "hex") or sys.argv[2] not in colours():
        sys.exit(__doc__)
    c = colours()[sys.argv[2]]
    print(f"0x{rgb222(c):02X}" if sys.argv[1] == "rgb222" else "%02X%02X%02X" % c)
