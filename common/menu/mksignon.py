#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""mksignon.py OUT.cpp [--preview OUT.png] [--bg N] [--fg N] [--hi N]: the Wolf3D sign-on screen (engines/wolf4sdl/
signon.cpp) in the boot-menu style: the FABulous logo exactly as menu.c draws it (rectangles + font8x16 + the committed
tagline bitmap, menu_tagline.h), "GREYHOUND" and a DejaVu Sans line below. It is Wolf3D's loading screen: SignonProgress(pct) fills the logo's grid
squares gold in the boot menu's loading order (menu.c grid_fill, LOADING_GRID), SignonDone() fills the rest.

The screen is designed on the Greyhound fb grid (160x120): the shim samples the 320x200 screen at column 2x, row
y*200/120, so each grid cell drawn as the 2 x (rows up to the next sample) block shows exactly that cell on the fb;
host and DI-OWAS show the same blocks. Output: row runs (length, Wolf palette index) and SignonDraw(), which paints
them with VW_Bar: no 64000-byte picture. Colours are Wolf palette indices (--bg/--fg/--hi), by default the ones that
show menu_colours.h (all platforms' menu colours) exactly on TinyVGA (RGB222). Nothing else is drawn over it
(FinishSignon prints no text).

The output is committed, so builds need neither Pillow nor fonts; rerun this to change the screen (needs Pillow and
DejaVuSans.ttf, e.g. /usr/share/fonts/truetype/dejavu/). --preview: the grid as the Greyhound fb shows it (TinyVGA
RGB222 of each colour's fb byte, sdl_shim.cpp fb_colour), 4x, beside the 320x200 screen in the Wolf palette, 2x.
"""
import argparse
import os
import re
import sys

from menu_colours import colours, rgb222

HERE = os.path.dirname(os.path.abspath(__file__))
GAMES = os.path.normpath(os.path.join(HERE, "..", ".."))
FONT_H_FILE = os.path.join(HERE, "font8x16.h")
TAGLINE_H_FILE = os.path.join(HERE, "menu_tagline.h")
TAGLINE_VARIANT = "SANS10"                  # menu.mk MENU_TAGLINE_FONT default
PAL_FILE = os.path.join(GAMES, "engines", "wolf4sdl", "wolfpal.inc")
TTF = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LINE_TEXT = "Wolfenstein 3D engine (GPL)"
LINE_SIZE = 10
TITLE_TEXT = "GREYHOUND"

GRID_W, GRID_H = 160, 120                   # Greyhound fb (common/fb.h)
SCREEN_W, SCREEN_H = 320, 200
COL_STEP = SCREEN_W // GRID_W
RUN_MAX = 255

PCT_FULL = 100

# menu.c logo() constants (MENU_LOGO_BUILTIN)
PIN_L, PIN_W, PIN_GAP, PINS = 4, 2, 2, 4
FRAME, MARGIN, CELL, CELLS, BIG = 2, 2, 4, 5, 3
GRID = CELLS * CELL - 1
BODY = GRID + 2 * MARGIN + 2 * FRAME
ICON = BODY + 2 * (PIN_GAP + PIN_L)
PIN_PITCH = (BODY - 2 * FRAME) // PINS
WORD_GAP, WORD_SCALE, CAP_TOP, BASELINE, SMALL_GAP, TAG_GAP = 5, 2, 2, 12, 3, 3
FONT_W, FONT_H, FONT_FIRST = 8, 16, 32

# sign-on layout (grid pixels)
LOGO_W = ICON + WORD_GAP + 3 * FONT_W * WORD_SCALE + SMALL_GAP + 5 * FONT_W   # icon .. end of "ULOUS"
TITLE_GAP = 8                               # logo block to "GREYHOUND"
LINE_GAP = 4                                # "GREYHOUND" to the line


def c_array(path, name):
    src = open(path).read()
    body = re.search(name + r"\s*\[[^]]*\]\s*=\s*\{(.*?)\};", src, re.S).group(1)
    body = re.sub(r"//[^\n]*", "", body)
    return [int(v, 16) for v in re.findall(r"0x[0-9A-Fa-f]+", body)]


def tagline():
    src = open(TAGLINE_H_FILE).read()
    blk = re.search(r"#(?:el)?if MENU_TAGLINE_" + TAGLINE_VARIANT + r"\n(.*?)(?=\n#(?:elif|else))", src, re.S).group(1)
    w = int(re.search(r"MENU_TAGLINE_W (\d+)", blk).group(1))
    h = int(re.search(r"MENU_TAGLINE_H (\d+)", blk).group(1))
    data = [int(v, 16) for v in re.findall(r"0x[0-9A-Fa-f]+", blk.split("{", 1)[1])]
    rb = (w + 7) // 8
    return w, h, [[(data[y * rb + x // 8] >> (7 - x % 8)) & 1 for x in range(w)] for y in range(h)]


def menu_index(pal, c):
    """Wolf palette index for menu colour c (menu_colours.h): one the Greyhound fb shows as c's exact TinyVGA colour
    (sdl_shim.cpp fb_colour, both dither lsbs set), the nearest to c in RGB of those."""
    want = FB_EXACT | rgb222(c)
    cand = [i for i, p in enumerate(pal) if fb_colour(p) == want]
    assert cand, f"no Wolf palette colour shows as menu colour {c} on TinyVGA"
    return min(cand, key=lambda i: sum((pal[i][k] - c[k]) ** 2 for k in range(3)))


def wolf_palette():
    return [tuple(int(v) * 255 // 63 for v in m)
            for m in re.findall(r"RGB\(\s*(\d+),\s*(\d+),\s*(\d+)\)", open(PAL_FILE).read())]


class Canvas:
    def __init__(self, bg):
        self.px = [[bg] * GRID_W for _ in range(GRID_H)]
        self.cells = []                     # logo grid squares (x, y, w, h) in the loading fill order

    def rect(self, x, y, w, h, c):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.px[yy][xx] = c

    def glyph(self, font, x, y, ch, c, scale):
        g = font[(ord(ch) - FONT_FIRST) * FONT_H:(ord(ch) - FONT_FIRST + 1) * FONT_H]
        for r in range(FONT_H):
            for b in range(FONT_W):
                if (g[r] >> (FONT_W - 1 - b)) & 1:
                    self.rect(x + b * scale, y + r * scale, scale, scale, c)

    def text(self, font, x, y, s, c, scale=1):
        for ch in s:
            self.glyph(font, x, y, ch, c, scale)
            x += FONT_W * scale
        return x

    def bitmap(self, x, y, bits, c):
        for r, row in enumerate(bits):
            for b, on in enumerate(row):
                if on:
                    self.px[y + r][x + b] = c


def logo(cv, font, icon_x, logo_y, fg, hi):
    """menu.c logo() at (icon_x, logo_y); returns the bottom of the logo block. cv.cells: the grid squares in
    menu.c grid_fill order (row-major small squares, then the big one)."""
    bx, by = icon_x + PIN_L + PIN_GAP, logo_y + PIN_L + PIN_GAP
    cv.rect(bx, by, BODY, BODY, hi)
    cv.rect(bx + FRAME, by + FRAME, BODY - 2 * FRAME, BODY - 2 * FRAME, cv.px[0][0])
    off = FRAME + (BODY - 2 * FRAME - (PINS - 1) * PIN_PITCH - PIN_W) // 2
    for i in range(PINS):
        p = off + i * PIN_PITCH
        cv.rect(bx + p, logo_y, PIN_W, PIN_L, hi)
        cv.rect(bx + p, by + BODY + PIN_GAP, PIN_W, PIN_L, hi)
        cv.rect(icon_x, by + p, PIN_L, PIN_W, hi)
        cv.rect(bx + BODY + PIN_GAP, by + p, PIN_L, PIN_W, hi)
    gx, gy = bx + FRAME + MARGIN, by + FRAME + MARGIN
    for r in range(CELLS):
        for c in range(CELLS):
            if r < CELLS - BIG or c >= BIG:
                cv.cells.append((gx + c * CELL, gy + r * CELL, CELL - 1, CELL - 1))
    cv.cells.append((gx, gy + (CELLS - BIG) * CELL, BIG * CELL - 1, BIG * CELL - 1))
    for cell in cv.cells:
        cv.rect(*cell, fg)
    word_x = icon_x + ICON + WORD_GAP
    word_y = logo_y + (ICON - WORD_SCALE * BASELINE) // 2 - WORD_SCALE * CAP_TOP
    wx = cv.text(font, word_x, word_y, "FAB", fg, WORD_SCALE)
    cv.text(font, wx + SMALL_GAP, word_y + (WORD_SCALE - 1) * BASELINE, "ULOUS", fg)
    tw, th, tbits = tagline()
    tag_y = word_y + WORD_SCALE * BASELINE + TAG_GAP
    cv.bitmap(word_x, tag_y, tbits, hi)
    return max(tag_y + th, logo_y + ICON)


def render_line():
    sys.path.insert(0, HERE)
    from menu_tagline import render
    w, h, data = render(LINE_TEXT, TTF, LINE_SIZE)
    rb = (w + 7) // 8
    return w, h, [[(data[y * rb + x // 8] >> (7 - x % 8)) & 1 for x in range(w)] for y in range(h)]


def compose(bg, fg, hi):
    font = c_array(FONT_H_FILE, "font8x16")
    cv = Canvas(bg)
    lw, lh, lbits = render_line()
    title_w, title_h = len(TITLE_TEXT) * FONT_W, BASELINE   # capitals: font rows CAP_TOP .. BASELINE - 1
    logo_h = logo(Canvas(bg), font, 0, 0, fg, hi)                             # block height (drawn at y 0)
    total = logo_h + TITLE_GAP + (title_h - CAP_TOP) + LINE_GAP + lh
    y0 = (GRID_H - total) // 2
    bottom = logo(cv, font, (GRID_W - LOGO_W) // 2, y0, fg, hi)
    ty = bottom + TITLE_GAP - CAP_TOP
    cv.text(font, (GRID_W - title_w) // 2, ty, TITLE_TEXT, fg)
    ly = ty + BASELINE + LINE_GAP
    cv.bitmap((GRID_W - lw) // 2, ly, lbits, hi)
    return cv


def runs(px):
    out = []
    for row in px:
        x = 0
        while x < GRID_W:
            n = 1
            while x + n < GRID_W and row[x + n] == row[x] and n < RUN_MAX:
                n += 1
            out.append((n, row[x]))
            x += n
    return out


def write_cpp(path, rl, cells, bg, fg, hi):
    flat = [v for r in rl for v in r]
    rows = ",\n".join("    " + ",".join("%d" % v for v in flat[i:i + 32]) for i in range(0, len(flat), 32))
    crows = ",\n".join("    {%d, %d, %d, %d}" % c for c in cells)
    with open(path, "w", newline="\r\n") as f:
        f.write(f"""// SPDX-License-Identifier: Apache-2.0
// GENERATED by common/menu/mksignon.py (games repository) - do not edit, rerun it to change the screen.
// Sign-on screen: the FABulous logo as the Greyhound boot menu draws it, "{TITLE_TEXT}", "{LINE_TEXT}"
// (fonts: DejaVu, Bitstream Vera licence; logo: FABulous, Apache-2.0). Drawn on a {GRID_W}x{GRID_H} grid (the
// Greyhound fb): cell (x, y) covers screen columns {COL_STEP}x .. {COL_STEP}x+1 and rows y*{SCREEN_H}/{GRID_H} .. (y+1)*{SCREEN_H}/{GRID_H}-1.
// Colours: Wolf palette {bg} (background), {fg}, {hi}. Loading screen: the logo's grid squares turn {hi} in the
// boot menu's order (menu.c grid_fill) as the init progresses (SignonProgress, driven by the platform), all at
// SignonDone.

#include "wl_def.h"

#define SIGNON_GRID_W  {GRID_W}
#define SIGNON_GRID_H  {GRID_H}
#define SIGNON_COL     {COL_STEP}               // screen columns per grid cell
#define SIGNON_BG      {bg}
#define SIGNON_HI      {hi}
#define SIGNON_CELLS   {len(cells)}
#define SIGNON_PCT_FULL {PCT_FULL}

// Row-major runs over the grid, (length, colour) pairs; a run never crosses a row.
static const byte signon_runs[{len(flat)}] = {{
{rows}
}};

// Logo grid squares (x, y, w, h in grid cells) in fill order: square k turns SIGNON_HI at
// (k + 1) / SIGNON_CELLS of SIGNON_PCT_FULL.
static const byte signon_cells[SIGNON_CELLS][4] = {{
{crows}
}};

static bool signon_up;                  // on the screen, init still running
static unsigned signon_filled;          // squares shown in SIGNON_HI

// Grid rectangle -> screen rectangle.
static void SignonBar (int x, int y, int w, int h, int c)
{{
    int top = y * {SCREEN_H} / SIGNON_GRID_H;
    VW_Bar (x * SIGNON_COL, top, w * SIGNON_COL, (y + h) * {SCREEN_H} / SIGNON_GRID_H - top, c);
}}

void SignonDraw (void)
{{
    VW_Bar (0, 0, {SCREEN_W}, {SCREEN_H}, SIGNON_BG);
    int x = 0, y = 0;
    for (unsigned i = 0; i < sizeof signon_runs; i += 2)
    {{
        int n = signon_runs[i], c = signon_runs[i + 1];
        if (c != SIGNON_BG)
            SignonBar (x, y, n, 1, c);
        x += n;
        if (x == SIGNON_GRID_W)
        {{
            x = 0;
            y++;
        }}
    }}
    signon_up = true;
    signon_filled = 0;
}}

bool SignonUp (void)
{{
    return signon_up;
}}

static bool SignonFill (unsigned pct)
{{
    unsigned k = signon_filled;
    while (k < SIGNON_CELLS && (k + 1) * SIGNON_PCT_FULL <= pct * SIGNON_CELLS)
    {{
        const byte *c = signon_cells[k++];
        SignonBar (c[0], c[1], c[2], c[3], SIGNON_HI);
    }}
    bool changed = k != signon_filled;
    signon_filled = k;
    return changed;
}}

// Init progress 0..SIGNON_PCT_FULL: shows the squares it reached; nothing once SignonDone ran.
void SignonProgress (unsigned pct)
{{
    if (signon_up && SignonFill (pct))
        VW_UpdateScreen ();
}}

// Init done: all squares, shown; the platform sees SignonUp () false in this update.
void SignonDone (void)
{{
    if (!signon_up)
        return;
    SignonFill (SIGNON_PCT_FULL);
    signon_up = false;
    VW_UpdateScreen ();
}}
""")
    return len(flat)


# sdl_shim.cpp fb_colour(): palette colour -> fb byte (RGB222 + red/green dither lsbs)
CH_SHADES, CH_MAX = 7, 3
FB_EXACT = 0xC0                             # both dither lsbs set: the exact RGB222 colour


def fb_colour(c):
    r, g, b = c
    lvl = lambda v: (v * CH_MAX + 127) // 255
    if r == g == b:
        return 0xC0 | lvl(b) << 4 | lvl(b) << 2 | lvl(b)
    sh = lambda v: (v * (CH_SHADES - 1) + 127) // 255
    rs, gs = sh(r), sh(g)
    return (rs % 2 == 0) << 7 | (gs % 2 == 0) << 6 | (rs + 1) // 2 << 4 | (gs + 1) // 2 << 2 | lvl(b)


def tinyvga(byte, x, y):
    """fb byte -> RGB at fb pixel (x, y): a clear dither lsb shows level-1 on every other pixel (checkerboard)."""
    odd = (x + y) & 1
    r = (byte >> 4 & 3) - ((not byte >> 7 & 1) and odd)
    g = (byte >> 2 & 3) - ((not byte >> 6 & 1) and odd)
    return (max(r, 0) * 85, max(g, 0) * 85, (byte & 3) * 85)


def preview(path, px, pal):
    from PIL import Image
    fbim = Image.new("RGB", (GRID_W, GRID_H))
    fbim.putdata([tinyvga(fb_colour(pal[px[y][x]]), x, y) for y in range(GRID_H) for x in range(GRID_W)])
    scr = Image.new("RGB", (SCREEN_W, SCREEN_H))
    gy = [max(g for g in range(GRID_H) if g * SCREEN_H // GRID_H <= sy) for sy in range(SCREEN_H)]
    scr.putdata([pal[px[gy[sy]][sx // COL_STEP]] for sy in range(SCREEN_H) for sx in range(SCREEN_W)])
    fb4 = fbim.resize((GRID_W * 4, GRID_H * 4), Image.NEAREST)
    scr2 = scr.resize((SCREEN_W * 2, SCREEN_H * 2), Image.NEAREST)
    out = Image.new("RGB", (fb4.width + 16 + scr2.width, max(fb4.height, scr2.height)), (40, 40, 40))
    out.paste(fb4, (0, 0))
    out.paste(scr2, (fb4.width + 16, 0))
    out.save(path)
    fbim.save(os.path.splitext(path)[0] + "-fb160x120.png")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--preview")
    pal = wolf_palette()
    col = colours()
    ap.add_argument("--bg", type=int, default=menu_index(pal, col["bg"]))
    ap.add_argument("--fg", type=int, default=menu_index(pal, col["fg"]))
    ap.add_argument("--hi", type=int, default=menu_index(pal, col["hi"]))
    a = ap.parse_args()
    cv = compose(a.bg, a.fg, a.hi)
    n = write_cpp(a.out, runs(cv.px), cv.cells, a.bg, a.fg, a.hi)
    if a.preview:
        preview(a.preview, cv.px, pal)
    print(f"{a.out}: {n} B of runs")


if __name__ == "__main__":
    main()
