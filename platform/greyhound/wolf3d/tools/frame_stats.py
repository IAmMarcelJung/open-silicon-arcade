#!/usr/bin/env python3
"""frame_stats.py MARKS FIRST LAST [F_CPU]: mean frame time between FRAME_MARK writes FIRST..LAST
(rvsim -M file, one cycle count per line; 0-based mark indices; demo frames are tic-paced, so the
same indices are the same game frames in every build)."""
import sys

DEFAULT_F_CPU = 25175000


def main():
    path, first, last = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    fcpu = int(sys.argv[4]) if len(sys.argv) > 4 else DEFAULT_F_CPU
    marks = [int(l.split()[0]) for l in open(path) if l.strip()]
    if len(marks) <= last:
        sys.exit("frame_stats: only %d marks, need %d" % (len(marks), last + 1))
    cyc = (marks[last] - marks[first]) / (last - first)
    s = cyc / fcpu
    print("frames %d..%d: %.2f Mcycles/frame, %.3f s/frame (%.2f fps) at %.3f MHz"
          % (first, last, cyc / 1e6, s, 1 / s, fcpu / 1e6))


if __name__ == "__main__":
    main()
