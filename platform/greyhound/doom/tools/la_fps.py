#!/usr/bin/env python3
"""Frame timing from a logic-analyzer capture of the FRAME_MARK strobe (i_video.c, Pmod J13 pin 1).

  la_fps.py avg CAPTURE.vcd [--channel NAME] [--frame-edges both|rise]
      The strobe toggles once per I_FinishUpdate, so every edge (default) is one frame boundary;
      s/frame + fps over the last half of the intervals (frame_log.py's / rvsim's window).
  la_fps.py edges CAPTURE.vcd [--channel NAME]
      one interval per line (s), for plots.

CAPTURE = sigrok-cli -O vcd output, or a KingstVIS CSV export (header "Time[s],Channel 0,...", one row per sample
or per change; time unit from the header, default s). With several channels pick one with --channel (VCD: name;
CSV: header text or 0-based column among the channels).
"""
import argparse
import re
import sys

TIMESCALE_RE = re.compile(r"\$timescale\s+(\d+)\s*(fs|ps|ns|us|ms|s)\s+\$end", re.S)
VAR_RE = re.compile(r"\$var\s+\w+\s+\d+\s+(\S+)\s+(\S+)")
UNITS = {"fs": 1e-15, "ps": 1e-12, "ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}
WINDOW_DIV = 2
SIGROK_FRAME_MARKERS = ("FRAME-BEGIN", "FRAME-END")


TIME_UNIT_RE = re.compile(r"\[(fs|ps|ns|us|ms|s)\]", re.I)


def read_csv_edges(text, channel):
    """KingstVIS-style CSV: time column + one column per channel; edges = value changes of one channel."""
    rows = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.startswith(";")]
    header = [h.strip() for h in rows[0].split(",")]
    unit = 1.0
    m = TIME_UNIT_RE.search(header[0])
    if m:
        unit = UNITS[m.group(1).lower()]
    chans = header[1:]
    if channel is None:
        if len(chans) != 1:
            sys.exit(f"la_fps: several channels {chans}: pick one with --channel")
        col = 1
    elif channel in chans:
        col = 1 + chans.index(channel)
    elif channel.isdigit() and int(channel) < len(chans):
        col = 1 + int(channel)
    else:
        sys.exit(f"la_fps: channel {channel} not in capture (have {chans})")
    last, edges = None, []
    for ln in rows[1:]:
        f = ln.split(",")
        v = f[col].strip()
        if last is not None and v != last:
            edges.append(float(f[0]) * unit)
        last = v
    return edges


def read_edges(path, channel):
    """Times (s) of every value change of the channel (VCD ids resolved by name, else the only one)."""
    text = open(path, errors="replace").read()
    if "$enddefinitions" not in text:
        return read_csv_edges(text, channel)
    # sigrok-cli wraps its VCD in FRAME-BEGIN / FRAME-END (the latter glued to the last value).
    for marker in SIGROK_FRAME_MARKERS:
        text = text.replace(marker, " ")
    m = TIMESCALE_RE.search(text)
    if not m:
        sys.exit("la_fps: no $timescale in the capture")
    unit = int(m.group(1)) * UNITS[m.group(2)]
    names = {ident: name for ident, name in VAR_RE.findall(text)}
    if channel:
        ids = [i for i, n in names.items() if n == channel]
        if not ids:
            sys.exit(f"la_fps: channel {channel} not in capture (have {sorted(names.values())})")
        ident = ids[0]
    elif len(names) == 1:
        ident = next(iter(names))
    else:
        sys.exit(f"la_fps: several channels {sorted(names.values())}: pick one with --channel")
    t, last, edges = 0, None, []
    # sigrok writes "#<t> 1! 0\"" (values on the timestamp line); other writers put one token per line.
    for tok in text.split("$enddefinitions")[-1].split():
        if tok.startswith("#"):
            t = int(tok[1:])
        elif tok[0] in "01" and tok[1:] == ident:
            if last is not None and tok[0] != last:
                edges.append(t * unit)
            last = tok[0]
    return edges


def intervals(edges, rise_only):
    if rise_only:
        edges = edges[::2]
    return [b - a for a, b in zip(edges, edges[1:])]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("avg", "edges"):
        s = sub.add_parser(name)
        s.add_argument("capture")
        s.add_argument("--channel")
        s.add_argument("--frame-edges", choices=("both", "rise"), default="both")
    a = p.parse_args()
    iv = intervals(read_edges(a.capture, a.channel), a.frame_edges == "rise")
    if a.cmd == "edges":
        print("\n".join(f"{v:.6f}" for v in iv))
        return
    if len(iv) < 2:
        sys.exit("la_fps: fewer than 2 frame intervals in the capture")
    win = iv[len(iv) // WINDOW_DIV:]
    spf = sum(win) / len(win)
    print(f"{spf:.4f} s/frame ({1 / spf:.3f} fps) over {len(win)} frames")


if __name__ == "__main__":
    main()
