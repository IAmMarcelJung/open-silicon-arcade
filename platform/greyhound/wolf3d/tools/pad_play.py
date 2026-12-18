#!/usr/bin/env python3
"""pad_play.py OUT_DIR WOLF_FULL_BIN [STOP_S ...]: rvsim check of PAD=1 with a scripted SNES pad.
Demo -> Start (menu) -> A x3 (new game, episode, difficulty; the 3rd lands in the menu transition, the 4th
picks) -> fire (ammo 8 -> 7) -> use -> walk to the door. One rvsim per STOP_S (parallel), final.ppm each,
montage OUT_DIR/pad_play.png. Gameplay starts at ~122 s emulated."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../tools"))
import pad_stream as ps  # noqa: E402

F_CPU = 25175000
PKT_MS = 50                       # one packet per 50 ms (keepalive pace)
BYTES_PER_PKT = 4
START_MS = 79000                  # demo 1 is running
STOP_S = [134, 139, 142, 147, 150]
RVSIM_OPTS = ["-b", "4194304", "-I", "8192,32,1,4,188,0", "-f", str(F_CPU), "-a", "1,1,2048", "-q"]
B = {"NONE": 0, "B": 1 << 0, "START": 1 << 3, "UP": 1 << 4, "LEFT": 1 << 6, "A": 1 << 8}
SEQ = [("NONE", 1000), ("START", 300), ("NONE", 2000), ("A", 300), ("NONE", 2000), ("A", 300), ("NONE", 2000),
       ("A", 300), ("NONE", 29700), ("A", 300), ("NONE", 18000), ("A", 3000), ("NONE", 2000), ("B", 300),
       ("NONE", 2000), ("UP", 3000), ("NONE", 3000)]


def main():
    out, image = sys.argv[1], sys.argv[2]
    stops = [int(s) for s in sys.argv[3:]] or STOP_S
    os.makedirs(out, exist_ok=True)
    stream = os.path.join(out, "stream.bin")
    with open(stream, "wb") as f:
        f.write(b"".join(ps.pkt(B[k]) * (ms // PKT_MS) for k, ms in SEQ))
    cpb = F_CPU * PKT_MS // 1000 // BYTES_PER_PKT
    rvsim = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../sdk/tools/rvsim/rvsim")
    procs = []
    for s in stops:
        d = os.path.join(out, "t%d" % s)
        os.makedirs(d, exist_ok=True)
        procs.append(subprocess.Popen([rvsim] + RVSIM_OPTS + ["-t", str(s * 1000), "-F", d, "-u",
                                       "%s,%d,%d" % (stream, cpb, START_MS), image],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for p in procs:
        p.wait()
    frames = [os.path.join(out, "t%d" % s, "final.ppm") for s in stops]
    subprocess.run(["montage"] + frames + ["-tile", "%dx1" % len(stops), "-geometry", "320x240+2+2",
                                           os.path.join(out, "pad_play.png")], check=True)
    print("montage:", os.path.join(out, "pad_play.png"))


if __name__ == "__main__":
    main()
