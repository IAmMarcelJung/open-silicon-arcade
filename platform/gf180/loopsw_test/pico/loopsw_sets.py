# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
# loopsw_sets: RegFile contents that switch the X4Y12 loop (README.md "Content sets"). MicroPython and host.
# Loop (blank-fabric routing): B_ADR = {BD0, BD3, 0, BD1, BD0} (B_ADR4..0). State s = BD0 | BD1 << 1 | BD3 << 2 (the
# notation of our SPICE loop model); the content is a map g: s -> next s. BD0 drives two address bits,
# B0 and B4, which change at different times: all 32 words are filled as if one of them alone decides (DEC_B0: the
# word at address a = the word at a with B4 := B0; DEC_B4: B0 := B4), so the skew cannot
# read a word outside the map. B_ADR2 is constant 0: the words with B2 = 1 repeat those with B2 = 0.
RF_WORDS = 32
N_STATES = 8
DEC_B0, DEC_B4 = 0, 4                 # address bit that carries BD0 for the fill
ADR_B1, ADR_B3 = 1, 3                 # address bits of BD1, BD3
WORD_BIT = (0, 1, 3)                  # state bit k -> BD bit (BD2 unused: 0)

# name: (map g, fill, what it does)
SETS = (
    ("still0", (0, 0, 0, 0, 0, 0, 0, 0), DEC_B0, "fixed point 0 from every state: loop still, all BD low"),
    ("still7", (7, 7, 7, 7, 7, 7, 7, 7), DEC_B0, "fixed point 7: loop still, BD0 BD1 BD3 high"),
    ("ring_b0", (1, 0, 3, 2, 5, 4, 7, 6), DEC_B0, "BD0 toggles (2-cycle) through B_ADR0; BD1 BD3 hold"),
    ("ring_b0_b4", (1, 0, 3, 2, 5, 4, 7, 6), DEC_B4, "as ring_b0, through B_ADR4"),
    ("ring_b1", (2, 3, 0, 1, 6, 7, 4, 5), DEC_B0, "BD1 toggles (2-cycle); BD0 BD3 hold"),
    ("ring_b3", (4, 5, 6, 7, 0, 1, 2, 3), DEC_B0, "BD3 toggles (2-cycle); BD0 BD1 hold"),
    ("ring_all", (7, 6, 5, 4, 3, 2, 1, 0), DEC_B0, "every bit toggles on its own (three 2-cycles at once)"),
    ("gray4", (1, 3, 0, 2, 5, 7, 4, 6), DEC_B0, "4-cycle 0 1 3 2 (BD3 holds), one bit per step"),
    ("gray6", (1, 3, 3, 7, 0, 4, 4, 6), DEC_B0, "6-cycle 0 1 3 7 6 4, one bit per step"),
    ("gray8", (1, 3, 6, 2, 0, 4, 7, 5), DEC_B0, "8-cycle 0 1 3 2 6 7 5 4, one bit per step"),
    ("race3", (3, 3, 3, 5, 0, 0, 0, 0), DEC_B0, "3-cycle 0 3 5 with two bits per step: races (info)"),
)
OFF, ON = "still0", "ring_all"        # victim sweep: loop still / all three bits running


def word(s):
    """RegFile word holding next state s"""
    return sum((s >> k & 1) << b for k, b in enumerate(WORD_BIT))


def state(a, dec):
    """loop state an address stands for (the fill rule)"""
    return (a >> dec & 1) | (a >> ADR_B1 & 1) << 1 | (a >> ADR_B3 & 1) << 2


def words(g, dec):
    return [word(g[state(a, dec)]) for a in range(RF_WORDS)]


def get(name):
    for s in SETS:
        if s[0] == name:
            return s
    raise ValueError("no content set " + name)


def as_map(ws):
    """the map g the 8 loop addresses of a content hold (power-up contents: the other words may differ)"""
    out = []
    for s in range(N_STATES):
        d0, d1, d3 = s & 1, s >> 1 & 1, s >> 2 & 1
        a = d0 | d1 << ADR_B1 | d3 << ADR_B3 | d0 << DEC_B4
        w = ws[a]
        out.append((w >> WORD_BIT[0] & 1) | (w >> WORD_BIT[1] & 1) << 1 | (w >> WORD_BIT[2] & 1) << 2)
    return out
