#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""logo_ring.py IN.bin OUT.bin: tag the dot ring of the DI-OWAS logo (common/menu/mkimg.py output, RGB222) for the
game menu's loading animation. The logo's white dots (a 7 x 7 grid, ring two dots wide: 24 outer, 16 inner) get
palette index RING_CORE + k, their anti-aliased edge pixels RING_EDGE + k, k = position on the ring: outer ring
clockwise from the top-left dot, then the inner ring the same way. The menu (menu/main.c) sets these palette entries
(white / grey, lit: gold) and lights the outer ring while it loads a game, the game the inner ring while it starts
(menu_progress.h). A logo without such a ring (e.g. FABulous) is passed through unchanged."""
import os, struct, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "common", "menu"))
from menu_colours import colours, rgb222

RING_CORE, RING_EDGE = 64, 128          # palette bases (menu_progress.h MENU_RING_CORE / MENU_RING_EDGE)
WHITE = 0x3F                            # the logo's white dots (RGB222)
BG = rgb222(colours()["bg"])            # mkimg.py --key-bg: the menu background (common/menu/menu_colours.h)
GRID, OUTER, INNER = 7, 24, 16


def ring_order(n):
    """grid cells (row, col) of the ring of an n x n grid, clockwise from the top-left corner"""
    top = [(0, c) for c in range(n)]
    right = [(r, n - 1) for r in range(1, n)]
    bottom = [(n - 1, c) for c in range(n - 2, -1, -1)]
    left = [(r, 0) for r in range(n - 2, 0, -1)]
    return top + right + bottom + left


def main():
    src, dst = sys.argv[1], sys.argv[2]
    data = open(src, "rb").read()
    w, h = struct.unpack("<HH", data[:4])
    px = bytearray(data[4:])
    # white blobs (4-connected)
    seen, blobs = set(), []
    for y in range(h):
        for x in range(w):
            if px[y * w + x] == WHITE and (x, y) not in seen:
                stack, pts = [(x, y)], []
                seen.add((x, y))
                while stack:
                    a, b = stack.pop()
                    pts.append((a, b))
                    for c, e in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                        if 0 <= c < w and 0 <= e < h and (c, e) not in seen and px[e * w + c] == WHITE:
                            seen.add((c, e))
                            stack.append((c, e))
                blobs.append(pts)
    dots = [b for b in blobs if len(b) >= 8]
    cen = [(sum(p[0] for p in b) / len(b), sum(p[1] for p in b) / len(b)) for b in dots]
    # the grid: the leftmost GRID distinct dot columns and the topmost GRID rows among them
    left = sorted(range(len(dots)), key=lambda i: cen[i][0])
    cols = []
    for i in left:
        if not cols or cen[i][0] - cols[-1] > 3:
            cols.append(cen[i][0])
        if len(cols) == GRID:
            break
    grid_dots = [i for i in range(len(dots)) if cen[i][0] <= cols[-1] + 3]
    rows = []
    for i in sorted(grid_dots, key=lambda i: cen[i][1]):
        if not rows or cen[i][1] - rows[-1] > 3:
            rows.append(cen[i][1])
    cell = {}
    for i in grid_dots:
        c = min(range(len(cols)), key=lambda k: abs(cols[k] - cen[i][0]))
        r = min(range(len(rows)), key=lambda k: abs(rows[k] - cen[i][1]))
        cell[(r, c)] = i
    order = ring_order(GRID) + [(r + 1, c + 1) for r, c in ring_order(GRID - 2)]
    if len(cols) != GRID or len(rows) != GRID or any(rc not in cell for rc in order) or len(order) != OUTER + INNER:
        print("%s: no %dx%d dot ring found, logo unchanged" % (src, GRID, GRID))
        open(dst, "wb").write(data)
        return
    for k, rc in enumerate(order):
        pts = dots[cell[rc]]
        for x, y in pts:
            px[y * w + x] = RING_CORE + k
        for x, y in pts:                       # edge: non-background neighbours (8-connected) of the dot
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    c, e = x + dx, y + dy
                    if 0 <= c < w and 0 <= e < h and px[e * w + c] < RING_CORE and px[e * w + c] != BG:
                        px[e * w + c] = RING_EDGE + k
    open(dst, "wb").write(data[:4] + px)
    print("%s: %d ring dots tagged (%d outer, %d inner)" % (dst, len(order), OUTER, INNER))


if __name__ == "__main__":
    main()
