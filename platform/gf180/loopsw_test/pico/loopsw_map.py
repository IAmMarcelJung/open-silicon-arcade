# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_map: placement of the pinned cells of loopsw_test (syn/gen_ruler.py, tools/loopsw_fasm.py) and the frame
layout (rtl/loopsw_ctrl.sv, pico/loopsw_decode.py). Plain Python: the Pico imports it too.

Rulers (README.md "Victim"): per ruler a toggle flop launches a chain of NTAP LUT buffers that alternates between
columns X3 and X5, so every hop crosses the RegFile column X4. Tap k = chain node k, captured by a sticky flop in the
same column and letter, one row further in (CHAIN_ROW +- 1)."""
LETTERS = "ABCDEF"                    # chain / sticky LCs per tile; near: X3Y12.G = B2_BEL, H = probes
COLS = (3, 5)                         # node k in COLS[k % 2], letter LETTERS[k // 2]
NTAP = len(LETTERS) * len(COLS)
RULERS = (                            # name, chain row, sticky row, toggle BEL
    ("near", 12, 11, "X2Y12.A"),
    ("far", 1, 2, "X2Y1.A"),
)
RF_BEL = "X4Y12/A"                    # the RegFile whose loop is switched (README.md "Loop")
PROBE_BELS = {"probe_a": "X5Y12.H", "probe_b": "X3Y12.H"}
B2_BEL = "X3Y12.G"                    # constant-0 LUT: the blank fabric's source of B_ADR2 (tools/loopsw_lock.py)

# frame (8N1, LSB first, baud = clk / BAUD_DIV), one per window of WIN_CLKS clk:
#   A5 | seq | status | near[7:0] near[11:8] | far[7:0] far[11:8] | 32 x {0, word} | xor of bytes 1..38 | 5A
BAUD_DIV = 16
WIN_T = 11                            # window = 2^WIN_T ticks
WIN_CLKS = BAUD_DIV << WIN_T
MAGIC, TRAIL = 0xA5, 0x5A
RF_WORDS = 32
WORD_MASK = 0x0F                      # RAM bytes = {0, word}
IDX_SEQ, IDX_STATUS, IDX_STK, IDX_RAM = 1, 2, 3, 7
STK_BYTES = 2
IDX_CHK = IDX_RAM + RF_WORDS
N_BYTES = IDX_CHK + 2
UART_BITS = 10
STATUS_PSEL, STATUS_PEN = 0x40, 0x80  # status = {pen, psel, writes done mod 64}
WCNT_MASK = 0x3F

# commands (Pico -> fabric, same baud)
CMD_WRITE = 0x57                      # then RF_WORDS bytes: low nibble -> word 0, 1, ..
CMD_CFG = 0x60                        # | PEN | PSEL
CFG_PSEL, CFG_PEN = 1, 2


def node(k, row):
    return "X%dY%d.%s" % (COLS[k % 2], row, LETTERS[k // 2])
