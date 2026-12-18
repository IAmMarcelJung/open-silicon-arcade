# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew2_map: geometry and window modes of the skew2_test probe, shared by the RTL generator (syn/gen_probe.py), the
model (tools/skew2_model.py) and the readers. pico/skew2_decode.py imports nothing: it carries a copy of the tap order
and the mode table (sim/check.py checks that both agree).
Chain = (column, dir): 'up' launched in Y12 running north to Y2, 'dn' launched in Y1 running south to Y11.
The launch tile holds the toggle, the 3 pad stages and the first chain node (the length mux), all in one tile.
Variant (env SKEW2_VARIANT, read at import): v2 (default, package skew2-*) or v2b (skew2b-*: ring L at the top of its
column, nothing downstream of it on the clock ripple; twin modes aL0n / aL3n with no control change at their start)."""
import os

VARIANTS = ("v2", "v2b")
VARIANT = os.environ.get("SKEW2_VARIANT", VARIANTS[0])
if VARIANT not in VARIANTS:
    raise ValueError(f"SKEW2_VARIANT {VARIANT!r}: one of {VARIANTS}")
COLS = (1, 3, 7)                  # LUT4AB columns with a probe (X1 on the WARMBOOT terminal, X3/X7 on S_term_single)
ROWS = tuple(range(1, 13))        # Y1 (top) .. Y12 (bottom row, clock root side)
DIRS = ("up", "dn")
LAUNCH = {"up": 12, "dn": 1}
TAP_ROWS = {"up": tuple(range(12, 1, -1)), "dn": tuple(range(1, 12))}   # chain order, launch row first
N_PAD = 3                         # pad stages; pad length L = 0..N_PAD stages between toggle and chain
N_L = N_PAD + 1
# launch tile BELs: chain node / tap capture / sticky of the chain, then the pad stages P1..P3 (P1 = first after the
# toggle at L = 3) in the letters the other chain leaves free in that row
BEL = {"tog": "A", "up": "B", "dn": "C", "eu": "D", "ed": "E", "su": "F", "sd": "G"}
PAD_BELS = {"up": ("C", "E", "G"), "dn": ("B", "D", "F")}
H_BEL = "H"
SHIFT_ROWS = (6, 7)               # H of these rows: the column's two shift flops (rows 1..6, rows 7..12)
RST_ROWS = (5, 8)                 # H of these rows: the column's two toggle-reset flops (rst | column hold)
HALF = 6                          # rows 1..HALF = upper half column
N_STK_SENT = 72                   # sticky bits per frame (9 bytes); the chain has fewer stages, the rest read 0

# ring oscillators (enable-gated, one NAND stage + buffers): stage list (tile, BEL) in signal order, NAND first
RING_V = tuple([(5, y, "B") for y in range(1, 13)] + [(5, y, "C") for y in range(12, 0, -1)])   # 11 S + 11 N hops
# ring L rows: v2 X2Y6/7 (UART control flops above it in X2, downstream on the clock ripple Y12 -> Y1); v2b X2Y1/2
# (the top of the column: no flop downstream)
RING_L_ROWS = {"v2": (6, 7), "v2b": (1, 2)}[VARIANT]
RING_L = tuple((2, y, b) for y in RING_L_ROWS for b in "ABCDEFGH")                              # 14 in-tile + 2 vertical
RINGS = {"V": RING_V, "L": RING_L}


def chains():
    return [(c, d) for c in COLS for d in DIRS]


def taps():
    """canonical tap order: column, up / dn, rows in chain order"""
    return [(c, d, y) for c, d in chains() for y in TAP_ROWS[d]]


def chain_order():
    """sticky chain stages from the first (gets 0) to the last (chain_out); the UART sends the last stage first"""
    return taps()


def sent_order():
    """tap of each sent sticky bit, in UART order (then N_STK_SENT - len zeros)"""
    return list(reversed(chain_order()))


# Window modes, cycled by skew2_ctrl (one per window, mode 0 after reset):
#   act  'all' = every chain toggles, 'single' = chain `ch` only (the other columns held in reset, the other chain of
#        its column held at its first node), 'quiet' = every column held in reset (no taps)
#   L    pad length (pad stages between the launch toggle and the chain)
#   ring None / 'V' / 'L': that ring oscillator runs and the edge counter counts it
#   twin (v2b only) True: the same controls as the mode before it, so nothing but acc changes at its window start
L_SINGLE = 3
MODES = ([{"act": "all", "ch": None, "L": L, "ring": None} for L in range(N_L)]
         + [{"act": "single", "ch": i, "L": L_SINGLE, "ring": None} for i in range(len(COLS) * len(DIRS))]
         + [{"act": "quiet", "ch": None, "L": L_SINGLE, "ring": r} for r in RINGS]
         + [{"act": "all", "ch": None, "L": L_SINGLE, "ring": r} for r in RINGS])
TWIN_L = (0, 3)                   # v2b: twins of aL0 and aL3 (chip 1 bands: aL0 at 5.7647 MHz, aL3 at 4.2462 MHz)
if VARIANT == "v2b":
    for _L in reversed(TWIN_L):
        _i = next(i for i, md in enumerate(MODES) if md["act"] == "all" and md["L"] == _L and not md["ring"])
        MODES.insert(_i + 1, dict(MODES[_i], twin=True))
N_MODES = len(MODES)


def chain_on(m, i):
    """chain i (index in chains()) toggles and counts in mode m"""
    a = MODES[m]["act"]
    return a == "all" or (a == "single" and MODES[m]["ch"] == i)


def col_on(m, c):
    return any(chain_on(m, i) for i, (cc, _) in enumerate(chains()) if cc == c)


def mode_tag(m):
    """short label: aL0 .. aL3 (all chains, pad L), aL0n / aL3n (their twins), s<col><u|d> (single chain), qR<ring> /
    aR<ring> (ring runs, chains quiet / all toggling)"""
    md = MODES[m]
    if md["ring"]:
        return ("q" if md["act"] == "quiet" else "a") + "R" + md["ring"]
    if md["act"] == "all":
        return f"aL{md['L']}" + ("n" if md.get("twin") else "")
    c, d = chains()[md["ch"]]
    return f"s{c}{d[0]}"
