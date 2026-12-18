#!/usr/bin/env python3
"""Flash code range of an ELF as "lo,hi" for rvsim -Y: from the .text section start to the end
of the last function in flash (rodata after it stays on XIP)."""
import argparse
import subprocess
import sys

FLASH_END = 0x01000000     # rvsim FLASH_WINDOW
CODE_TYPES = "tTwW"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("elf")
    ap.add_argument("--nm", default="riscv-none-elf-nm")
    ap.add_argument("--section", default=".text")
    ap.add_argument("--objdump", default=None, help="default: --nm with nm -> objdump")
    args = ap.parse_args()
    objdump = args.objdump or args.nm[:-2] + "objdump"

    lo = None
    hdr = subprocess.run([objdump, "-h", args.elf], check=True, capture_output=True, text=True).stdout
    for line in hdr.splitlines():
        f = line.split()
        if len(f) > 3 and f[1] == args.section:
            lo = int(f[3], 16)
    if lo is None:
        sys.exit("no section %s in %s" % (args.section, args.elf))

    hi = lo
    out = subprocess.run([args.nm, "-S", "--defined-only", args.elf], check=True, capture_output=True,
                         text=True).stdout
    for line in out.splitlines():
        f = line.split()
        if len(f) == 4 and f[2] in CODE_TYPES:
            a, n = int(f[0], 16), int(f[1], 16)
            if lo <= a < FLASH_END:
                hi = max(hi, a + n)
    print("0x%08X,0x%08X" % (lo, hi))


if __name__ == "__main__":
    main()
