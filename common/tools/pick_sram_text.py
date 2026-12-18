#!/usr/bin/env python3
"""pick_sram_text.py — choose code and data for .sram_text (internal SRAM) by saved cycles per byte.

  pick    --prof PROF --map MAP --budget B [--dhist J] -o OUT   greedy by saved cycles/byte -> linker include OUT
  check   --map MAP --ld OUT                         every section named in OUT landed in .sram_text
  summary DIR BUDGET...                              sweep table from DIR/make_<budget>.log

PROF = rvsim -P output of a build with all code in flash; MAP = that build's -Map file.
One candidate per input section (-ffunction-sections: .text.<name>; library members: lib.a:obj.o(.text)).
Moving code to SRAM only removes XIP misses: SRAM and XIP-hit fetches both cost the 2-cycle bus.
With --dhist (rvsim -D via dhist.py --json, same window as PROF): static data objects too
(-fdata-sections: .sbss.<name> ...); moving data removes its PSRAM wait cycles.
"""
import argparse
import bisect
import json
import math
import os
import re
import subprocess
import sys

MAX_ALIGN = 4              # function alignment without C; with C the map shows 2
RELAX_LOSS = 4             # call SRAM -> flash: auipc+jalr (8 B) instead of relaxed jal (4 B)
TEXT_OUT = ".text"         # output section holding flash code
CODE_OUTS = {TEXT_OUT, ".fabric_text"}   # code that SRAM can take: boot flash, fabric code window
SRAM_OUT = ".sram_text"
# Reached by j/jal (+-1 MB) from the vectors or start.S handlers: never move.
EXCLUDE_SECTIONS = {".text.handlers"}
EXCLUDE_SYMBOLS = {"handle_syscall", "trap_report"}
CAUSE_PICK = "xip_miss"         # code in boot flash; fabric code window: --cause icache_miss --fetch-hit N
CAUSE_FETCH = "fetch"
COST_BUS = 2                    # cycles per SRAM fetch (rvsim COST_BUS)
MIN_PICK_PCT = 0.01        # skip code or data saving less than this % of cycles
DATA_OUTS = {".data", ".bss", ".fabric_data", ".fabric_bss"}   # statics in PSRAM or the fabric data window
DATA_PREFIXES = (".data.", ".sdata.", ".bss.", ".sbss.")   # one input section per object
DATA_ALIGN = 4
BASELINE_S_PER_FRAME = 1.126   # first Doom port (v1), rvsim 600 s

RE_OUT_SAME = re.compile(r"^(\.\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)")
RE_OUT_ALONE = re.compile(r"^(\.\S+)\s*$")
RE_IN_SAME = re.compile(r"^ (\.\S+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S.*)$")
RE_IN_ALONE = re.compile(r"^ (\.\S+)\s*$")
RE_ADDR_SIZE = re.compile(r"^\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)(?:\s+(\S.*))?$")
RE_SYM = re.compile(r"^\s+0x([0-9a-f]+)\s+([A-Za-z_.$][\w.$]*)\s*$")
RE_ASSIGN = re.compile(r"^\s+0x([0-9a-f]+)\s+([A-Za-z_.$][\w.$]*) = ")
RE_ARCHIVE = re.compile(r"([^/()]+\.a)\(([^()]+)\)$")
RE_LD_PATTERN = re.compile(r"^\s*(\*\S*\(\S+\))")
RE_JAL = re.compile(r"^\s*([0-9a-f]+):\s+(?:jal|j)\s+(?:[a-z0-9]+,)?([0-9a-f]+)\s+<")


class Section:
    def __init__(self, name, addr, size, path, out):
        self.name, self.addr, self.size, self.path, self.out = name, addr, size, path, out
        self.syms = []
        self.cyc = {}

    def names(self):
        """Function names: global symbols from the map, else the section name minus .text."""
        if self.syms:
            return self.syms
        return [self.name[len(".text."):] if self.name.startswith(".text.") else
                os.path.basename(self.path or self.name)]

    def pattern(self):
        """Linker input-section pattern matching this section, or None if not addressable."""
        if self.name != ".text":
            return "*(%s)" % self.name
        m = RE_ARCHIVE.search(self.path or "")
        return "*%s:%s(.text)" % (m.group(1), m.group(2)) if m else None


def parse_map(path):
    """Input sections (with their output section) and symbol assignments from an ld -Map file."""
    lines = open(path).read().splitlines()
    try:
        start = lines.index("Linker script and memory map")
    except ValueError:
        sys.exit("%s: no memory map" % path)
    secs, assigns, out = [], {}, None
    i = start
    while i < len(lines):
        line = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if RE_OUT_SAME.match(line) or RE_OUT_ALONE.match(line):
            out = line.split()[0]
        elif RE_IN_SAME.match(line):
            m = RE_IN_SAME.match(line)
            secs.append(Section(m.group(1), int(m.group(2), 16), int(m.group(3), 16), m.group(4), out))
        elif RE_IN_ALONE.match(line) and RE_ADDR_SIZE.match(nxt):
            m, a = RE_IN_ALONE.match(line), RE_ADDR_SIZE.match(nxt)
            secs.append(Section(m.group(1), int(a.group(1), 16), int(a.group(2), 16), a.group(3), out))
            i += 1
        elif RE_ASSIGN.match(line):
            a = RE_ASSIGN.match(line)
            assigns[a.group(2)] = int(a.group(1), 16)
        elif RE_SYM.match(line) and secs:
            s = RE_SYM.match(line)
            secs[-1].syms.append(s.group(2))
        i += 1
    return secs, assigns


def load_profile(path, secs):
    """Add rvsim -P cycles (per cause) to the section holding each address; returns (causes, totals)."""
    live = sorted((s for s in secs if s.size), key=lambda s: s.addr)
    starts = [s.addr for s in live]
    causes, totals = [], {}
    for line in open(path):
        if line.startswith("#"):
            causes = ["total"] + line.split()[3:]
            continue
        f = line.split()
        addr, vals = int(f[0], 16), [int(v) for v in f[1:]]
        for c, v in zip(causes, vals):
            totals[c] = totals.get(c, 0) + v
        k = bisect.bisect_right(starts, addr) - 1
        if k >= 0 and addr < live[k].addr + live[k].size:
            for c, v in zip(causes, vals):
                live[k].cyc[c] = live[k].cyc.get(c, 0) + v
    if not totals.get("total"):
        sys.exit("%s: empty profile" % path)
    return causes, totals


def jal_targets(elf, objdump, secs):
    """{pattern: {target pattern: count}} of jal/j leaving the section (relaxed calls, tail calls)."""
    live = sorted((s for s in secs if s.size and s.out in CODE_OUTS), key=lambda s: s.addr)
    starts = [s.addr for s in live]

    def owner(addr):
        k = bisect.bisect_right(starts, addr) - 1
        return live[k] if k >= 0 and addr < live[k].addr + live[k].size else None

    out = subprocess.run([objdump, "-d", "--no-show-raw-insn", elf], check=True, capture_output=True,
                         text=True).stdout
    calls = {}
    for line in out.splitlines():
        m = RE_JAL.match(line)
        if not m:
            continue
        src, dst = owner(int(m.group(1), 16)), owner(int(m.group(2), 16))
        if src and dst and src is not dst and src.pattern() and dst.pattern():
            t = calls.setdefault(src.pattern(), {})
            t[dst.pattern()] = t.get(dst.pattern(), 0) + 1
    return calls


def func_align(secs):
    """Function alignment of the build: gcd of flash code input-section addresses."""
    g = MAX_ALIGN
    for s in secs:
        if s.out in CODE_OUTS and s.size and s.name.startswith(".text"):
            g = math.gcd(g, s.addr)
    return g


def aligned(n, align):
    return (n + align - 1) // align * align


def candidates(secs):
    """Flash code sections grouped by pattern (same-name sections from several objects move together)."""
    align = func_align(secs)
    groups = {}
    for s in secs:
        if s.out not in CODE_OUTS or not s.size or not s.name.startswith(".text"):
            continue
        if s.name in EXCLUDE_SECTIONS or EXCLUDE_SYMBOLS.intersection(s.names()):
            continue
        p = s.pattern()
        if p:
            groups.setdefault(p, []).append(s)
    out = []
    for p, ss in groups.items():
        cyc = {}
        for s in ss:
            for c, v in s.cyc.items():
                cyc[c] = cyc.get(c, 0) + v
        syms = [n for s in ss for n in s.names()]
        out.append({"pattern": p, "size": sum(aligned(s.size, align) for s in ss), "cyc": cyc, "syms": syms})
    return out


def nm_symbols(nm, elf):
    """{name: address} of defined symbols."""
    out = subprocess.run([nm, "--defined-only", elf], check=True, capture_output=True, text=True).stdout
    return {f[2]: int(f[0], 16) for f in (line.split() for line in out.splitlines()) if len(f) == 3}


def data_candidates(secs, dhist, syms):
    """Per-object PSRAM data sections with the dhist cycles of the objects they hold."""
    live = sorted((s for s in secs if s.out in DATA_OUTS and s.size and s.name.startswith(DATA_PREFIXES)),
                  key=lambda s: s.addr)
    starts = [s.addr for s in live]
    groups = {}
    for name, o in json.load(open(dhist))["objects"].items():
        addr = syms.get(name)
        if addr is None:
            continue
        k = bisect.bisect_right(starts, addr) - 1
        if k < 0 or addr >= live[k].addr + live[k].size:
            continue
        g = groups.setdefault(live[k].pattern(), {"size": 0, "gain": 0, "syms": [], "secs": set()})
        if live[k].name not in g["secs"]:
            g["secs"].add(live[k].name)
            g["size"] += sum(aligned(s.size, DATA_ALIGN) for s in live if s.name == live[k].name)
        g["gain"] += o["cycles"]
        g["syms"].append(name)
    return [{"pattern": p, "size": g["size"], "gain": g["gain"], "syms": g["syms"], "kind": "data"}
            for p, g in groups.items()]


def cmd_pick(a):
    secs, _ = parse_map(a.map)
    _, totals = load_profile(a.prof, secs)
    tot = totals["total"]
    floor = tot * MIN_PICK_PCT / 100.0
    cands = candidates(secs)
    fetch_save = 1.0 - COST_BUS / a.fetch_hit if a.fetch_hit else 0.0   # window hit -> SRAM fetch
    for c in cands:
        c["gain"] = c["cyc"].get(a.cause, 0) + fetch_save * c["cyc"].get(CAUSE_FETCH, 0)
        c["kind"] = "code"
    if a.dhist:
        if not a.elf:
            sys.exit("--dhist needs --elf (data symbol addresses)")
        cands += data_candidates(secs, a.dhist, nm_symbols(a.nm, a.elf))
    cands = [c for c in cands if c["gain"] >= max(floor, 1)]
    cands.sort(key=lambda c: -c["gain"] / c["size"])
    calls = jal_targets(a.elf, a.objdump, secs) if a.elf else {}
    picked, rest, used, chosen = [], [], 0, set()
    for c in cands:
        p = c["pattern"]
        out_calls = sum(n for t, n in calls.get(p, {}).items() if t not in chosen)
        relaxed_in = sum(calls.get(q, {}).get(p, 0) for q in chosen)
        add = c["size"] + RELAX_LOSS * (out_calls - relaxed_in) if c["kind"] == "code" else c["size"]
        if used + add <= a.budget:
            picked.append(c)
            chosen.add(p)
            used += add
        else:
            rest.append(c)
    for c in picked:   # final growth: calls to code left in flash
        c["grow"] = RELAX_LOSS * sum(n for t, n in calls.get(c["pattern"], {}).items() if t not in chosen) \
            if c["kind"] == "code" else 0
    picked.sort(key=lambda c: c["kind"] != "data")   # data first: word-aligned, before 2-aligned code
    used = sum(c["size"] + c["grow"] for c in picked)

    def pct(v):
        return 100.0 * v / tot

    def part(kind):
        sel = [c for c in picked if c["kind"] == kind]
        return "%s %d B %.1f%%" % (kind, sum(c["size"] + c["grow"] for c in sel), pct(sum(c["gain"] for c in sel)))

    split = "%s, %s" % (part("code"), part("data"))
    with open(a.out, "w") as f:
        f.write("/* Generated by common/tools/pick_sram_text.py (make sram-text): budget %d B, used %d B, %d sections;\n"
                " * saved cycles (%% of profiled): %s. Regenerate, don't edit. */\n"
                % (a.budget, used, len(picked), split))
        for c in picked:
            f.write("%-44s /* %5d B %s %5.2f%% %s */\n" % (c["pattern"], c["size"], c["kind"], pct(c["gain"]),
                                                           " ".join(c["syms"][:3])))
    print("budget %d B: picked %d sections, %d B (%s); all %s %.1f%%"
          % (a.budget, len(picked), used, split, a.cause, pct(totals.get(a.cause, 0))))
    if not calls:
        print("no --elf: size estimate ignores lost call relaxation (+%d B per call to flash)" % RELAX_LOSS)
    print("%-36s %4s %6s %5s %8s %8s %7s" % ("section", "kind", "size", "+call", "saved", "cyc/B", "cum B"))
    cum = 0
    for c in picked:
        cum += c["size"] + c["grow"]
        print("%-36s %4s %6d %5d %7.2f%% %8.0f %7d" % (c["syms"][0][:36], c["kind"], c["size"], c["grow"],
                                                       pct(c["gain"]), c["gain"] / c["size"], cum))
    print("next by density (not picked):")
    for c in rest[:a.top]:
        print("%-36s %4s %6d %5s %7.2f%% %8.0f" % (c["syms"][0][:36], c["kind"], c["size"], "", pct(c["gain"]),
                                                   c["gain"] / c["size"]))
    return 0


def cmd_check(a):
    secs, assigns = parse_map(a.map)
    want = [m.group(1) for m in map(RE_LD_PATTERN.match, open(a.ld)) if m]
    got = {s.pattern() for s in secs if s.out == SRAM_OUT and s.size}
    missing = [p for p in want if p not in got]
    for p in missing:
        print("sram-check: not in %s: %s" % (SRAM_OUT, p), file=sys.stderr)
    end, top = assigns.get("_esram_text"), assigns.get("__stack_end")
    begin = assigns.get("_ssram_text")
    if None in (end, top, begin):
        sys.exit("sram-check: _ssram_text/_esram_text/__stack_end missing in %s" % a.map)
    print("sram-check: %s %d B (%d sections), stack room %d B" % (SRAM_OUT, end - begin, len(want), top - end))
    return 1 if missing else 0


def stats(log):
    """rvsim summary lines of one emu run."""
    txt = open(log).read()

    def num(rx, conv=float):
        m = re.search(rx, txt)
        return conv(m.group(1)) if m else None

    causes = {}
    m = re.search(r"cycles by cause: (.*)", txt)
    if m:
        causes = {k: float(v) for k, v in re.findall(r"(\w+) ([\d.]+)%", m.group(1))}
    return {
        "s_per_frame": num(r"intervals: ([\d.]+) s/hit"),
        "insns": num(r"rvsim: (\d+) insns", int),
        "cycles": num(r"insns, (\d+) cycles", int),
        "xip_misses": num(r"xip misses (\d+)", int),
        "causes_pct": causes,
        "stack_used": num(r"\((\d+) B used of", int),
        "sram_text": num(r"sram-check: \S+ (\d+) B", int),
        "stack_room": num(r"stack room (\d+) B", int),
        "frames": "same" if "FRAMES IDENTICAL" in txt else "FAIL" if "FAIL (need" in txt else "ref",
    }


def cmd_summary(a):
    rows = []
    for b in a.budgets:
        r = stats(os.path.join(a.dir, "make_%s.log" % b))
        r[a.label] = int(b)
        rows.append(r)
    ref = rows[0]["s_per_frame"]
    hdr = (a.label, "used B", "s/frame", "d first", "d base", "Minsns", "Gcycles", "Mxip", "fetch%", "xip%",
           "psram%", "sram%", "stack B", "room B", "frames")
    print("d first = vs %s %d, d base = vs %.3f s/frame" % (a.label, rows[0][a.label], a.baseline))
    sp = [r["s_per_frame"] for r in rows]
    print("s/frame min %.3f max %.3f mean %.3f (spread %.1f%%)"
          % (min(sp), max(sp), sum(sp) / len(sp), 100 * (max(sp) / min(sp) - 1)))
    print(" ".join("%8s" % h for h in hdr))
    for r in rows:
        s, c = r["s_per_frame"], r["causes_pct"]
        print(" ".join("%8s" % v for v in (
            r[a.label], r["sram_text"], "%.3f" % s, "%+.1f%%" % (100 * (s / ref - 1)),
            "%+.1f%%" % (100 * (s / a.baseline - 1)), "%.1f" % (r["insns"] / 1e6), "%.3f" % (r["cycles"] / 1e9),
            "%.2f" % (r["xip_misses"] / 1e6), c.get("fetch"), c.get("xip_miss"), c.get("psram"), c.get("sram"),
            r["stack_used"], r["stack_room"], r["frames"])))
    with open(os.path.join(a.dir, "summary.json"), "w") as f:
        json.dump({"baseline_s_per_frame": a.baseline, "rows": rows}, f, indent=1)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--prof", required=True)
    p.add_argument("--map", required=True)
    p.add_argument("--budget", type=int, required=True, help="bytes of SRAM for code and data")
    p.add_argument("--elf", help="ELF of the profiled build: count calls that lose relaxation")
    p.add_argument("--objdump", default="riscv-none-elf-objdump")
    p.add_argument("--dhist", help="dhist.py --json output: also pick static data")
    p.add_argument("--cause", default=CAUSE_PICK, help="profile cause that SRAM code removes")
    p.add_argument("--fetch-hit", type=int, help="code fetched at this cost per word (fabric window hit)")
    p.add_argument("--nm", default="riscv-none-elf-nm")
    p.add_argument("--top", type=int, default=10, help="unpicked candidates to list")
    p.add_argument("-o", "--out", required=True)
    p = sub.add_parser("check")
    p.add_argument("--map", required=True)
    p.add_argument("--ld", required=True)
    p = sub.add_parser("summary")
    p.add_argument("dir")
    p.add_argument("budgets", nargs="+")
    p.add_argument("--baseline", type=float, default=BASELINE_S_PER_FRAME)
    p.add_argument("--label", default="budget", help="name of the swept value")
    a = ap.parse_args()
    return {"pick": cmd_pick, "check": cmd_check, "summary": cmd_summary}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
