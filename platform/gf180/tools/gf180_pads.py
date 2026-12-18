# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gf180 fabric pads: fpga[n] = BEL X0Y(12 - n//4)/{D,C,B,A}[n%4]. write_pcf(DESIGN) prints the design
pins + every other pad as nc[k] (a high-Z IO cell in the top module)."""
N_PADS = 48
IO_ROWS_LAST = 12
PADS_PER_TILE = 4
LETTERS = "DCBA"


def bel(n):
    return f"X0Y{IO_ROWS_LAST - n // PADS_PER_TILE}/{LETTERS[n % PADS_PER_TILE]}"


def write_pcf(design, nc_notes=None):
    """design = {pad: (signal, where)}; nc_notes = {pad: comment} for nc pads the top module drives itself (default
    "unused, high-Z"); returns the number of nc pads."""
    k = 0
    for n in range(N_PADS - 1, -1, -1):
        if n in design:
            sig, where = design[n]
            print(f"set_io {sig} {bel(n)} # fpga[{n}] {where}")
        else:
            note = (nc_notes or {}).get(n, "unused, high-Z")
            print(f"set_io nc[{k}] {bel(n)} # fpga[{n}] {note}")
            k += 1
    return k
