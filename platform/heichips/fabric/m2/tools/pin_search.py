#!/usr/bin/env python3
"""Try QSPI pin permutations over the 7 south pads next to FazyRV; report worst/total mux stages.
Run inside the user_designs nix-shell. Usage: [FABDIR=dir DESIGN=name] pin_search.py [trials]"""
import itertools, json, os, random, re, subprocess, sys

PADS = ["X1Y10/A", "X1Y10/B", "X1Y10/C", "X1Y10/D", "X2Y10/A", "X2Y10/B", "X2Y10/C"]
SIGS = ["qspi_cs_rom_o", "qspi_sd[0]", "qspi_sd[1]", "qspi_sck_o", "qspi_sd[2]", "qspi_sd[3]", "qspi_cs_ram_o"]
NETS = re.compile(r"^(sck|cs_rom|cs_ram|sdi|sdo|sdoen)")
HERE = os.path.dirname(os.path.abspath(__file__))
FABDIR = os.path.realpath(os.environ.get("FABDIR", os.path.join(HERE, "../fabric")))
DESIGN = os.environ.get("DESIGN", "doom_mvp")
OUT = os.path.join(FABDIR, "../build/pins")
FAB = os.path.realpath(os.path.join(HERE, "../../heichips25-tapeout/user_designs/fabrics/"
                                          "classic_fabric_heichips25/macro/ihp-sg13g2/fabulous"))
SEED_TRIALS = 1000

def score(perm, tag):
    base = open(os.path.join(FABDIR, "constraints.pcf")).read()
    lines = [l for l in base.splitlines() if not any(f"set_io {s} " in l for s in SIGS)]
    lines += [f"set_io {s} {p}" for s, p in zip(perm, PADS)]
    pcf = os.path.join(OUT, f"{tag}.pcf")
    open(pcf, "w").write("\n".join(lines) + "\n")
    js = os.path.join(OUT, f"{tag}.json")
    r = subprocess.run(["nextpnr-generic", "--uarch", "fabulous", "--json", os.path.join(FABDIR, DESIGN + ".json"),
                        "--write", js, "--timing-allow-fail", "-o", f"pcf={pcf}", "--seed", "1"],
                       env=dict(os.environ, FAB_ROOT=FAB), capture_output=True)
    if r.returncode:
        return None
    out = subprocess.run([sys.executable, os.path.join(HERE, "hops.py"), js], capture_output=True, text=True).stdout
    m = [int(l.split()[1]) for l in out.splitlines() if NETS.match(l)]
    return max(m), sum(m)

def main(trials):
    os.makedirs(OUT, exist_ok=True)
    rnd = random.Random(SEED_TRIALS)
    best = []
    perms = [tuple(SIGS)] + [tuple(rnd.sample(SIGS, len(SIGS))) for _ in range(trials)]
    for i, p in enumerate(perms):
        s = score(p, f"p{i}")
        if s:
            best.append((s, i, p))
    best.sort()
    for s, i, p in best[:5]:
        print(f"p{i}: worst {s[0]} total {s[1]}  " + ", ".join(f"{a}={b}" for a, b in zip(PADS, p)))

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
