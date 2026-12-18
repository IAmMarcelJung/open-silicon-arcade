# Wolf3D framerate log

Regression: `tools/frames.sh gen/v/NAME` + `tools/frames_cmp.py gen/v/A gen/v/B` (fb hash per demo frame, rvsim -M so the FRAME_MARK store does not alias fb word 1;
all FB_VIEW steps so far are pixel-identical). Every step: `tools/variant.sh NAME SRAM_LD W_SCREEN [make args]` (s/frame over demo 1 frames 150..500,
rvsim -M, 25.175 MHz), `tools/profile_variant.sh gen/v/NAME` (CPU split over the same frames), then add the
step / what-if to `tools/perf_json.py` and rerun it -> `steps.json`, `cpu_split.json`, `cpu_cause.json`,
`whatif.json`. Silicon (bench, LA on the FRAME_MARK strobe, vga_fb_mark bitstream, 25.000 MHz):
fbmark-99fe697 (= 'sprite scaler in SRAM') demo 1 0.0681 s/frame = 14.68 fps (339 frames), rvsim 0.067 = 14.96 fps
at 25.175 MHz -> silicon +0.9% at equal clock; 70-149 s mean 14.58 fps; picture + status bar correct (camera).
fbmark-nowait-fcba3bb (= 'wall heights in SRAM', DEMO_NOWAIT) demo 1 0.0480 s/frame = 20.85 fps (341 frames), rvsim
0.047 = 21.49 fps -> silicon +1.4% at equal clock; picture OK (credits, E1M1 + status bar, high scores).
Bench queue: one Wolf3D image = best sim (now fbmark-nowait-fcba3bb, run).

| step | Mcycles/frame | s/frame | fps | change |
|---|---|---|---|---|
| stock port | 11.74 | 0.466 | 2.14 | Wolf4SDL as is (RAY_STEP=1, SRAM_TEXT_LD=/dev/null) |
| ray caster in SRAM | 7.54 | 0.300 | 3.34 | AsmRefresh + ScalePost + 10 scalars in SRAM |
| rays for shown columns | 6.08 | 0.242 | 4.14 | RAY_STEP=2 (9f9970b) |
| 3D view at fb size | 3.56 | 0.141 | 7.08 | FB_VIEW=1: view at 160 columns into a fb-size back buffer, status bar on change (e0f34a7) |
| view composed in SRAM strips | 3.11 | 0.124 | 8.09 | FBV_MODE=2: 8-column strips composed on the stack, written once (no flicker, default, 429bdbf) |
| renderer scalars in SRAM | 2.63 | 0.104 | 9.58 | 31 hot variables into SRAM, strip skip (27f5bc2) |
| no per-frame visibility clear | 2.45 | 0.097 | 10.26 | spotvis frame generation instead of a 4 KB memset (963e713) |
| sprite scaler in SRAM | 1.68 | 0.067 | 14.96 | one ScaleShape body, in SRAM (397861b) |
| status bar rows only | 1.68 | 0.067 | 15.01 | flips copy only the dirty rows, word loads (33780ee) |
| wall hits in SRAM | 1.48 | 0.059 | 17.07 | HitVertWall/HitHorizWall/CalcHeight in SRAM, door hits out of line (99c9396) |
| hot scalars in SRAM | 1.46 | 0.058 | 17.21 | 19 statics next to .bss end into SRAM; ScalePost clip skip in one step (784f3a2) |
| demo tic wait off (measurement) | 1.35 | 0.054 | 18.63 | DEMO_NOWAIT: same frames without the 4-tic demo wait (cap 17.5 fps); uncapped from here (39432aa) |
| coarse visibility bitmap | 1.33 | 0.053 | 18.97 | 128 B SRAM bitmap prefilters statics/actors (39432aa) |
| status bar rectangle | 1.30 | 0.051 | 19.43 | flips copy only the dirty rectangle (32a1183) |
| SRAM repick | 1.21 | 0.048 | 20.85 | pushwalls out of AsmRefresh; compose, sprite setup, DoActor in SRAM (9855f9f) |
| wall heights in SRAM | 1.17 | 0.047 | 21.49 | wallheight 160 shorts in SRAM (fcba3bb); real (capped) build 1.44 Mcyc = 17.43 fps |
| wall post pointer loop | 1.15 | 0.046 | 21.95 | ScalePost pointer loop, one taken branch per pixel (25c1062) |

Demo cap: demo playback waits DEMOTICS=4 tics (1/70 s) per frame -> at most 17.5 fps however fast the frame
renders. Steps from "demo tic wait off" on are measured with DEMO_NOWAIT (identical frames, frames_cmp).
Real gameplay (CalcTics) has no such cap. Tools: tools/fn_causes.py (per-function causes),
tools/dhist_variant.sh + tools/dhist_bss.py (PSRAM objects / hot granules).

What-ifs (simulation only): view straight into the shown fb (FBV_DIRECT=1, flickers) 2.84 Mcycles =
0.113 s (8.88 fps). Screen off PSRAM (rvsim -W, ~fb rendering) on the default build 3.98 Mcycles =
0.158 s (6.33 fps). Estimate after step 3: 0.12-0.14 s (7-8 fps), from the feasibility study (report not published).
