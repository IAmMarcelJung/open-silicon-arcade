# How this was made

This repository is also an experiment in how far AI coding agents can take a hardware and software project from
simulation to silicon. The chip adaptations (platform layers, fabric RTL, the gf180 soft-core SoC), the bare-metal
Wolf3D port, the performance work and the tooling were written by AI coding agents
([Claude Code](https://claude.com/claude-code)). A human set the goals, made the decisions and handled the hardware.
No human reviewed the code itself: it was checked by the gates below and by agent reviews.

Human work that this builds on: the game engines (id Software's Doom and Wolfenstein 3D releases, Sylvain Munaut's
doom_riscv, the Wolf4SDL authors), the chips, their firmware and their bring-up tools (credited in the
[README](../README.md#thanks) and [`NOTICE`](../NOTICE)). In the engine forks
([`engines/doom_riscv`](../engines/doom_riscv), [`engines/wolf4sdl`](../engines/wolf4sdl)) the upstream history is
unchanged and the agents' changes are separate commits on top, so their history shows exactly which part is which.
What was built and measured, step by step: [HISTORY.md](HISTORY.md).

## Roles
- **Human:** chose what to build and what to drop, decided on every merge and the release, wired and powered the boards,
  and pushed. Agents never push.
- **Agents:** several worked in parallel, each on one topic in its own git worktree and branch (a memory system, a
  cache, a display path, a game). One agent coordinated them: it reviewed their results, merged them and kept the
  shared state up to date. Long builds and simulations ran unattended and reported back when done.

## Gates before silicon
Nothing went to a board without passing the same checks every time:
- **Emulator:** rvsim runs the full firmware against the SoC's RTL bus timing. On Greyhound it predicts silicon frame
  times within about 2 % (Doom default image: 0.282 s/frame = 3.54 fps emulated, 0.2873 s/frame = 3.48 fps on
  silicon).
- **Reference images:** every change to shared code must reproduce the reference images byte for byte or explain the
  difference (`platform/greyhound/doom/tools/ref_images.sh`, `platform/greyhound/tools/ref_combos.sh`).
- **Bitstreams:** every shipped bitstream is a package with its RTL and is rebuilt byte for byte from it
  (`bitstreams/*/build.sh`, `tools/check_bitstreams.sh`). The fabric flow also checks the routed design for loops
  through unused blocks and for pads that are not high-Z.
- **RTL simulation:** Greyhound fabric designs ran in full-chip RTL simulations of the SoC before their first board
  run.

## Board bench
The agents operated the boards themselves through a small bench ([BOARD.md](BOARD.md)):
- an RP2040 per board that flashes images and bitstreams and starts the SoC,
- a USB relay that power-cycles the SoC hands-free,
- a webcam pointed at the screen, checked within seconds of every boot,
- a logic analyser on a once-per-frame strobe pin for exact frame times,
- a USB SNES pad through a second RP2040 ([pad_bridge](../platform/greyhound/pad_bridge/README.md)).

## What worked
- Measuring instead of estimating. The first emulator charged a fitted cost per PSRAM access and ran 2.6x slow. Rebuilt
  on the RTL timing, it turned into a tool that ranked optimisations correctly before they reached silicon.
- Small steps with one measurement each: Doom on Greyhound went from 0.47-0.50 fps to 3.86 fps on silicon, one logged
  step at a time ([perf/PERF.md](../platform/greyhound/doom/perf/PERF.md)).
- Board tests next to every model. They found the hardware issues: loops through unused fabric blocks, unused IOs
  that drive their pads, a loader that toggled chip select per word.

## What did not
- Timing models without silicon data were optimistic. nextpnr without a timing model promised ~20 % too much on
  Greyhound, and the first gf180 model planned a clock that failed on the chip. Rule since then: a model must be
  pessimistic, and only silicon decides.
- Agents report confidently, right or wrong. Claims were only trusted after a second check against logs, git or the
  board. Agent reviews and a release audit still found stale and wrong statements in the docs.
- The process notes of parallel agents are not readable for outsiders. The development history was squashed for
  publication and summarised in [HISTORY.md](HISTORY.md).
