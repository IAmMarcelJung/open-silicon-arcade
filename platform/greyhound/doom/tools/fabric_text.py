#!/usr/bin/env python3
"""fabric_text.py — choose the code and data placed in the fabric windows (icache_fb code, D$ data).

  gen        --map MAP --elf ELF BOOT -o OUT                   flash .text minus the boot path -> OUT
  gen-data   --map MAP --elf ELF BOOT --data-out D --bss-out B  PSRAM statics the boot path doesn't touch -> D, B
  check      --elf ELF BOOT [--data]                           boot path stays outside the window(s)
  BOOT = --roots F... [--stop F...] [--pin F...] [--flash F...]

The window works only once the fabric is configured and the cache is ready, so the boot path stays in the
boot flash: everything the roots reference (direct calls, address loads; closure), except the stops (called
after the ready wait, e.g. main's calls after fb_init) and plus the pins (kept, not followed: handlers reached
by jal from start.S). --flash: kept in flash too, but neither followed nor part of the boot path (e.g. the
boot copy that fills the code store). Inlining only grows the closure (safe). MAP/ELF of gen come from a build with an empty
include, so sections not listed (new code) stay in flash: a stale list is slow, not wrong; check catches the rest.
Data: every per-object .data/.bss section moves to the data window unless a boot-path instruction refers to it
(objdump address annotations); the heap follows via linker symbols.
"""
import argparse
import bisect
import re
import subprocess
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..", "common", "tools"))
import pick_sram_text as pst  # noqa: E402

TEXT_OUT = ".text"
WINDOW_BASE = 0x50800000          # FABRIC_BASE + code window bit (icache_fb CODE_BITS = 20)
WINDOW_SIZE = 1 << 20
DATA_WINDOW_BASE = 0x50C00000     # FABRIC_BASE + ADDR[23:22] = 11 (the icache_fb D$ map)
DATA_WINDOW_SIZE = 2 << 20
DATA_OUTS = {".data": "data", ".bss": "bss"}
BOOT_FLASH_END = 0x10000000        # start.S labels (unsized) live below; linker symbols elsewhere are not code
FUNC_TYPES = "tTwW"
# Control transfers only: objdump also annotates constants that look like addresses (lui/addi, gp).
RE_INSN = re.compile(r"^\s*([0-9a-f]+):\s+(?:c\.)?(?:jal|j|jalr|jr|tail|call|b[a-z]+)\s")
RE_ANY_INSN = re.compile(r"^\s*([0-9a-f]+):")
# objdump prints RV32 c.jal (relaxed near calls) as ".insn 2, 0x...": decode it here.
RE_RAW16 = re.compile(r"^\s*([0-9a-f]+):\s+\.insn\s+2,\s*0x([0-9a-f]+)")
CJAL_MASK, CJAL_MATCH = 0xE003, 0x2001
# CJ immediate: (insn bit, offset bit) pairs, offset sign bit 11.
CJ_BITS = ((12, 11), (11, 4), (10, 9), (9, 8), (8, 10), (7, 6), (6, 7), (5, 3), (4, 2), (3, 1), (2, 5))
CJ_SIGN = 1 << 11


def cjal_target(pc, insn):
    """Target of an RV32 c.jal, or None."""
    if insn & CJAL_MASK != CJAL_MATCH:
        return None
    off = sum(((insn >> i) & 1) << o for i, o in CJ_BITS)
    return pc + (off - 2 * CJ_SIGN if off & CJ_SIGN else off)
RE_REF = re.compile(r"\s([0-9a-f]+) <[^>]+>\s*$")


def functions(nm, elf):
    """Sorted (start, end) of code symbols; unsized boot-flash labels (start.S) end at the next symbol."""
    out = subprocess.run([nm, "-S", "--defined-only", elf], check=True, capture_output=True, text=True).stdout
    sized, bare = {}, set()
    for f in (line.split() for line in out.splitlines()):
        if len(f) == 4 and f[2] in FUNC_TYPES and int(f[1], 16):
            sized[int(f[0], 16)] = int(f[0], 16) + int(f[1], 16)
        elif len(f) == 3 and f[1] in FUNC_TYPES and int(f[0], 16) < BOOT_FLASH_END:
            bare.add(int(f[0], 16))
    starts = sorted(set(sized) | bare)
    nxt = dict(zip(starts, starts[1:] + [None]))
    return [(a, sized.get(a) or nxt[a] or a) for a in starts], bare


def disasm(elf, objdump, funcs, bare, insn=RE_INSN):
    """{function start: set of control-transfer targets} from objdump -d (calls, jumps, branches);
    a start.S label also falls through into the next one. insn=RE_ANY_INSN: every annotated address."""
    out = subprocess.run([objdump, "-d", "--no-show-raw-insn", elf], check=True, capture_output=True,
                         text=True).stdout
    starts = [f[0] for f in funcs]
    refs = {f[0]: set() for f in funcs}
    for a, end in funcs:
        if a in bare and end in bare:
            refs[a].add(end)
    for line in out.splitlines():
        m, r, raw = insn.match(line), RE_REF.search(line), RE_RAW16.match(line)
        if raw:
            pc, t = int(raw.group(1), 16), cjal_target(int(raw.group(1), 16), int(raw.group(2), 16))
        elif m and r:
            pc, t = int(m.group(1), 16), int(r.group(1), 16)
        else:
            continue
        k = bisect.bisect_right(starts, pc) - 1
        if t is not None and k >= 0 and pc < funcs[k][1]:
            refs[starts[k]].add(t)
    return refs


def closure(funcs, refs, roots, pins, stops):
    """Function start addresses reachable from roots, not through stops; plus pins (not followed)."""
    starts = [f[0] for f in funcs]

    def func_of(a):   # only addresses inside a function (data addresses map to nothing)
        k = bisect.bisect_right(starts, a) - 1
        return starts[k] if k >= 0 and a < funcs[k][1] else None

    seen, todo = set(pins), list(roots)
    while todo:
        f = todo.pop()
        if f in seen or f in stops:
            continue
        seen.add(f)
        for a in refs.get(f, ()):
            g = func_of(a)
            if g is not None and g != f and g not in seen:
                todo.append(g)
    return seen


def addrs(syms, names, what, required=True):
    missing = [n for n in names if n not in syms]
    if missing and required:
        sys.exit("fabric_text: %s not in ELF: %s" % (what, " ".join(missing)))
    return [syms[n] for n in names if n in syms]


def boot_set(a):
    syms = pst.nm_symbols(a.nm, a.elf)
    funcs, bare = functions(a.nm, a.elf)
    refs = disasm(a.elf, a.objdump, funcs, bare)
    stops = set(addrs(syms, a.stop, "stop", required=False))   # inlined stops: their callees are followed
    return closure(funcs, refs, addrs(syms, a.roots, "root"), addrs(syms, a.pin, "pin"), stops), syms


def boot_data_refs(a, boot):
    """Every address a boot-path instruction refers to (loads, stores, address constants)."""
    funcs, bare = functions(a.nm, a.elf)
    refs = disasm(a.elf, a.objdump, funcs, bare, RE_ANY_INSN)
    return {r for f in boot for r in refs.get(f, ())}


def cmd_gen_data(a):
    boot, _ = boot_set(a)
    used = sorted(boot_data_refs(a, boot))
    secs, _ = pst.parse_map(a.map)
    lists, kept = {"data": {}, "bss": {}}, set()
    for s in secs:
        kind = DATA_OUTS.get(s.out)
        if not kind or not s.size or not s.name.startswith(pst.DATA_PREFIXES):
            continue
        k = bisect.bisect_left(used, s.addr)
        if k < len(used) and used[k] < s.addr + s.size:
            kept.add(s.pattern())
        else:
            lists[kind].setdefault(s.pattern(), 0)
            lists[kind][s.pattern()] += s.size
    for kind, out in (("data", a.data_out), ("bss", a.bss_out)):
        pats = [p for p in lists[kind] if p not in kept]
        with open(out, "w") as f:
            f.write("/* Generated by tools/fabric_text.py (make fabric-data): %d %s sections, %d B to the fabric\n"
                    " * data window. Regenerate, don't edit. */\n" % (len(pats), kind, sum(lists[kind][p] for p in pats)))
            for p in pats:
                f.write("%s\n" % p)
        print("fabric-data: %s %d sections, %d B" % (kind, len(pats), sum(lists[kind][p] for p in pats)))
    print("fabric-data: %d sections stay in PSRAM (boot path refers to them): %s" % (len(kept), " ".join(sorted(kept))))
    return 0


def cmd_gen(a):
    boot, syms = boot_set(a)
    keep = boot | set(addrs(syms, a.flash, "flash", required=False))
    secs, _ = pst.parse_map(a.map)
    groups, kept = {}, set()
    for s in secs:
        if s.out != TEXT_OUT or not s.size or not s.name.startswith(".text") or not s.pattern():
            continue
        if s.name in pst.EXCLUDE_SECTIONS or any(s.addr <= f < s.addr + s.size for f in keep):
            kept.add(s.pattern())
        groups.setdefault(s.pattern(), []).append(s)
    move = [p for p in groups if p not in kept]
    size = sum(s.size for p in move for s in groups[p])
    with open(a.out, "w") as f:
        f.write("/* Generated by tools/fabric_text.py (make fabric-text): %d sections, %d B to the fabric\n"
                " * code window; %d boot-path sections stay in flash. Regenerate, don't edit. */\n"
                % (len(move), size, len(kept)))
        for p in move:
            f.write("%s\n" % p)
    print("fabric-text: %d sections (%d B) to the window, %d stay in flash:" % (len(move), size, len(kept)))
    print("  " + " ".join(sorted(kept)))
    return 0


def cmd_check(a):
    boot, syms = boot_set(a)
    name = {v: k for k, v in syms.items()}
    bad = sorted(f for f in boot | set(addrs(syms, a.flash, "flash", required=False))
                 if WINDOW_BASE <= f < WINDOW_BASE + WINDOW_SIZE)
    for f in bad:
        print("fabric-check: boot path reaches window code %08x %s" % (f, name.get(f, "?")), file=sys.stderr)
    bad_data = sorted(r for r in boot_data_refs(a, boot) if DATA_WINDOW_BASE <= r < DATA_WINDOW_BASE + DATA_WINDOW_SIZE) \
        if a.data else []
    for r in bad_data:
        print("fabric-check: boot path refers to window data %08x" % r, file=sys.stderr)
    print("fabric-check: %d boot-path functions, %d in the code window, %d data-window refs"
          % (len(boot), len(bad), len(bad_data)))
    return 1 if bad or bad_data else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("gen", "gen-data", "check"):
        p = sub.add_parser(name)
        p.add_argument("--elf", required=True)
        p.add_argument("--roots", nargs="+", required=True, help="boot entry points (followed)")
        p.add_argument("--stop", nargs="*", default=[], help="called only after the ready wait (not followed)")
        p.add_argument("--pin", nargs="*", default=[], help="kept in flash, not followed")
        p.add_argument("--flash", nargs="*", default=[], help="kept in flash, not followed, not boot path")
        p.add_argument("--objdump", default="riscv-none-elf-objdump")
        p.add_argument("--nm", default="riscv-none-elf-nm")
        if name == "gen":
            p.add_argument("-o", "--out", required=True)
        if name == "gen-data":
            p.add_argument("--data-out", required=True)
            p.add_argument("--bss-out", required=True)
        if name != "check":
            p.add_argument("--map", required=True)
        else:
            p.add_argument("--data", action="store_true", help="also check refs into the data window")
    a = ap.parse_args()
    return {"gen": cmd_gen, "gen-data": cmd_gen_data, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
