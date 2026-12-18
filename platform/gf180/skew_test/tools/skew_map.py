# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""skew_map: geometry of the skew_test probe, shared by the RTL generator (syn/gen_probe.py), the model
(tools/skew_model.py) and the decoders (pico/skew_decode.py imports nothing: it carries a copy of chain_order's rule).
Tap = (column, dir, row): dir 'up' = chain launched in Y12 running north, 'dn' = launched in Y1 running south."""
COLS = (1, 3, 7)                  # LUT4AB columns with a probe (X1 on the WARMBOOT terminal, X3/X7 on S_term_single)
ROWS = tuple(range(1, 13))        # Y1 (top) .. Y12 (bottom row, clock root side)
PAD_SHORT = 3                     # pad buffers before the chain, psel = 0
PAD_LONG = 4                      # psel = 1
PAD_BEL = "H"                     # pad buffers: LC H of the column's tiles, from the launch row inward
SHIFT_ROWS = (6, 7)               # PAD_BEL of these rows: the column's two shift flops (rows 1..6, rows 7..12)
RST_ROWS = (5, 8)                 # PAD_BEL of these rows: the column's two toggle-reset flops (rows 1..6, 7..12)
HALF = 6                          # rows 1..HALF = upper half column
N_PSEL = 2


def chain_order():
    """sticky chain stages from the first (gets 0) to the last (chain_out); the UART sends the last stage first"""
    order = []
    for c in COLS:
        order += [(c, "up", y) for y in reversed(ROWS)]
        order += [(c, "dn", y) for y in ROWS]
    return order


def sent_order():
    """tap of each sent sticky bit, in UART order"""
    return list(reversed(chain_order()))
