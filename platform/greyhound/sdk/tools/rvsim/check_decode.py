#!/usr/bin/env python3
"""check_decode.py — rvsim decoder vs GNU objdump on a firmware image.

16-bit insns: rvsim's expansion (rvsim -X) is assembled as `.insn` words and disassembled;
its text must equal objdump's text of the compressed insn (alias mode prints c.* as the base
form). Branch/jump targets compare as pc offsets; Zcmp compares rvsim's own text.
32-bit insns: rvsim must accept every insn objdump decodes.
Only insns inside sized function symbols count; the rest (rodata in .text) is listed apart.

  check_decode.py doom.elf doom-full.bin --rvsim ../tools/rvsim/rvsim [--cross riscv-none-elf-]
  check_decode.py --exhaustive --rvsim ...   every 16-bit encoding + 32-bit funct sweeps
    (OP, OP-IMM shifts, LOAD/STORE/BRANCH/AMO/MISC-MEM) assembled into one function
Exit 1 on any in-function mismatch.
"""
import argparse
import bisect
import collections
import os
import re
import subprocess
import sys
import tempfile

# Base ISA + Zb* for disassembling the expansions (no C: objdump must print 32-bit forms).
EXPAND_MARCH = "rv32ima_zicsr_zba_zbb_zbs"
FLASH_SIZE = 4 << 20  # default chip (W25Q32JV); --flash-size for bigger ones
INSN_C_BYTES = 4      # hex digits of a 16-bit insn in objdump
INSN_W_BYTES = 8
WORD = 4
# objdump text for bytes that are no valid insn.
NOT_INSN = {"unimp", "c.unimp", ".insn", ".short", ".word", ".2byte", ".4byte"}
PC_REL = {"beq", "bne", "blt", "bge", "bltu", "bgeu", "beqz", "bnez", "blez", "bgez", "bltz", "bgtz",
          "bgt", "ble", "bgtu", "bleu", "j", "jal"}
MAX_LIST = int(os.environ.get("CHECK_DECODE_MAX_LIST", "40"))
# Exhaustive image: full target ISA; sweep operands rd=a0 rs1=a1 rs2=a2.
FULL_MARCH = "rv32imac_zicsr_zcb_zcmp_zba_zbb_zbs"
HALF_SPACE = 1 << 16
INSN_32BIT = 3
OPC = {"load": 0x03, "misc_mem": 0x0F, "imm": 0x13, "store": 0x23, "amo": 0x2F, "op": 0x33, "branch": 0x63}
RD, RS1, RS2 = 10, 11, 12
F7_N, F3_N, F5_N, SHAMT_N = 128, 8, 32, 32
SHIFT_F3 = (1, 5)
AMO_F3 = (2, 3)
XLEN_MOD = 1 << 32
SIGN = 1 << 31
# Same encoding, different objdump text: c.mv = add rd,x0,rs2 (spec) vs mv alias; HINTs
# (rd=x0 / no-op shifts) that objdump prints as c.* forms. Applied to both sides.
EQUIV = [(re.compile(a), b) for a, b in (
    (r"^c\.nop (\S+)$", r"li zero,\1"),
    (r"^c\.(li|lui|mv) ", r"\1 "),
    (r"^c\.add (\w+),(\w+)$", r"add \1,\1,\2"),
    (r"^c\.slli (\w+),(\S+)$", r"slli \1,\1,\2"),
    (r"^c\.(slli|srli|srai)64 (\w+)$", r"\1 \2,\2,0x0"),
    (r"^add (\w+),zero,(\w+)$", r"mv \1,\2"),
    (r"^addi (\w+),\1,0$", r"mv \1,\1"),
    (r"^li zero,0$", "nop"),
)]
# Reserved encodings objdump still decodes; rvsim must call them illegal (counted apart).
RV32_SHAMT_MAX = 31
SHIFTS = {"slli", "srli", "srai", "c.slli", "bseti", "bclri", "binvi", "bexti", "rori"}
ZCMP_RLIST_SHIFT, ZCMP_RLIST_MASK, ZCMP_RLIST_MIN = 4, 0xF, 4
RESERVED = (
    ("RV32 shamt[5]=1", lambda m, o, r: m in SHIFTS and int(o.split(",")[-1], 0) > RV32_SHAMT_MAX),
    ("Zcmp rlist<4", lambda m, o, r: m in ("cm.push", "cm.pop", "cm.popret", "cm.popretz")
     and (r >> ZCMP_RLIST_SHIFT) & ZCMP_RLIST_MASK < ZCMP_RLIST_MIN),
    ("c.addi16sp imm=0", lambda m, o, r: m == "addi" and o == "sp,sp,0"),
)

INSN_RE = re.compile(r"^\s*([0-9a-f]+):$")
HEX_RE = re.compile(r"^[0-9a-f]+$")


def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def objdump_insns(objdump, path):
    """{addr: (nbytes, mnemonic, operands, raw)} for every decoded insn line."""
    out = {}
    for line in run([objdump, "-d", path]).splitlines():
        f = line.split("\t")
        if len(f) < 3:
            continue
        m = INSN_RE.match(f[0])
        hx = f[1].strip()
        if not m or not HEX_RE.match(hx) or len(hx) not in (INSN_C_BYTES, INSN_W_BYTES):
            continue
        out[int(m.group(1), 16)] = (len(hx) // 2, f[2].strip(), f[3].strip() if len(f) > 3 else "", int(hx, 16))
    return out


def norm(mnem, ops, addr):
    ops = ops.split("#")[0]
    ops = re.sub(r"\s*<[^>]*>", "", ops).strip()
    ops = re.sub(r"\s+", "", ops)
    if mnem in PC_REL and ops:
        parts = ops.split(",")
        parts[-1] = "@%+d" % ((int(parts[-1], 16) - addr + SIGN) % XLEN_MOD - SIGN)
        ops = ",".join(parts)
    t = f"{mnem} {ops}".strip()
    for rx, rep in EQUIV:
        t = rx.sub(rep, t)
    return t


def code_sections(objdump, path):
    ranges = []
    lines = run([objdump, "-h", path]).splitlines()
    for i, line in enumerate(lines):
        f = line.split()
        if len(f) >= 7 and f[0].isdigit() and i + 1 < len(lines) and "CODE" in lines[i + 1]:
            size, vma = int(f[2], 16), int(f[3], 16)
            if size and vma + size <= FLASH_SIZE:
                ranges.append((vma, vma + size))
    return ranges


def func_ranges(nm, path):
    r = []
    for line in run([nm, "-S", "--defined-only", path]).splitlines():
        f = line.split()
        if len(f) == 4 and f[2] in "tTwW" and int(f[1], 16):
            a = int(f[0], 16)
            r.append((a, a + int(f[1], 16)))
    r.sort()
    starts = [a for a, _ in r]
    ends = []
    hi = 0
    for _, e in r:  # running max end: nested/overlapping symbols
        hi = max(hi, e)
        ends.append(hi)
    return starts, ends


def in_func(starts, ends, a):
    i = bisect.bisect_right(starts, a) - 1
    return i >= 0 and a < ends[i]


def rvsim_decode(rvsim, image, ranges):
    out = {}
    for lo, hi in ranges:
        for line in run([rvsim, "-b", str(FLASH_SIZE), "-X", f"{lo:#x},{hi:#x}", image]).splitlines():
            f = line.split(None, 2)
            out[int(f[0], 16)] = (f[1], f[2])
    return out


def disasm_words(cross, words):
    """objdump text of each 32-bit word, assembled at offset 4*i."""
    with tempfile.TemporaryDirectory() as d:
        s, o = os.path.join(d, "x.s"), os.path.join(d, "x.o")
        with open(s, "w") as f:
            f.write("".join(f".insn 0x{w:08x}\n" for w in words))
        run([cross + "as", f"-march={EXPAND_MARCH}", "-o", o, s])
        dis = objdump_insns(cross + "objdump", o)
    return [norm(dis[WORD * i][1], dis[WORD * i][2], WORD * i) if WORD * i in dis else "?"
            for i in range(len(words))]


def exhaustive_words():
    halves = [h for h in range(HALF_SPACE) if h & INSN_32BIT != INSN_32BIT]
    words = []
    r = lambda f7, rs2, f3, op: (f7 << 25) | (rs2 << 20) | (RS1 << 15) | (f3 << 12) | (RD << 7) | op
    for f7 in range(F7_N):
        words += [r(f7, RS2, f3, OPC["op"]) for f3 in range(F3_N)] + [r(f7, 0, 4, OPC["op"])]
        words += [r(f7, sh, f3, OPC["imm"]) for f3 in SHIFT_F3 for sh in range(SHAMT_N)]
    for k in ("load", "store", "branch", "misc_mem"):
        words += [r(0, RS2, f3, OPC[k]) for f3 in range(F3_N)]
    words += [r(f5 << 2, RS2, f3, OPC["amo"]) for f5 in range(F5_N) for f3 in AMO_F3]
    return halves, words


def build_exhaustive(cross, d):
    halves, words = exhaustive_words()
    s, o, b = (os.path.join(d, n) for n in ("all.s", "all.o", "all.bin"))
    with open(s, "w") as f:
        f.write(".option norelax\n.text\n.globl all\n.type all, @function\nall:\n")
        f.write("".join(f".insn 2, 0x{h:04x}\n" for h in halves))
        f.write("".join(f".insn 4, 0x{w:08x}\n" for w in words))
        f.write(".size all, . - all\n")
    run([cross + "as", f"-march={FULL_MARCH}", "-o", o, s])
    run([cross + "objcopy", "-O", "binary", "-j", ".text", o, b])
    return o, b


def compare(elf, image, rvsim, cross):
    od = objdump_insns(cross + "objdump", elf)
    ranges = code_sections(cross + "objdump", elf)
    starts, ends = func_ranges(cross + "nm", elf)
    rv = rvsim_decode(rvsim, image, ranges)

    bad = {True: [], False: []}   # in function -> [(addr, objdump, rvsim)]
    permissive = []               # rvsim executes what objdump calls no insn
    reserved = collections.Counter()
    n_c = collections.Counter()
    n_w = {True: 0, False: 0}
    n_c_out = 0
    exp = []                      # (addr, objdump text, in function, expansion word)
    for addr in sorted(od):
        nb, mnem, ops, raw = od[addr]
        if not any(lo <= addr < hi for lo, hi in ranges):
            continue
        fn = in_func(starts, ends, addr)
        kind, val = rv.get(addr, ("?", "missing"))
        want = norm(mnem, ops, addr)
        why = next((n for n, f in RESERVED if f(mnem, ops, raw)), None)
        if why and val == "illegal":
            reserved[why] += 1
            continue
        if nb == WORD:
            n_w[fn] += 1
            if kind != "w" or (val != "ok" and mnem not in NOT_INSN):
                bad[fn].append((addr, want, f"{kind} {val}"))
            elif val == "ok" and mnem in NOT_INSN and fn:
                permissive.append((addr, want, "ok"))
            continue
        if fn:
            n_c[mnem] += 1
        else:
            n_c_out += 1
        if kind != "c":
            bad[fn].append((addr, want, f"{kind} {val}"))
        elif val == "illegal":
            if mnem not in NOT_INSN:
                bad[fn].append((addr, want, "illegal"))
        elif val.startswith("zcmp "):
            got = norm(*(val[len("zcmp "):].split(None, 1) + [""])[:2], addr)
            if got != want:
                bad[fn].append((addr, want, got))
        elif mnem in NOT_INSN:
            (permissive if fn else bad[fn]).append((addr, want, f"expands to {val}"))
        else:
            exp.append((addr, want, fn, int(val, 16)))

    texts = disasm_words(cross, [w for *_, w in exp])
    for (addr, want, fn, w), got in zip(exp, texts):
        if got != want:  # both pc-relative (norm)
            bad[fn].append((addr, want, f"{got}  [{w:08x}]"))

    print(f"check_decode: {elf}")
    print(f"  code ranges: " + " ".join(f"{lo:#x}-{hi:#x}" for lo, hi in ranges))
    print(f"  in functions: 16-bit {sum(n_c.values())}, 32-bit {n_w[True]}; "
          f"outside (rodata in .text, informational): 16-bit {n_c_out}, 32-bit {n_w[False]}")
    print("  16-bit by mnemonic: " + ", ".join(f"{m} {c}" for m, c in n_c.most_common()))
    print("  reserved, objdump decodes, rvsim illegal (ok): " +
          (", ".join(f"{n} {c}" for n, c in reserved.items()) or "none"))
    for lst, title in ((bad[True], "MISMATCHES in functions"), (bad[False], "mismatches outside functions (data)"),
                       (permissive, "rvsim executes, objdump: no insn (informational)")):
        print(f"  {title}: {len(lst)}")
        for addr, want, got in lst[:MAX_LIST]:
            print(f"    {addr:08x}  objdump '{want}'  rvsim '{got}'")
    return not bad[True]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("elf", nargs="?")
    ap.add_argument("image", nargs="?", help="flash image (offset 0 = address 0)")
    ap.add_argument("--rvsim", required=True)
    ap.add_argument("--cross", default="riscv-none-elf-")
    ap.add_argument("--exhaustive", action="store_true")
    ap.add_argument("--flash-size", type=lambda v: int(v, 0), default=FLASH_SIZE, help="flash chip bytes (rvsim -b)")
    a = ap.parse_args()
    global FLASH_SIZE
    FLASH_SIZE = a.flash_size
    if a.exhaustive:
        with tempfile.TemporaryDirectory() as d:
            ok = compare(*build_exhaustive(a.cross, d), a.rvsim, a.cross)
    elif a.elf and a.image:
        ok = compare(a.elf, a.image, a.rvsim, a.cross)
    else:
        ap.error("need elf + image, or --exhaustive")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
