#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""check.py <frames.txt> <ctl.txt> <ring V delay ns> <ring L delay ns>: tb_skew2's frames against its fault schedule
(CRC, seq, mode, exact failing taps, ring edge counts) and its per-window mode controls against tools/skew2_map.py;
pico/skew2_decode.py's tap order and mode table against tools/skew2_map.py. Variant: env SKEW2_VARIANT (as the RTL
the testbench ran)."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pico"))
sys.path.insert(0, str(HERE.parent / "tools"))
import skew2_decode as sd  # noqa: E402
import skew2_map as sm  # noqa: E402

sd.set_variant(sm.VARIANT)

T_CLK = 100.0             # tb_skew2
WIN_T_TB = 6
ACC_CLKS_TB = ((1 << WIN_T_TB) - 1) * sd.BAUD_DIV     # as skew2_decode.ACC_CLKS
CNT_TOL = 3               # edges: window edges vs ring phase
W_S1U = next(m for m in range(sm.N_MODES) if sm.mode_tag(m) == "s1u")     # tb_skew2 TB_W_S1U
EXPECT = {
    0: {(1, "up", 12), (7, "dn", 11), (3, "dn", 1)},
    1: {(1, "up", 5)},
    2: {(3, "dn", y) for y in range(4, 12)},
    3: {(3, "up", y) for y in range(2, 13)},
    W_S1U: {(1, "up", y) for y in range(2, 9)},
}


def table_ok():
    ok = True
    if sd.TAPS != sm.taps() or sd.CHAINS != sm.chains() or sd.N_MODES != sm.N_MODES:
        print("FAIL: pico/skew2_decode.py tap order / chains / mode count differ from tools/skew2_map.py")
        ok = False
    for m in range(sm.N_MODES):
        tag, act, ring = sd.MODES[m]
        want = tuple(i for i in range(len(sm.chains())) if sm.chain_on(m, i))
        if tag != sm.mode_tag(m) or act != want or ring != sm.MODES[m]["ring"]:
            print(f"FAIL: mode {m} decoder {sd.MODES[m]} vs map {sm.MODES[m]}")
            ok = False
    return ok


def main():
    frames_p, ctl_p, dly_v, dly_l = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
    period = {"V": 2 * len(sm.RING_V) * dly_v, "L": 2 * len(sm.RING_L) * dly_l}
    ok = table_ok()
    lines = [bytes.fromhex(x.strip()) for x in open(frames_p) if x.strip()]
    nfr = len(lines)
    if nfr != sm.N_MODES + 1:
        print(f"FAIL: {nfr} frames, want {sm.N_MODES + 1}")
        ok = False
    for n, fr in enumerate(lines):
        m = n % sm.N_MODES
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
        ring = sm.MODES[m]["ring"]
        cnt_want = ACC_CLKS_TB * T_CLK / period[ring] if ring else 0
        good = (d["seq"] == n % (1 << 4) and d["mode"] == m and got == want and abs(d["cnt"] - cnt_want) <= CNT_TOL)
        print(f"frame {n}: seq {d['seq']} mode {d['mode']} {sm.mode_tag(d['mode'])} cnt {d['cnt']} "
              f"(want {cnt_want:.1f}) fails {sorted(got)} -> {'ok' if good else 'FAIL'}")
        ok &= good
    for n, line in enumerate(open(ctl_p)):
        mode, hold, on, sel, ring = line.split()
        m = int(mode)
        h, o, s, r = int(hold, 16), int(on, 16), int(sel, 16), int(ring, 16)
        md = sm.MODES[m]
        wh = sum((0 if sm.col_on(m, c) else 1) << i for i, c in enumerate(sm.COLS))
        wo = sum((1 if sm.chain_on(m, i) else 0) << i for i in range(len(sm.chains())))
        ws = (1 << md["L"]) if md["L"] < sm.N_PAD else 0
        wr = sum((1 if md["ring"] == k else 0) << i for i, k in enumerate(sm.RINGS))
        good = m == n % sm.N_MODES and (h, o, s, r) == (wh, wo, ws, wr)
        if not good:
            print(f"FAIL window {n}: mode {m} controls {line.strip()}, want hold {wh:x} on {wo:x} sel {ws:x} ring {wr:x}")
        ok &= good
    if lines:                                    # decoder: a corrupted frame must fail the CRC
        bad = bytearray(lines[-1])
        bad[3] ^= 1
        if sd.decode(bytes(bad)) is not None:
            print("FAIL: CRC accepts a flipped bit")
            ok = False
    print("CHECK PASS" if ok else "CHECK FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
