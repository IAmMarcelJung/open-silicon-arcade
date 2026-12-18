#!/usr/bin/env python3
"""Compare Doom frames of two builds at equal game tics (rvsim, no hardware).

  frames_diff.py run IMAGE ELF OUT [--ms MS] [--keys KEYS] [--mark SYM]
      rvsim with -m SYM (default I_FinishUpdate; the frame on the fb at that moment is the PREVIOUS one when I_FinishUpdate
      copies it (stock), the current one when the renderer draws into the fb (FB_RENDER): compare those two builds with
      --mark I_StartFrame, which sees the previous frame in both) -K gametic -H OUT/hashes.txt (+ -F OUT -k KEYS:
      OUT/key_<tic>.ppm); prints rvsim's summary (s/frame marker line).
  frames_diff.py keys A/hashes.txt B/hashes.txt [-o KEYS] [--max N] [--differ]
      tics shown by exactly one frame in both runs (wipes/menus repeat a tic);
      prints how many hashes are equal; --differ lists only tics whose frames differ.
  frames_diff.py diff A B [--keys KEYS] [--out DIR]
      per tic: shown (fb) pixels that differ between A/key_<tic>.ppm and B/...,
      mean |RGB| difference; DIR/key_<tic>.ppm = A | B | diff (white = differs).

Pure Python (no numpy/PIL) so it runs next to rvsim on any host.
"""
import argparse
import os
import subprocess
import sys

MARK_SYM = "I_FinishUpdate"
KEY_SYM = "gametic"
DEFAULT_MS = 600000
RVSIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../sdk/tools/rvsim/rvsim")
NM = "riscv-none-elf-nm"
# rvsim PPM: each fb pixel is a FB_SCALE x FB_SCALE block, checkerboard dither;
# pixels (0,0) and (1,0) of a block hold both dither phases = the whole fb byte.
FB_SCALE = 4
RGB = 3
PPM_MAX = 255
DIFF_DIM = 3          # diff panel: unchanged pixels at 1/DIFF_DIM brightness
PANELS = 3
DEFAULT_MAX_KEYS = 200


def sym_addr(elf, name, nm):
    out = subprocess.run([nm, elf], check=True, capture_output=True, text=True).stdout
    for line in out.splitlines():
        f = line.split()
        if len(f) == 3 and f[2] == name:
            return "0x" + f[0]
    sys.exit(f"{elf}: no symbol {name}")


def cmd_run(a):
    os.makedirs(a.out, exist_ok=True)
    argv = [a.rvsim, "-q", "-t", str(a.ms), "-m", sym_addr(a.elf, a.mark, a.nm),
            "-K", sym_addr(a.elf, KEY_SYM, a.nm), "-H", os.path.join(a.out, "hashes.txt")]
    if a.keys:
        argv += ["-F", a.out, "-k", a.keys]
    r = subprocess.run(argv + [a.image], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    sys.stderr.write(r.stderr)
    with open(os.path.join(a.out, "rvsim.txt"), "w") as f:
        f.write(r.stderr)
    return 0 if r.returncode <= 1 else r.returncode   # 1 = time limit (Doom never stops)


def read_hashes(path):
    seen = {}
    with open(path) as f:
        for line in f:
            k, h = line.split()
            seen.setdefault(int(k), []).append(h)
    return {k: v[0] for k, v in seen.items() if len(v) == 1}


def cmd_keys(a):
    ha, hb = read_hashes(a.a), read_hashes(a.b)
    common = sorted(set(ha) & set(hb))
    same = sum(ha[k] == hb[k] for k in common)
    print(f"{len(common)} common tics (single frame in both), {same} identical, {len(common) - same} differ")
    if a.differ:
        common = [k for k in common if ha[k] != hb[k]]
    if a.max and len(common) > a.max:
        step = len(common) / a.max
        common = [common[int(i * step)] for i in range(a.max)]
    if a.o:
        with open(a.o, "w") as f:
            f.writelines(f"{k}\n" for k in common)
    return 0


def read_ppm(path):
    with open(path, "rb") as f:
        data = f.read()
    tok, pos = [], 0
    while len(tok) < 4:
        while data[pos:pos + 1].isspace():
            pos += 1
        end = pos
        while not data[end:end + 1].isspace():
            end += 1
        tok.append(data[pos:end])
        pos = end
    if tok[0] != b"P6" or int(tok[3]) != PPM_MAX:
        sys.exit(f"{path}: not an 8-bit P6 PPM")
    w, h = int(tok[1]), int(tok[2])
    return w, h, data[pos + 1:pos + 1 + w * h * RGB]


def write_ppm(path, w, h, pix):
    with open(path, "wb") as f:
        f.write(b"P6\n%d %d\n%d\n" % (w, h, PPM_MAX))
        f.write(pix)


def compare(pa, pb, out):
    w, h, a = read_ppm(pa)
    wb, hb, b = read_ppm(pb)
    if (w, h) != (wb, hb):
        sys.exit(f"{pa} vs {pb}: size differs")
    fw, fh = w // FB_SCALE, h // FB_SCALE
    stride = w * RGB
    differ, abs_sum = 0, 0
    mask = bytearray(fw * fh)
    for y in range(fh):
        row = y * FB_SCALE * stride
        for x in range(fw):
            o = row + x * FB_SCALE * RGB
            pxa, pxb = a[o:o + 2 * RGB], b[o:o + 2 * RGB]
            if pxa != pxb:
                differ += 1
                mask[y * fw + x] = 1
                abs_sum += sum(abs(p - q) for p, q in zip(pxa, pxb))
    if out:
        pix = bytearray(w * PANELS * h * RGB)
        for y in range(h):
            for p, src in enumerate((a, b)):
                d = (y * PANELS + p) * stride
                pix[d:d + stride] = src[y * stride:(y + 1) * stride]
            d = (y * PANELS + 2) * stride
            for x in range(w):
                o = y * stride + x * RGB
                if mask[(y // FB_SCALE) * fw + x // FB_SCALE]:
                    pix[d + x * RGB:d + x * RGB + RGB] = bytes((PPM_MAX,) * RGB)
                else:
                    pix[d + x * RGB:d + x * RGB + RGB] = bytes(c // DIFF_DIM for c in a[o:o + RGB])
        write_ppm(out, w * PANELS, h, bytes(pix))
    n = fw * fh
    return differ, n, abs_sum / (n * 2 * RGB)


def cmd_diff(a):
    if a.keys:
        keys = [int(l) for l in open(a.keys) if l.strip()]
    else:
        keys = sorted(int(f[4:-4]) for f in os.listdir(a.a) if f.startswith("key_") and f.endswith(".ppm"))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
    tot_d = tot_n = 0
    worst = (-1.0, 0)
    for k in keys:
        pa, pb = (os.path.join(d, f"key_{k}.ppm") for d in (a.a, a.b))
        if not (os.path.exists(pa) and os.path.exists(pb)):
            print(f"tic {k}: missing frame")
            continue
        d, n, mad = compare(pa, pb, a.out and os.path.join(a.out, f"key_{k}.ppm"))
        tot_d, tot_n = tot_d + d, tot_n + n
        worst = max(worst, (d / n, k))
        print(f"tic {k:6d}: {d:5d}/{n} shown px differ ({100.0 * d / n:5.1f}%), mean |dRGB| {mad:.2f}")
    if tot_n:
        print(f"all {len(keys)} tics: {100.0 * tot_d / tot_n:.2f}% shown px differ; worst tic {worst[1]} "
              f"({100.0 * worst[0]:.1f}%)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("image")
    r.add_argument("elf")
    r.add_argument("out")
    r.add_argument("--ms", type=int, default=DEFAULT_MS)
    r.add_argument("--keys")
    r.add_argument("--mark", default=MARK_SYM)
    r.add_argument("--rvsim", default=RVSIM)
    r.add_argument("--nm", default=NM)
    k = sub.add_parser("keys")
    k.add_argument("a")
    k.add_argument("b")
    k.add_argument("-o")
    k.add_argument("--max", type=int, default=DEFAULT_MAX_KEYS)
    k.add_argument("--differ", action="store_true")
    d = sub.add_parser("diff")
    d.add_argument("a")
    d.add_argument("b")
    d.add_argument("--keys")
    d.add_argument("--out")
    a = ap.parse_args()
    return {"run": cmd_run, "keys": cmd_keys, "diff": cmd_diff}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
