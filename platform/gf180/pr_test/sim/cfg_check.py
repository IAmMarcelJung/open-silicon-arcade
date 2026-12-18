#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""cfg_check.py <chip ip dir> <dir with pr_a.bit pr_b.bit + packets> <outdir>: run sim/tb_cfg.sv (the chip's SPI
receiver + config FSM RTL) on transfer sequences, one CS-low transfer each, and compare every config latch after each
transfer with tools/bit_partial.py's emulator. Sequences:
  main   full A, then partial packets one after another (the board sequence of pico/pr_run.py)
  word   full A, a stray 0x00 word in its own transfer, a2b      -> a2b applies (whole words keep alignment)
  byte   full A, a stray 0x00 byte in its own transfer, a2b      -> a2b IGNORED: CS high does not reset the receiver's
                                                                    bit counter, only chip reset does"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import bit_partial as bp  # noqa: E402

STRAY_WORD = bytes(4)
STRAY_BYTE = bytes(1)
MAIN = ("pr_a.bit", "pr_c3_b.bin", "pr_a2b.bin", "pr_b2a.bin", "pr_empty.bin", "pr_c3_b.bin", "pr_a2b.bin",
        "pr_b2a.bin")
# name: (transfers, index of the transfer whose effect must be absent, or None)
SEQS = {
    "main": (MAIN, None),
    "word": (("pr_a.bit", STRAY_WORD, "pr_a2b.bin"), None),
    "byte": (("pr_a.bit", STRAY_BYTE, "pr_a2b.bin"), 2),
}
RTL = ("fabric_config/fabric_spi_receiver.sv", "fabric_config/fabric_config.sv")


def load(pkdir, t):
    return t if isinstance(t, bytes) else (pkdir / t).read_bytes()


def snaps(path):
    out, cur = [], None
    for ln in path.read_text().split("\n"):
        if ln.startswith("snap"):
            _, _, bc, conf, busy = ln.split()
            cur = {"busy_clks": int(bc), "configured": int(conf), "busy": int(busy), "lat": []}
            out.append(cur)
        elif ln:
            cur["lat"].append(int(ln, 16))
    return out


def expect_lat(state):
    lat = []
    for c in range(bp.NCOLS):
        for f in range(bp.NFRAMES):
            lat += list(state.get((c, f), (0,) * bp.NROWS))
    return lat


def main():
    ip, pkdir, out = (Path(a).resolve() for a in sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    vvp = out / "tb_cfg.vvp"
    subprocess.run(["iverilog", "-g2012", "-o", str(vvp), str(HERE / "tb_cfg.sv")] + [str(ip / f) for f in RTL],
                   check=True)
    fail = 0
    for name, (seq, skip) in SEQS.items():
        data = [load(pkdir, t) for t in seq]
        (out / ("%s_bytes.hex" % name)).write_text("\n".join("%02x" % b for d in data for b in d) + "\n")
        (out / ("%s_lens.hex" % name)).write_text("\n".join("%04x" % len(d) for d in data) + "\n0000\n")
        res = out / ("%s_snaps.txt" % name)
        subprocess.run(["vvp", "-n", str(vvp), "+BYTES=%s" % (out / ("%s_bytes.hex" % name)),
                        "+LENS=%s" % (out / ("%s_lens.hex" % name)), "+OUT=%s" % res], check=True, cwd=out,
                       stdout=subprocess.DEVNULL)
        got = snaps(res)
        state, conf = {}, None
        for k, d in enumerate(data):
            if k != skip:
                w = [int.from_bytes(d[i:i + 4], "big") for i in range(0, len(d) - len(d) % 4, 4)]
                state, c = bp.emulate(w, state)
                conf = c if c is not None else conf
            g = got[k] if k < len(got) else None
            ok = g is not None and g["lat"] == expect_lat(state) and not g["busy"] and \
                (conf is None or g["configured"] == int(conf))
            fail |= not ok
            label = seq[k] if isinstance(seq[k], str) else "stray %d B" % len(seq[k])
            print("%-5s %d %-13s %-4s busy %6d clk, configured %s%s" % (
                name, k, label, "OK" if ok else "FAIL", g["busy_clks"] if g else -1, g["configured"] if g else "-",
                " (expected: ignored)" if k == skip else ""))
    print("PASS" if not fail else "FAIL")
    sys.exit(fail)


if __name__ == "__main__":
    main()
