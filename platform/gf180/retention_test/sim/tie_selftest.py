#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""tie_selftest.py <work dir> [<fabulous dir>]: common/tools/tie_check.py must pass the tied fasm of a build work dir
(design.fasm, design_untied.fasm, design_out.json: build.sh tieoff-* or any tied package) and fail on broken ones:
untied, one tie removed, a design mux re-selected, a used cell's default input chain re-selected (when the design has
one; skipped otherwise)."""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
TOOLS = ROOT / "common" / "tools"
sys.path.insert(0, str(TOOLS))
from loop_check import read_bels, read_fasm, read_pips, used_bels  # noqa: E402
from tie_fasm import default_chains, read_pip_names, routed_wires  # noqa: E402
import pickle  # noqa: E402

FAB = ROOT / "bitstreams" / "gf180" / "fabric" / "fabulous"


def check(work, fab, fasm_lines, base=True):
    f = work / "selftest.fasm"
    f.write_text("".join(l + "\n" for l in fasm_lines))
    a = [sys.executable, str(TOOLS / "tie_check.py"), str(f), str(work / "design_out.json"),
         str(fab / ".FABulous" / "bel.v3.txt"), str(fab / ".FABulous" / "pips.txt"), str(fab / "bitStreamSpec.bin")]
    if base:
        a.append(str(work / "design_untied.fasm"))
    r = subprocess.run(a, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def other_source(d, inc, names, current):
    """a feature that drives wire d from a source other than current"""
    return next((f"{s[0]}.{names[s, d]}" for s in inc.get(d, ()) if s[1] != current and (s, d) in names), None)


def main():
    work = Path(sys.argv[1])
    fab = Path(sys.argv[2]) if len(sys.argv) > 2 else FAB
    pips = fab / ".FABulous" / "pips.txt"
    bels, inc = read_bels(fab / ".FABulous" / "bel.v3.txt"), read_pips(pips)
    names = read_pip_names(pips)
    tied = [l.strip() for l in open(work / "design.fasm")]
    untied = [l.strip() for l in open(work / "design_untied.fasm")]
    ties = [l for l in tied if l not in set(untied)]
    sel = read_fasm(work / "design_untied.fasm", inc, bels)[0]
    wires = routed_wires(work / "design_out.json")
    used = used_bels(work / "design_out.json")
    spec = pickle.load(open(fab / "bitStreamSpec.bin", "rb"))["TileSpecs"]
    routed_mux = next(d for d in sorted(wires) if d in sel and len(inc.get(d, ())) > 1)
    chain = sorted(default_chains(bels, used, inc, sel, spec, wires))
    cases = [("tied", tied, 0), ("untied", untied, 1), ("one tie removed", tied[:-1] if tied[-1] in ties else None, 1),
             ("design mux re-selected", tied + [other_source(routed_mux, inc, names, sel[routed_mux])], 1)]
    if chain:
        cases.append(("used-cell default chain re-selected", tied + [other_source(chain[0], inc, names, None)], 1))
    fails = 0
    for name, lines, want in cases:
        if lines is None or None in lines:
            print(f"  {name}: SKIPPED (no such feature)")
            continue
        rc, out = check(work, fab, lines)
        ok = (rc != 0) == bool(want)
        fails += not ok
        print(f"  {name}: {'ok' if ok else 'WRONG'} (exit {rc}: {out[:100]})")
    print(f"TIE SELFTEST {'PASS' if not fails else 'FAIL'}: {len(cases)} cases, {len(ties)} ties")
    sys.exit(1 if fails else 0)


main()
