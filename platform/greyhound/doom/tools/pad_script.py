#!/usr/bin/env python3
"""pad_script.py gen OUT | check LOG STREAM_MS [sound]: scripted SNES pad session for Doom PAD=1 PAD_LOG=1 under
rvsim -u (sound: the image has SOUND=1, the volume values are checked).

gen: one PAD_UART packet per keepalive slot (PAD_KEEPALIVE_MS) carrying the mask held at that time; rvsim -u
spreads the bytes evenly (PAD_KEEPALIVE_MS / 4 each), so a 1-slot press = one packet (tap latch test).
Scenario: attract demo -> Start (menu) -> A A A (new game, episode 1, default skill) -> walk, turn, fire tap,
next-weapon tap, automap on/off, menu on/off; then the stream ends -> timeout releases everything.
check: the i_pad.c log (E/S/G lines) shows the expected key events in order, the game started from the pad,
no key left down, and prints the poll gap / overrun stats."""
import sys

SYNC = 0xA5
POLY = 0x07
PACKET_LEN = 4
KEEPALIVE_MS = 50
BITS = {"B": 0, "Y": 1, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7,
        "A": 8, "X": 9, "L": 10, "R": 11}
TAP_MS = KEEPALIVE_MS              # one packet: shorter than any Doom poll gap
PRESS_MS = 3 * KEEPALIVE_MS
SOUND_ARG = "sound"               # check: the image has SOUND=1, so the volume values are checked too

# Doom key codes (doomdef.h) and gamestates (GS_LEVEL = 0, GS_DEMOSCREEN = 3).
KEY_ESCAPE, KEY_ENTER, KEY_TAB = 27, 13, 9
KEY_UP, KEY_RIGHT, KEY_RCTRL = 0xAD, 0xAE, 0x80 + 0x1D
KEY_FIST = ord("1")                # next weapon from the pistol with no other weapon = fist
GS_LEVEL = 0

# (start ms from stream start, buttons, hold ms, expected key down or None)
SCENARIO = [
    (1500, "A+UP+X", PRESS_MS, None),          # during the demo: ignored (only Start passes)
    (3000, "START", PRESS_MS, KEY_ESCAPE),     # demo -> main menu
    (4500, "A", PRESS_MS, KEY_ENTER),          # New Game -> episode
    (6000, "A", PRESS_MS, KEY_ENTER),          # episode 1 -> skill
    (7500, "A", PRESS_MS, KEY_ENTER),          # skill -> level
    (16000, "UP", 8000, KEY_UP),               # walk (long: poll gaps in real scenes)
    (26500, "RIGHT", 500, KEY_RIGHT),          # turn
    (27500, "A", TAP_MS, KEY_RCTRL),           # fire tap
    (29000, "X", TAP_MS, KEY_FIST),            # next weapon tap
    (30500, "SELECT", PRESS_MS, KEY_TAB),      # automap on
    (32000, "SELECT", PRESS_MS, KEY_TAB),      # automap off
    (33500, "START", PRESS_MS, KEY_ESCAPE),    # menu
    (35000, "START", PRESS_MS, KEY_ESCAPE),    # menu off
    (36500, "SELECT", 1000, None),             # Select held: L = volume down, no automap on release
    (36800, "L", PRESS_MS, None),
    (38500, "SELECT", 1200, None),             # Select held: R R = volume up twice
    (38800, "R", PRESS_MS, None),
    (39200, "R", PRESS_MS, None),
]
END_MS = 41000
VOL_START = 4                      # SND_VOL build default
VOLS = [VOL_START - 1, VOL_START, VOL_START + 1]
CHORD = (36500, 39700)             # no key events from the chords



def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ POLY) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def mask_at(t):
    m = 0
    for start, names, hold, _ in SCENARIO:
        if start <= t < start + hold:
            for n in names.split("+"):
                m |= 1 << BITS[n]
    return m


def gen(out):
    s = bytearray()
    for t in range(0, END_MS, KEEPALIVE_MS):
        m = mask_at(t)
        lo, hi = m & 0xFF, m >> 8
        s += bytes([SYNC, lo, hi, crc8([lo, hi])])
    open(out, "wb").write(s)
    return 0


def check(log, stream_ms, sound=False):
    events, states, gaps, vols = [], [], [], []
    for ln in open(log, errors="replace"):
        f = ln.split()
        if not f or f[0] not in "ESGV" or len(f[0]) != 1:
            continue
        if f[0] == "E" and len(f) == 5:
            events.append((int(f[1]), f[3], int(f[4])))
        elif f[0] == "S" and len(f) == 5:
            states.append(tuple(int(x) for x in f[1:]))
        elif f[0] == "V" and len(f) == 3:
            vols.append(int(f[2]))
        elif f[0] == "G" and len(f) == 7:
            gaps.append(tuple(int(x) for x in f[1:]))
    errs = []
    downs = [k for _, d, k in events if d == "d"]
    first = SCENARIO[[k for *_, k in SCENARIO].index(KEY_ESCAPE)][0] + stream_ms
    early = [e for e in events if e[0] < first]
    if early:
        errs.append("events before the first Start (demo filter): %s" % early)
    want = [k for *_, k in SCENARIO if k is not None]
    i, lat = 0, []
    starts = [st for st, *_, k in SCENARIO if k is not None]
    for t, d, k in events:
        if d == "d" and i < len(want) and k == want[i]:
            lat.append(t - stream_ms - starts[i])
            i += 1
    if i < len(want):
        errs.append("missing key down %d (#%d of %d); downs %s" % (want[i], i + 1, len(want), downs))
    held = {}
    for _, d, k in events:
        held[k] = held.get(k, 0) + (1 if d == "d" else -1)
    stuck = [k for k, n in held.items() if n]
    if stuck:
        errs.append("keys left down/unbalanced: %s" % stuck)
    if not any(gs == GS_LEVEL and not demo and not menu for _, gs, demo, menu in states):
        errs.append("no player game (gamestate level, no demo, no menu)")
    # Without sound (SOUND=0) S_SetSfxVolume changes nothing: only the chord steps themselves are checked there.
    if sound and vols != VOLS:
        errs.append("volume steps %s, want %s" % (vols, VOLS))
    if not sound and len(vols) != len(VOLS):
        errs.append("volume steps %d, want %d (no-sound image: values not checked)" % (len(vols), len(VOLS)))
    lo, hi = (stream_ms + t for t in CHORD)
    leak = [e for e in events if lo <= e[0] < hi]
    if leak:
        errs.append("key events during the Select chords: %s" % leak)
    gap_max = max((g[1] for g in gaps), default=-1)
    last = gaps[-1] if gaps else None
    print("events %d (downs %d), states %d, max poll gap %d ms, last G %s" % (len(events), len(downs), len(states),
                                                                          gap_max, last))
    print("press -> key down latency ms (packet start to event): %s" % lat)
    print("volume steps %s" % vols)
    print("\n".join(errs) or "PASS")
    return 1 if errs else 0


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("gen", "check") or (sys.argv[1] == "check" and len(sys.argv) < 4):
        sys.exit(__doc__)
    sys.exit(gen(sys.argv[2]) if sys.argv[1] == "gen" else
             check(sys.argv[2], int(sys.argv[3]), len(sys.argv) > 4 and sys.argv[4] == SOUND_ARG))
