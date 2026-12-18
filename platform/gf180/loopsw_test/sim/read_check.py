#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""read_check.py: tools/loopsw_read.py onsets() on synthetic sweeps of one tap: a sharp threshold (onset exact to
half a cell), a saturated fail count (more frames than TAP_CHARS can count, as in board run 1), an alias (the tap
passes again at short periods: no onset)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import loopsw_read as lr  # noqa: E402

T_LO, T_HI, T_STEP = 80.0, 200.0, 1.0      # ns
T_ON = 120.0                                # threshold of the sharp tap
ALIAS = (90.0, 100.0)                       # alias: passes in this band, fails between it and T_ON
WINS, SAT_FRAMES = 2, 22


def sweep(fails, frames=WINS):
    """steps as parse() gives them: tap 0 of the near ruler, fails(T) -> failing frames"""
    out, t = [], T_LO
    while t <= T_HI:
        c = min(fails(t), len(lr.TAP_CHARS) - 1)
        out.append({"f": lr.NS_PER_US * lr.MHZ / t, "frames": frames,
                    "taps": {"near": lr.TAP_CHARS[c] + "." * (lr.NTAP - 1)}})
        t += T_STEP
    return out


def main():
    errs = []
    sharp = lr.onsets(sweep(lambda t: WINS if t < T_ON else 0), "near")[0]
    if sharp is None or abs(sharp - T_ON) > T_STEP:
        errs.append(f"sharp onset {sharp}, want {T_ON}")
    sat = lr.onsets(sweep(lambda t: SAT_FRAMES if t < T_ON else 0, SAT_FRAMES), "near")[0]
    if sat is None or abs(sat - T_ON) > T_STEP:
        errs.append(f"saturated onset {sat}, want {T_ON}")
    alias = lr.onsets(sweep(lambda t: 0 if ALIAS[0] <= t < ALIAS[1] else (WINS if t < T_ON else 0)), "near")[0]
    if alias is not None:
        errs.append(f"alias onset {alias}, want none")
    print("READ CHECK PASS" if not errs else "READ CHECK FAIL: " + "; ".join(errs))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
