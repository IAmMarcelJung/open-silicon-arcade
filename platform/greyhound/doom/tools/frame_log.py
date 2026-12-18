#!/usr/bin/env python3
"""Frame timing from the FRAME_LOG UART lines ("FT <gametic> <frames> <cycles>", i_video.c).

  frame_log.py avg LOG [--fcpu HZ]
      s/frame + fps over the last half of the frames (rvsim's window: marker intervals
      from_n/2 .. end); LOG = rvsim stdout (console) or a captured UART stream.
  frame_log.py check LOG RVSIM_LOG [--fcpu HZ] [--tol FRAC]
      the average above against rvsim's own "s/hit" line of the same run (RVSIM_LOG = its stderr);
      exit 1 when they differ by more than --tol.
  frame_log.py join SILICON_LOG EMU_LOG [--fcpu HZ] [-o CSV]
      per gametic (FRAME_LOG=1 runs): silicon s/frame vs rvsim s/frame, ratio, and the mean ratio.
      Tics seen more than once in either log (wipes, menus) are skipped.
"""
import argparse
import re
import statistics
import sys

DEFAULT_FCPU = 25175000
LINE_RE = re.compile(r"^FT (\d+) (\d+) (\d+)\s*$")
RVSIM_HIT_RE = re.compile(r"marker \w+ hit (\d+) times; last (\d+) intervals: ([\d.]+) s/hit")
WINDOW_DIV = 2
DEFAULT_TOL = 0.01


def read_log(path):
    """[(gametic, frames, cycles)] from every FT line (anywhere in the file)."""
    rows = []
    with open(path, errors="replace") as f:
        for line in f:
            m = LINE_RE.search(line.rstrip("\n").lstrip("\r"))
            if m:
                rows.append(tuple(int(g) for g in m.groups()))
    return rows


def window_avg(rows, fcpu):
    """Average s/frame over the last half of the frames: whole lines, from the line at frames/2."""
    total = sum(fr for _, fr, _ in rows)
    if not total:
        sys.exit("frame_log: no FT lines")
    seen = 0
    cycles = frames = 0
    for _, fr, cyc in rows:
        if seen >= total // WINDOW_DIV:
            cycles += cyc
            frames += fr
        seen += fr
    return cycles / frames / fcpu, frames


def cmd_avg(a):
    spf, frames = window_avg(read_log(a.log), a.fcpu)
    print(f"{spf:.4f} s/frame ({1 / spf:.3f} fps) over {frames} frames")


def cmd_check(a):
    spf, frames = window_avg(read_log(a.log), a.fcpu)
    ref = None
    with open(a.rvsim_log, errors="replace") as f:
        for line in f:
            m = RVSIM_HIT_RE.search(line)
            if m:
                ref = float(m.group(3))
    if ref is None:
        sys.exit("frame_log: no 's/hit' line in the rvsim log")
    diff = spf / ref - 1
    print(f"FT lines {spf:.4f} s/frame ({frames} frames) vs rvsim marker {ref:.4f} s/hit: {diff * 100:+.2f}%")
    if abs(diff) > a.tol:
        sys.exit(1)


def per_tic(rows, fcpu):
    """{gametic: s/frame} for tics logged exactly once (FRAME_LOG=1 lines)."""
    count = {}
    for t, fr, _ in rows:
        count[t] = count.get(t, 0) + 1
    return {t: cyc / fr / fcpu for t, fr, cyc in rows if count[t] == 1 and fr == 1}


def cmd_join(a):
    sil, emu = per_tic(read_log(a.silicon), a.fcpu), per_tic(read_log(a.emu), a.fcpu)
    tics = sorted(set(sil) & set(emu))
    if not tics:
        sys.exit("frame_log: no common single-frame gametics (FRAME_LOG=1 in both runs?)")
    out = ["gametic,silicon_s,rvsim_s,ratio"]
    ratios = []
    for t in tics:
        ratios.append(sil[t] / emu[t])
        out.append(f"{t},{sil[t]:.5f},{emu[t]:.5f},{ratios[-1]:.4f}")
    text = "\n".join(out) + "\n"
    if a.o:
        with open(a.o, "w") as f:
            f.write(text)
    print(f"{len(tics)} common tics; silicon/rvsim mean {statistics.mean(ratios):.3f}, "
          f"median {statistics.median(ratios):.3f}, min {min(ratios):.3f}, max {max(ratios):.3f}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, args in (("avg", cmd_avg, ["log"]), ("check", cmd_check, ["log", "rvsim_log"]),
                           ("join", cmd_join, ["silicon", "emu"])):
        s = sub.add_parser(name)
        for x in args:
            s.add_argument(x)
        s.add_argument("--fcpu", type=int, default=DEFAULT_FCPU)
        if name == "check":
            s.add_argument("--tol", type=float, default=DEFAULT_TOL)
        if name == "join":
            s.add_argument("-o")
        s.set_defaults(fn=fn)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
