# gf180 unused-block oscillation test

With an all-zero configuration, an unused MULADD or RegFile is combinational. Its outputs then reach its own inputs
through the default mux inputs, so the bottom-row blocks form loops that may oscillate (`common/tools/loop_check.py`).
On chip 1 these loops flipped bits in used registers, and registering the unused blocks' outputs
(`common/tools/loop_fasm.py`) removed every error. This test looks at the loops directly: board run 2 shows the
RegFile loop oscillating on silicon.

**Board run 1 (an earlier package, not shipped, 3 loads):** every probe edge count was 0, in both bitstreams, with the clock
stopped and running. The loop model explains this. All-zero is a stable fixed point of the MULADD loop. The RegFile
loop oscillates from zero only if its memory is not zero. In that build nothing moved the loops away from zero: all
their free inputs were constant. That build had no positive control either. This version adds one, plus kicks and a
capture right after configuration.

**Board run 2 (package osc-860a21a9 = this version, chip 1, 20 loads per bitstream).** Counts are loads (start) or
kicks (100 per bitstream) with edges while the clock is stopped and kick is low:

| | free-running after config | self-sustaining after clock kick | after pulse | after square | inject 1 / 7.8 MHz |
|---|---|---|---|---|---|
| `osc_quiet` mul, rf | 0/20, 0/20 | 0/100, 0/100 | 0/100, 0/100 | 0/100, 0/100 | exact |
| `osc` RegFile loop (`rf`) | **20/20**, ~12.0-12.8 M edges/s | **100/100** | **100/100** | **100/100** | OFF (the loop toggles itself) |
| `osc` MULADD loop (`mul`) | 0/20 | 0/100 | 1/100 | 1/100 | exact |

- The control is clean, and the probe path passes 7.8 MHz exactly. At 15.625 MHz it read 0.961x in 3 of 20
  `osc_quiet` loads: that is the pad path's limit, so that rate is reported as info only.
- The unused RegFile's loop oscillates on silicon by itself, from configuration on, at ≥ 12 M edges/s.
- The MULADD loop almost never runs, and this matches the corrected model. On this placement only 3 of its inputs are
  driven by the design:
  - `A1` and `C13`: 4-input ANDs of the window counter, 1 in only 1/16 of the clocks;
  - `A5`: an rf counter bit.

  From the states these inputs reach, the loop settles: model 0 % after the clock kick, with zero-delay passes and
  with an event-driven sim on tt3v30 delays. The MULADD loop runs from far-from-zero states (random state: 91 %), which
  these kicks do not reach. The 60-81 % that this README gave before run 2 came from a model error: it set 7 inputs
  at random.

Package `bitstreams/gf180/osc-*`. Both bitstreams come from one place-and-route run:

| bitstream | unused RegFiles / multipliers | loops through them |
|---|---|---|
| `osc.bit` | left in the default configuration (combinational) | kept on purpose: the loop gate is **bypassed** for this bitstream only (`LOOP=keep` in `build.sh`; `loop_check.py` must FAIL) |
| `osc_quiet.bit` (control) | outputs registered (`loop_fasm.py`: 30 config bits) | none (`loop_check.py` passes) |

`osc_quiet.bit` is `osc.bit`'s routed fasm plus `loop_fasm.py`'s 30 features. Placement, routing, probes, kicks and
pins are identical.

## Design
`tools/osc_fasm.py` patches the routed fasm. The spec is in the `osc-*` recipe of `bitstreams/gf180/build.sh`.
`probe.log` in the build directory lists every path with its model delay. The tool checks that the loops are
unchanged and that the taps reach no input of a used block except the probes.

- **Probe LUTs.** Each probe is the XOR of 3 loop wires and the inject pad:
  - `mul` = X6Y12 MULADD `Q7 Q6 Q5` (LUT X7Y12/E). Loop: 182 wires.
  - `rf` = X4Y12 RegFile `BD3 BD1 BD0` (LUT X5Y12/A). Loop: 49 wires.
- **Inject (positive control).** The RP2040 drives a square wave on GP12. It is XORed into both probes. While the
  loops are still, each probe shows exactly the inject edges. This checks the probe LUT, the pad paths and the
  RP2040 counters in every load.
- **Kick LUTs.** Each is `kick AND rnd[i]`, where `rnd` comes from a 16-bit LFSR that steps once per clk. Each LUT
  drives one free input of the unused block:
  - MULADD X6Y12: `C3 C6 C16 B0 B4`;
  - RegFile X4Y12: `W_en D0 D1 B_ADR2`.

  With kick low these inputs are 0. A kick pulse sets a random subset of them. RegFile writes (`W_en`, `D0`, `D1`)
  need a clock edge. With the clock stopped, only `B_ADR2` acts on the RegFile.
- **Design-driven inputs.** This placement routes some design nets through the blocks' other inputs over default
  muxes. `probe.log` lists them:
  - MULADD `A1`, `C13`: ANDs of 4 window-counter bits (`u.tick` terms), 1 in 1/16 of the clocks;
  - MULADD `A5`: rf high counter bit `u.high[1][1]`.

  The RegFile's other inputs come from its own outputs (loop wires) or from the inject pad / a kick LUT through
  default muxes. While the clock runs, these design inputs kick the MULADD loop (the "clock kick"). With the clock
  stopped and rst_n high they stay constant.
- **Bit check** (`tools/bit_check.py`, run by the build on both bits, result in `bitcheck.log`). It decodes the config
  bits themselves, not the fasm, and checks:
  - each probe LUT's live inputs are exactly the named loop wires plus the inject pad;
  - each probe drives its pads;
  - each kick LUT drives its block input;
  - `osc.bit` has loops through both tapped blocks, and `osc_quiet.bit` has no loop through any unused block.
- **Counters and UART.** For each window of 2^15 clk, `osc_test.sv` counts the synchronised rising edges (`rise`)
  and the clocks high (`high`). One UART frame per window: `A5 | seq | mul rise, high | rf rise, high | 5A`
  (`pico/osc_decode.py`).
- **Size.** All other pads are high-Z. 419 of 480 LCs; nextpnr Fmax 6.16 MHz.

| signal | fabric pad | goes to | use |
|---|---|---|---|
| `kick` | fpga[47] | RP2040 GP8 | kick pulse / square (the Pico's UART1 TX pin; taken back after the UART is set up) |
| `uart_tx` | fpga[46] | RP2040 GP9 (UART1 RX) | counters, baud = clk / 16 |
| `rst_n` | fpga[45] | RP2040 GP10 | counters + LFSR reset (the loops run regardless) |
| `mul_gp` | fpga[44] | RP2040 GP11 (PWM5 B) | edge counter |
| `inject` | fpga[43] | RP2040 GP12 (PIO) | positive control |
| `rf_gp` | fpga[42] | RP2040 GP13 (PWM6 B) | edge counter |
| `mul_la` | fpga[41] | **J13.1** (Bank3) | logic analyser, raw |
| `rf_la` | fpga[39] | **J13.2** (Bank3) | logic analyser, raw |
| `mul_smp` | fpga[37] | **J13.3** (Bank3) | logic analyser, after the synchroniser |
| `rf_smp` | fpga[35] | **J13.4** (Bank3) | logic analyser, after the synchroniser |

**Unplug the LCD from J13.** Wire the LA ground to J13.5 or J13.11. The LA is optional: the RP2040 counts edges on
its own.

## Run
    platform/gf180/osc_test/run.sh          # 20 loads per bitstream, ~2.5 min; MPREMOTE="mpremote connect PORT resume" if needed
    platform/gf180/osc_test/run.sh 5        # fewer loads

`run.sh` streams `../pico/gf180_board.py`, `pico/osc_run.py`, `pico/osc_decode.py` and both bitstreams over USB.
For each bitstream (`osc_quiet.bit` first) and each load, the fabric clock is stopped unless a step says otherwise.
Each load runs these steps:
1. **start.** The edge counters are armed before the bitstream is sent, with pull-downs so that the high-Z pads read
   0. Steps:
   - the count from the end of configuration to clock stop. The clock still runs at the 10 MHz config clock for
     < ~1 ms, so `osc_quiet` may toggle synchronously here;
   - then 0-1, 0-10 and 0-100 ms with the clock stopped. Edges in 0-100 ms = **free-running after config**.
2. **inject** at 1 and 7.8125 MHz (judged), then 15.625 MHz (info: the pad path's limit), 100 ms each. `xN.NNN ok` =
   within 1 % of the inject rate.
3. **5 kick episodes.** After each kick: 1 ms settle, then 100 ms counted with the clock stopped and kick low. Any
   edge = **self-sustaining after the kick: YES**. The kicks:
   - *clock*: rst_n high, 20 ms at 1.01 MHz, then the clock stops. The design-driven inputs and the LFSR move;
   - *pulse*: kick high for 100 µs. The kicked inputs are the LFSR bits frozen at the clock stop, a different subset
     in each episode;
   - *square*: kick at 1 kHz for 100 ms. The edges/s during the square wave are printed as `square-driven`.
4. **clocked**, at 1.01 and 3.91 MHz for 250 ms each: RP2040 edges/s, plus the fabric's rise/s and high share from
   the UART frames, frame count, seq breaks, bad frames and junk bytes.

Summary lines:

    RESULT control osc_quiet.bit: PASS|FAIL (edges with the clock stopped: none|SOME; inject exact: ...)
    RESULT <bit>: free-running after config mul a/N, rf b/N loads; self-sustaining after the kick: clock ..., pulse ...,
      square ... kicks; inject exact ...

### What each method can and cannot show
| method | shows | cannot show |
|---|---|---|
| RP2040 edge counter, clock stopped | **the decisive test**: `osc_quiet` has no combinational loop left, so its probes can only change at a clock edge. Edges with the clock stopped and kick low = a self-sustaining loop | pulses shorter than one RP2040 clock (8 ns) are missed; rates above 62.5 MHz are undercounted |
| inject | the probe LUT, the pad paths and the counter work in this load, up to the highest inject rate that reads exact | while a loop runs, the XOR mixes both signals, and the count is not the inject rate (expected, not a fault) |
| start capture | a loop that oscillates right after configuration and dies within ms | edges while the 10 MHz config clock still runs are not loop proof; counts are mod 65536 |
| logic analyser (LA1010, 100 MHz) | waveform: bursts, duty, irregular or periodic, roughly up to 25 MHz | pulses < 10 ns are missed or aliased, and its frequency reading is wrong above ~50 MHz |
| fabric counters (UART) | the loop reaches used flip-flops. **seq breaks** = the design itself was upset (the fault seen on chip 1) | anything above clk/2. A fast irregular signal reads as ~clk/4 rise/s and ~50 % high: "fast", not a frequency |

All external numbers are lower bounds. In the timing model, the probe reaches the pads through 52..64 ns of routing
muxes, and those muxes plus the pad drivers can swallow short glitches. The 15.625 MHz inject shows whether a ~32 ns
pulse gets through.

## Expected output
`osc_quiet.bit`, every load:
- 0 edges in every clock-stopped window and after every kick;
- inject `ok` at 1 and 7.8125 MHz (15.625 MHz may read a few % low: info only);
- clocked: RP2040 edges/s = fabric rise/s (±1 %), at most clk/2;
- 0 seq breaks.

The summary must be `RESULT control osc_quiet.bit: PASS`. If inject is `OFF` there, the probe path or the counter is
broken: fix that first, because then an `osc.bit` zero means nothing. 15.625 MHz `OFF` (seen in run 2: 0.96x) =
the path drops some ~32 ns pulses: a faster loop would be undercounted.

`osc.bit`. The loop model (ours, not in this repo: on this routed fasm, zero-delay update passes, so it gives no
frequency; an event-driven sim with tt3v30 delays and inertial filtering gives the same shares) predicts the share of
runs in which a loop still runs after the kick:

| kick | MULADD (`mul`) | RegFile (`rf`) |
|---|---|---|
| none (start from all-zero) | 0 % | 0 % if its memory is 0; ~57 % with random memory |
| pulse / square on the 5+4 kick inputs (clock stopped) | ~0-1 % | as its memory: 0 % or ~64 % |
| clock (the real design-driven inputs `A1` `C13` p = 1/16, `A5` p = 1/2; 1..16 steps) | 0 % | 0 % with memory 0; ~61-69 % with random memory |
| random start state, all wires (for reference) | 91 % | 62 % |

- Board run 2 matches this: mul 0/100 after the clock kick and 1/100 after pulse and square; rf in every load and
  after every kick (the model gives ~2/3 for random memory; this chip's RegFile contents apparently leave the loop
  no stable state).
- `rf` depends on the RegFile contents. A reload does not clear its memory (fabric flops are not reset); only the kicked `W_en` writes it.
- `inject` is `ok` only in loads where that loop is still.
- If all `osc.bit` counts stay 0 while the control's inject is `ok`, the loops settle on silicon. That holds unless
  they run faster than the pad path passes.

**Example only:** `sim/pico_mock.py`. The rates and shares are illustrative, not a prediction:

    osc.bit load 2/20
      start: config end until clock stop mul 0 | rf 0; clock stopped 0-1 ms mul 0 | rf 6936, 0-10 ms mul 0 | rf 68136, 0-100 ms mul 0 | rf 680136
      inject  1.000 MHz: mul   1000149 edges/s x1.000 ok | rf   7801169 edges/s x7.801 OFF
      ...
      kick 1: self-sustaining after the kick: clock mul YES | rf YES, pulse mul no | rf YES, square mul no | rf YES | square-driven mul 999/s | rf 6802019/s
      ...
    RESULT control osc_quiet.bit: PASS (edges with the clock stopped: none; inject exact: mul 40/40, rf 40/40)
    RESULT osc.bit: free-running after config mul 0/20, rf 13/20 loads; self-sustaining after the kick: clock mul 70/100, rf 58/100, pulse mul 7/100, rf 67/100, square mul 7/100, rf 55/100 kicks; inject exact mul 40/40, rf 14/40, at 15.625 MHz (info) mul 20/20, rf 7/20

## Tests without a board
    platform/gf180/osc_test/sim/run_tests.sh <outdir>
- `tb_osc_test.sv` (iverilog) runs `osc_test.sv` with a short window:
  - an asynchronous square wave gives the exact rise count, and a constant gives rise 0 and high = window;
  - seq steps by one;
  - the LFSR is at its seed in reset and then varies.
- `pico_mock.py` runs `pico/osc_run.py` against a fake chip, fake RP2040 PWM counters, PIO and UART:
  - it checks every tally of the runner against the fake chip's own log;
  - it also runs the `leak` fault, where `osc_quiet` toggles with the clock stopped: the runner must then print
    control FAIL.

Pins: `syn/gen_pcf.py > syn/osc_test.pcf` (pad map in `../tools/gf180_pads.py`).
