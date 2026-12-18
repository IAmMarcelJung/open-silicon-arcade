#!/usr/bin/env python3
"""variants_table.py — markdown table of tools/march_variant.sh results (one dir per variant).

Usage: variants_table.py DIR... [--base S_PER_FRAME]
Per DIR: stats.json, prof/profile.json, decode/check_decode.txt, frames_vs_a.txt (frames_cmp.py output),
pad/summary.json (make pad-sweep: s/frame per code shift; "Δ mean" vs the first DIR's pad mean).
Totals are per run (EMU_MS); "/hit" = total / marker hits (whole-run average incl. boot).
"""
import argparse
import json
import os
import re

BASE_S_PER_FRAME = 1.126   # rv32ima_zicsr baseline, rvsim 600 s
CAUSES = ("fetch", "xip_miss", "psram")
ZCMP = ("cm.push", "cm.pop", "cm.popret", "cm.popretz", "cm.mvsa01", "cm.mva01s")
MEGA = 1e6
KIB = 1024


def read(path):
    return open(path).read() if os.path.exists(path) else ""


def cause_split(path):
    if not os.path.exists(path):
        return {}
    cats = json.load(open(path))["categories"]
    return {c: sum(cat["causes"].get(c, 0) for cat in cats) for c in CAUSES}


def frames_ok(text):
    m = re.search(r"compared (\d+) keys.*?(\d+) identical, (\d+) differ", text)
    if not m:
        return "?"
    return "%s %s/%s" % ("ok" if "FRAMES IDENTICAL" in text else "FAIL", m.group(2), m.group(1))


def pad_stats(path):
    """(min, mean, max) s/frame over the pad sweep, or None."""
    if not os.path.exists(path):
        return None
    sp = [r["s_per_frame"] for r in json.load(open(path))["rows"]]
    return min(sp), sum(sp) / len(sp), max(sp)


def decode_ok(text):
    n = [int(x) for x in re.findall(r"MISMATCHES in functions: (\d+)", text)]
    return "?" if not n else ("ok" if not any(n) else "FAIL %d" % sum(n))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--base", type=float, default=BASE_S_PER_FRAME)
    a = ap.parse_args()
    rows = []
    pad_base = pad_stats(os.path.join(a.dirs[0], "pad", "summary.json"))
    for d in a.dirs:
        st = json.load(open(os.path.join(d, "stats.json")))
        r, s = st["rvsim"], st["static"]
        cs = cause_split(os.path.join(d, "prof", "profile.json"))
        hits = r["marker_hits"]
        pad = pad_stats(os.path.join(d, "pad", "summary.json"))
        pad_cols = (["%.3f/%.3f/%.3f" % pad, "%.1f%%" % (100.0 * (pad[2] / pad[0] - 1)),
                     "%+.1f%%" % (100.0 * (pad[1] / pad_base[1] - 1)) if pad_base else "-"]
                    if pad else ["-", "-", "-"])
        rows.append([
            os.path.basename(os.path.normpath(d)), st["label"],
            "%.3f" % r["s_per_frame"], "%+.1f%%" % (100.0 * (r["s_per_frame"] / a.base - 1)), *pad_cols,
            "%.1f" % (r["insns"] / MEGA), "%.2f" % (r["insns"] / hits / MEGA), "%.2f" % r["cpi"],
            "%.2f" % (r["xip_misses"] / MEGA), "%.1f" % (r["xip_misses"] / hits / KIB),
            "/".join("%.1f" % cs.get(c, 0) for c in CAUSES),
            "%.1f" % (st["code_bytes"] / KIB), "%.1f" % (st["text_bytes"] / KIB),
            "%.1f" % st["compressed_static_pct"], "%.1f" % r["compressed_dyn_pct"], "%.2f" % r["insns_per_word"],
            "%d/%d/%d/%d" % (s.get("zba", 0), s.get("zbb", 0), s.get("zbs", 0), s.get("zcb", 0)),
            "/".join(str(s.get(z, 0)) for z in ZCMP[:3]),
            ", ".join("%s=%s" % kv for kv in sorted(st["multilib"].items())),
            frames_ok(read(os.path.join(d, "frames_vs_a.txt"))),
            decode_ok(read(os.path.join(d, "decode", "check_decode.txt"))),
            str(r["stack_used"]),
        ])
    head = ["var", "make vars", "s/frame", "Δ", "pad min/mean/max", "spread", "Δ mean", "insns M", "insns/hit M", "CPI", "XIP miss M",
            "miss/hit K", "fetch/xip/psram %", "code KB", ".text KB", "16-bit static %", "compr. dyn %",
            "insns/word", "Zba/Zbb/Zbs/Zcb", "push/pop/popret", "multilib", "frames", "decode", "stack B"]
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for row in rows:
        print("| " + " | ".join(row) + " |")


if __name__ == "__main__":
    main()
