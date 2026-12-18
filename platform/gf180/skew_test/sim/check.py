#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py <frames.txt>: tb_skew_test's frames against its fault schedule (CRC, seq, psel, exact failing taps), and
pico/skew_decode.py's tap order against tools/skew_map.py."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
sys.path.insert(0, str(HERE.parent / "tools"))
import skew_decode as sd  # noqa: E402
import skew_map as sm  # noqa: E402

N_PSEL = 2
EXPECT = {
    0: set(), 1: set(), 5: set(),
    2: {(1, "up", 5)},
    3: {(3, "dn", y) for y in range(4, 13)},
    4: {(7, "dn", 12), (1, "up", 12), (3, "dn", 1)},
}


def main():
    ok = True
    if sd.COLS != sm.COLS or sd.N_ROWS != len(sm.ROWS) or sd.sent_taps() != sm.sent_order():
        print("FAIL: pico/skew_decode.py tap order differs from tools/skew_map.py")
        ok = False
    lines = [bytes.fromhex(x.strip()) for x in open(sys.argv[1]) if x.strip()]
    if len(lines) != len(EXPECT):
        print(f"FAIL: {len(lines)} frames, want {len(EXPECT)}")
        ok = False
    for n, fr in enumerate(lines):
        if fr[0] != sd.MAGIC or fr[-1] != sd.TRAIL or len(fr) != sd.N_BYTES:
            print(f"FAIL frame {n}: framing {fr.hex()}")
            ok = False
            continue
        d = sd.decode(fr)
        if d is None:
            print(f"FAIL frame {n}: CRC")
            ok = False
            continue
        got = {t for t, f in zip(sd.TAPS, d["fail"]) if f}
        want = EXPECT.get(n, set())
        good = d["seq"] == n and d["psel"] == n % N_PSEL and got == want
        print(f"frame {n}: seq {d['seq']} psel {d['psel']} fails {sorted(got)} -> {'ok' if good else 'FAIL'}")
        ok &= good
    # decoder: a corrupted frame must fail the CRC
    if lines:
        bad = bytearray(lines[-1])
        bad[3] ^= 1
        if sd.decode(bytes(bad)) is not None:
            print("FAIL: CRC accepts a flipped bit")
            ok = False
    print("CHECK PASS" if ok else "CHECK FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
