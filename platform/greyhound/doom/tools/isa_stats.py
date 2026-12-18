#!/usr/bin/env python3
"""isa_stats.py — ISA mix of a firmware ELF, linked multilibs (from the link map) and rvsim run stats.

Usage: isa_stats.py ELF MAP RVSIM_LOG [--objdump X] [--json OUT] [--label TEXT]
RVSIM_LOG = rvsim's stderr (stats lines). Static counts cover the code sections objdump -d disassembles.
"""
import argparse
import bisect
import collections
import json
import os
import re
import subprocess

HALF_INSN_HEX = 4   # objdump prints a 16-bit encoding as 4 hex digits
ZBA = {"sh1add", "sh2add", "sh3add"}
ZBB = {"andn", "orn", "xnor", "clz", "ctz", "cpop", "max", "maxu", "min", "minu", "sext.b", "sext.h",
       "zext.h", "rol", "ror", "rori", "rev8", "orc.b"}
ZBS = {"bclr", "bclri", "bext", "bexti", "binv", "binvi", "bset", "bseti"}
# Zcb as objdump prints them in alias mode (base mnemonic, 16-bit encoding).
ZCB = {"lbu", "lhu", "lh", "sb", "sh", "zext.b", "sext.b", "zext.h", "sext.h", "not", "mul"}
ZCMP = {"cm.push", "cm.pop", "cm.popret", "cm.popretz", "cm.mvsa01", "cm.mva01s"}
LIBS = ("libgcc", "libc_nano", "libc", "libm", "libgloss_nano", "libgloss", "libnosys")
OTHER_OBJ = "LTO/objects"

INSN_RE = re.compile(r"^\s*[0-9a-f]+:\s+([0-9a-f]+)\s+(\S+)")
ARCHIVE_RE = re.compile(r"(\S*/(%s)\.a)\(" % "|".join(LIBS))
# Input section line (name may sit alone on the previous line when long).
SEC_RE = re.compile(r"^ (\.text\S*)?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+)$")
SEC_NAME_RE = re.compile(r"^ (\.text\S*)$")

RVSIM_RE = {
    "insns": (r"rvsim: (\d+) insns, (\d+) cycles \(CPI ([\d.]+)\)", ("insns", "cycles", "cpi")),
    "xip": (r"xip misses (\d+) \(([\d.]+)% of cycles\)", ("xip_misses", "xip_pct")),
    "psram": (r"psram rd (\d+) wr (\d+) \(([\d.]+)% of cycles\)", ("psram_rd", "psram_wr", "psram_pct")),
    "fetch": (r"fetch words (\d+) \(([\d.]+) insns/word\), compressed ([\d.]+)% of insns",
              ("fetch_words", "insns_per_word", "compressed_dyn_pct")),
    "stack": (r"stack low-water \S+ \((\d+) B used", ("stack_used",)),
    "marker": (r"marker \S+ hit (\d+) times; last (\d+) intervals: ([\d.]+) s/hit",
               ("marker_hits", "marker_intervals", "s_per_frame")),
}


def functions(elf, readelf):
    """Sorted (start, end) of FUNC symbols: rodata shares the .text output section."""
    out = subprocess.run([readelf, "-sW", elf], check=True, capture_output=True, text=True).stdout
    fns = set()
    for line in out.splitlines():
        f = line.split()
        if len(f) >= 8 and f[3] == "FUNC" and f[6] != "UND":
            start = int(f[1], 16)
            fns.add((start, start + int(f[2], 0)))
    return sorted(fns)


def static_mix(elf, objdump, readelf):
    out = subprocess.run([objdump, "-d", elf], check=True, capture_output=True, text=True).stdout
    fns = functions(elf, readelf)
    starts = [f[0] for f in fns]
    n = collections.Counter()
    for line in out.splitlines():
        m = INSN_RE.match(line)
        if not m:
            continue
        addr = int(line.split(":")[0], 16)
        i = bisect.bisect_right(starts, addr) - 1
        if i < 0 or addr >= fns[i][1]:
            continue
        raw, mn = m.groups()
        half = len(raw) == HALF_INSN_HEX
        n["insns"] += 1
        n["half"] += half
        n["code_bytes"] += len(raw) // 2
        n["zba"] += mn in ZBA
        n["zbb"] += mn in ZBB and not half
        n["zbs"] += mn in ZBS
        n["zcb"] += mn in ZCB and half
        if mn in ZCMP:
            n["zcmp"] += 1
            n[mn] += 1
        n["mul_div"] += mn.startswith(("mul", "div", "rem")) and not half
    return n


def multilib_dir(path):
    d = os.path.normpath(os.path.dirname(path))
    parts = d.split(os.sep)
    return "/".join(parts[-2:]) if parts[-1].startswith("ilp32") else "."


def map_info(map_path):
    libs, code = {}, collections.Counter()
    name = None
    for line in open(map_path):
        line = line.rstrip("\n")
        m = ARCHIVE_RE.search(line)
        if m:
            libs[m.group(2)] = multilib_dir(m.group(1))
        m = SEC_NAME_RE.match(line)
        if m:
            name = m.group(1)
            continue
        m = SEC_RE.match(line)
        if m and (m.group(1) or name) and int(m.group(2), 16):
            size, obj = int(m.group(3), 16), m.group(4)
            a = ARCHIVE_RE.search(obj)
            code[a.group(2) if a else OTHER_OBJ] += size
        name = None
    return libs, code


def section_sizes(elf, objdump):
    out = subprocess.run([objdump, "-h", elf], check=True, capture_output=True, text=True).stdout
    sizes = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) >= 3 and f[0].isdigit():
            sizes[f[1]] = int(f[2], 16)
    return sizes


def rvsim_stats(log):
    text = open(log).read()
    st = {}
    for pat, keys in RVSIM_RE.values():
        m = re.search(pat, text)
        if m:
            for k, v in zip(keys, m.groups()):
                st[k] = float(v) if "." in v else int(v)
    m = re.search(r"cycles by cause:(.*)", text)
    if m:
        st["cause_pct"] = {k: float(v.rstrip("%")) for k, v in re.findall(r"(\w+) ([\d.]+%)", m.group(1))}
    return st


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("elf")
    ap.add_argument("map")
    ap.add_argument("rvsim_log")
    ap.add_argument("--objdump", default="riscv-none-elf-objdump")
    ap.add_argument("--readelf", default="riscv-none-elf-readelf")
    ap.add_argument("--json")
    ap.add_argument("--label", default="")
    a = ap.parse_args()

    mix = static_mix(a.elf, a.objdump, a.readelf)
    libs, code = map_info(a.map)
    secs = section_sizes(a.elf, a.objdump)
    run = rvsim_stats(a.rvsim_log)
    res = {"label": a.label, "text_bytes": secs.get(".text", 0), "code_bytes": mix["code_bytes"],
           "static": dict(mix), "compressed_static_pct": round(100.0 * mix["half"] / max(mix["insns"], 1), 1),
           "multilib": libs, "code_bytes_by_input": dict(code), "rvsim": run}

    print("variant      %s" % a.label)
    print(".text        %d B incl. rodata; function code %d B" % (res["text_bytes"], mix["code_bytes"]))
    print("static insns %d, 16-bit %.1f%%, Zba %d Zbb %d Zbs %d Zcb %d Zcmp %d, mul/div %d" % (
        mix["insns"], res["compressed_static_pct"], mix["zba"], mix["zbb"], mix["zbs"], mix["zcb"],
        mix["zcmp"], mix["mul_div"]))
    if mix["zcmp"]:
        print("Zcmp         %s" % ", ".join("%s %d" % (z, mix[z]) for z in sorted(ZCMP) if mix[z]))
    print("multilib     %s" % ", ".join("%s=%s" % kv for kv in sorted(libs.items())))
    print("code bytes   %s" % ", ".join("%s %d" % kv for kv in sorted(code.items(), key=lambda kv: -kv[1])))
    if "s_per_frame" in run:
        print("rvsim        %.3f s/frame, %d insns, %d cycles (CPI %.2f), %.2f insns/word, compressed %.1f%%, "
              "xip misses %d, stack %d B" % (run["s_per_frame"], run["insns"], run["cycles"], run["cpi"],
                                              run["insns_per_word"], run["compressed_dyn_pct"],
                                              run["xip_misses"], run["stack_used"]))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
