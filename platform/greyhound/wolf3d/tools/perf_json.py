#!/usr/bin/env python3
"""perf_json.py: perf/*.json (framerate data) from tools/variant.sh + profile_variant.sh
results in gen/v/<name> (marks.txt, profile.json). Steps / what-ifs are listed below; rerun after
new measurements, then upload the changed files (see perf/PERF.md)."""
import json
import os
import subprocess

F_CPU = 25175000
FIRST, LAST = 150, 500
V = "gen/v"
FB = {"fpga_does": "framebuffer 160x120x8, VGA scanout, 4x4 scale, dither (designer vga_framebuffer_periph)",
      "fpga_lc": 330, "fpga_lc_total": 784, "fpga_sram": 7, "fpga_sram_total": 7, "fpga_cpu_if": 4,
      "fpga_cpu_if_total": 4, "fpga_muladd": 0, "fpga_muladd_total": 7}
STEPS = [  # (variant, step, change, commit)
    ("stock", "stock port", "Wolf4SDL as is: 320 rays, all code in XIP flash, 320x200 screen in PSRAM", "9f9970b (RAY_STEP=1 SRAM_TEXT_LD=/dev/null)"),
    ("B", "ray caster in SRAM", "AsmRefresh + ScalePost + 10 hot scalars in SRAM (5.8 KB)", "9f9970b (RAY_STEP=1)"),
    ("final", "rays for shown columns", "RAY_STEP=2: rays only for the 160 columns the fb shows", "9f9970b"),
    ("fbview_buf", "3D view at fb size", "view drawn at fb resolution (160 columns, 4:3 look kept) into a fb-size back buffer, copied to the fb; status bar copied only when changed (FB_VIEW=1)", "e0f34a7"),
    ("strips", "view composed in SRAM strips", "rays + sprites recorded, then each 8-column strip composed in a stack (SRAM) buffer and written to the fb once: no back buffer, no flicker (FBV_MODE=2, default)", "429bdbf"),
    ("strips3", "renderer scalars in SRAM", "31 hot renderer variables (vbuf, clip, view*, tile steps) into SRAM; sprites start at the strip's first column", "27f5bc2"),
    ("spotgen", "no per-frame visibility clear", "spotvis stores the frame generation instead of a 4 KB PSRAM memset per frame", "963e713"),
    ("core", "sprite scaler in SRAM", "ScaleShape + SimpleScaleShape share one 580 B body, placed in SRAM (sprite loops off the 8-line XIP cache)", "397861b"),
    ("dirty", "status bar rows only", "a flip copies only the changed screen rows (status bar), word loads", "33780ee"),
    ("hitsram", "wall hits in SRAM", "HitVertWall + HitHorizWall + CalcHeight in SRAM (door hits moved out of AsmRefresh to make room)", "99c9396"),
    ("scal", "hot scalars in SRAM", "19 small statics next to .bss end (pushwall/tile state, object list heads) into SRAM; ScalePost skips clipped rows in one step", "784f3a2"),
    ("scal_nw", "demo tic wait off (measurement)", "DEMO_NOWAIT: demo playback waits 4 tics per frame (cap 17.5 fps); without the wait the same frames show the real work. From here on: uncapped", "39432aa"),
    ("coarse_nw", "coarse visibility bitmap", "128 B SRAM bitmap (1 bit per 2x2 tiles) skips off-screen statics/actors before any PSRAM read", "39432aa"),
    ("rect_nw", "status bar rectangle", "a flip copies only the changed rectangle (face, digits)", "32a1183"),
    ("sram4_nw", "SRAM repick", "pushwall code out of AsmRefresh (4.1 -> 2.0 KB); strip compose, sprite setup, DoActor into SRAM", "9855f9f"),
    ("wh_nw", "wall heights in SRAM", "wallheight: 160 shorts in SRAM instead of a 1280 B PSRAM heap block", "fcba3bb"),
    ("sp_nw", "wall post pointer loop", "ScalePost inner loop as a pointer loop with one taken branch per pixel", "25c1062"),
]
WHATIF = [  # (variant, group, config, base variant, note)
    ("fbview", "Draw the view straight into the shown fb (no back buffer)", "FBV_DIRECT=1 on '3D view at fb size'", "fbview_buf", "simulation only; flickers as is (clear then overdraw), target of per-column compositing"),
    ("final_scr", "Screen off PSRAM (rvsim -W, 3 cycles/access ~ drawing into the fabric fb)", "on the default build", "final", "simulation only; step 3 plan"),
    ("B_scr", "Screen off PSRAM (rvsim -W, 3 cycles/access ~ drawing into the fabric fb)", "on 'ray caster in SRAM'", "B", "simulation only"),
    ("base_scr", "Screen off PSRAM (rvsim -W, 3 cycles/access ~ drawing into the fabric fb)", "on the stock port", "stock", "simulation only"),
    ("A", "Other SRAM pick", "small wall/sprite functions instead of AsmRefresh (no -W)", "stock", "simulation only; lost to the AsmRefresh pick"),
]
# Rows that are not simulations of this port: (group, config, s_frame, base, source, note)
EXTRA_WHATIF = [
    ("Estimate, not simulated: after step 3", "fb rendering + 160-column sprites/clears + better SRAM pick",
     0.13, "final", "feasibility-study projection (3.0-3.5 Mcycles/frame)", "estimate only, range 0.12-0.14 s"),
    ("Reference: Doom v1 baseline in the same emulator", "Doom v1 baseline", 1.87, "stock",
     "doom perf/PERF.md", "other game; silicon 1.88-2.13 s/frame"),
]
# Silicon (bench LA on the FRAME_MARK strobe, demo 1 window, 25.000 MHz): variant -> s/frame
SILICON = {"core": 0.0681,    # fbmark-99fe697, 2026-11-17 board (339 frames; rvsim 0.067 at 25.175 MHz)
           "wh_nw": 0.0480}   # fbmark-nowait-fcba3bb, 2026-11-18 board (341 frames, DEMO_NOWAIT; rvsim 0.047)
SUBSYS = [  # (subsystem, function name prefixes)
    ("ray casting (ThreeDRefresh incl. inlined parts)", ("_Z10AsmRefreshv", "_Z13ThreeDRefreshv", "_Z12HitHorizWallv",
                                                         "_Z11HitVertWallv", "_Z10CalcHeightv", "_Z12HitHorizDoor", "_Z11HitVertDoor")),
    ("wall columns", ("_Z9ScalePostv",)),
    ("sprites", ("_Z16SimpleScaleShape", "_Z10ScaleShape", "_ZL14ScaleShapeCore")),
    ("floor/ceiling + clears (memset)", ("memset", "_Z14VGAClearScreenv")),
    ("strip compose + fb writes", ("_ZL16FbvComposeStrips",)),
    ("video out (fb)", ("_Z8SDL_Flip", "_ZL7present", "fbv_view_drawn")),
    ("memory copy", ("memcpy",)),
]
CAUSES = [("fetch", "instruction fetch"), ("xip_miss", "flash cache miss"), ("psram", "PSRAM access"),
          ("sram", "SRAM access"), ("flash_data", "flash data"), ("fabric_ram", "fabric RAM (what-if)"),
          ("periph", "peripherals"), ("exec", "execute")]


def frame_s(name):
    m = [int(l.split()[0]) for l in open(f"{V}/{name}/marks.txt")]
    return (m[LAST] - m[FIRST]) / (LAST - FIRST) / F_CPU


def profile(name):
    return json.load(open(f"{V}/{name}/profile.json"))


def split(name):
    p = profile(name)
    out = {s: 0.0 for s, _ in SUBSYS}
    out["game logic + rest"] = 0.0
    for f in p["functions"]:
        sub = next((s for s, pre in SUBSYS if f["name"].startswith(pre)), "game logic + rest")
        out[sub] += f["pct"]
    rest = 100 - sum(out.values())
    out["game logic + rest"] += rest  # functions below the profile's --top
    return out


def causes(name):
    tot = {}
    for c in profile(name)["categories"]:
        for k, v in c["causes"].items():
            tot[k] = tot.get(k, 0) + v
    return tot


def main():
    steps, cpu_split, cpu_cause, whatif = [], [], [], []
    for i, (v, step, change, commit) in enumerate(STEPS, 1):
        s = frame_s(v)
        sp = split(v)
        steps.append({"order": i, "step": step, "date": "2026-11-17", "rvsim_s_frame": round(s, 3),
                      "rvsim_fps": round(1 / s, 2), "mcycles_frame": round(s * F_CPU / 1e6, 2),
                      "silicon_s_frame": SILICON.get(v),
                      "silicon_fps": round(1 / SILICON[v], 2) if v in SILICON else None,
                      "cpu_feed_pct": round(sp["video out (fb)"], 2), **FB, "change": change, "commit": commit})
        cpu_split += [{"step": step, "subsystem": k, "pct": round(x, 2)} for k, x in sp.items()]
        c = causes(v)
        cpu_cause += [{"step": step, "cause": lab, "pct": round(c.get(k, 0), 2)} for k, lab in CAUSES if c.get(k, 0) > 0]
    for v, group, config, base, note in WHATIF:
        s, b = frame_s(v), frame_s(base)
        whatif.append({"group": group, "config": config, "s_frame": round(s, 3), "fps": round(1 / s, 2),
                       "mcycles_frame": round(s * F_CPU / 1e6, 2), "base": round(b, 3),
                       "delta_pct": round((s / b - 1) * 100, 1), "source": f"tools/variant.sh {v}", "note": note,
                       "chart": True})
    for group, config, s, base, source, note in EXTRA_WHATIF:
        b = frame_s(base)
        whatif.append({"group": group, "config": config, "s_frame": s, "fps": round(1 / s, 2),
                       "mcycles_frame": round(s * F_CPU / 1e6, 2), "base": round(b, 3),
                       "delta_pct": round((s / b - 1) * 100, 1), "source": source, "note": note, "chart": True})
    for name, data in (("steps", steps), ("cpu_split", cpu_split), ("cpu_cause", cpu_cause), ("whatif", whatif)):
        with open(f"perf/{name}.json", "w") as f:
            json.dump(data, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
