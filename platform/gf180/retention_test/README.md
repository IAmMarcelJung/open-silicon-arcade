# retention_test: gf180 RegFile / SRAM retention across reconfiguration

Does what a design wrote into the fabric memories survive loading another bitstream? Precondition for keeping data
(textures, tables) in the RegFiles / GF_SRAMs while the fabric is reconfigured (e.g. WARMBOOT between an asset loader
and a renderer). loopsw runs 2..4 on chip 1 showed RegFile X4Y12 contents surviving reloads, except one word changed
after skew2.bit was loaded in between (its unused X4Y12 RegFile: W_en on the default mux N2END3).

Result on chip 1: contents survive reloading the same bitstream, 10 s without clock and the reset pin. Loading any
other bitstream writes into the RegFiles and GF_SRAMs, during the load itself; tying the unused memories' write
enables off does not stop it ([run 1](#board-result-chip-1-run-1-2026-12-08),
[tie-off and load chains](#board-result-tie-off-and-load-chains-chip-1-2026-12-08)). So on gf180 silicon, data in
the fabric memories does not survive a load of a different bitstream. Silicon finding: during configuration every
GF_SRAM is enabled ([below](#silicon-finding-gf_sram-enabled-during-configuration)).

## Bitstreams (`bitstreams/gf180/retention-833074c9/`)

| file | what |
|---|---|
| `retention.bit` | writer / reader: all 12 RegFiles (X4Y1..X4Y12) + all 6 GF_SRAMs (X8Y2..X8Y12), UART commands |
| `blank.bit` | no design: config all zero except the 48 pad T muxes (high-Z). Every other mux on its default |

`retention.bit`: 423/480 LC, nextpnr 7.74 MHz; model with the clock ripple 7.61 MHz, hold >= 11.5 ns. The GF_SRAM has
no timing arcs in the model, so the runner uses 3.125 MHz (125 MHz / 40).

## Pins

| signal | pad | RP2040 |
|---|---|---|
| `rx` (UART in, 8N1, baud = fabric clk / 16) | fpga[47] X0Y1/A | GP8 = UART1 TX |
| `uart_tx` | fpga[46] X0Y1/B | GP9 = UART1 RX |
| `rst_n` (low = reset; also gates every write enable) | fpga[45] X0Y1/C | GP10 |

All other pads high-Z.

## Design (`rtl/retention.sv`)

- 12 units of 8-bit words: units 0..5 = RegFile pairs (32 words; low nibble X4Y(2u+1), high nibble X4Y(2u+2), both
  written in the same clk), units 6..11 = GF_SRAM X8Y2, X8Y4 .. X8Y12 (512 bytes). RegFiles read through port A
  (async); port B gets the same address so no default-mux loop is left (BD unused: rf_test covers port B).
- Pattern: 16-bit Galois LFSR (taps 0xB400), init `{seed, ~seed}`, one step per word: word = `lfsr[7:0]`
  (`pico/ret_map.py pattern()`). Every memory and address gets its own value; a fresh seed per scenario.
- Commands: `57 seed ~seed` = write everything (8 clk per word, ~27k clk), then a frame; `52 AD` = frame only. Wrong
  keys and commands while busy are dropped. Nothing is written without a command.
- Write enables (RegFile W_en, SRAM GWEN / CEN) are ANDed with the `rst_n` pad: the Pico holds GP10 low while
  `retention.bit` loads, so random flops after a load cannot write.
- Frame (3272 bytes, ~0.1 s at 3.125 MHz): `A5 | 01 | seq | wcnt<<4 | after_write | seed | 192 RegFile bytes |
  3072 SRAM bytes | crc lo | crc hi | 5A`; CRC-16 (reflected 0x8408, init FFFF) over A5 .. the last data byte.

## Running it (board)

Copy `pico/ret_map.py`, `pico/ret_decode.py`, `pico/ret_run.py`, `platform/gf180/pico/gf180_board.py` to the Pico;
`retention.bit`, `blank.bit` and the other designs (`skew2-0c016a66/skew2.bit`, `lcd_test-68c488a2/lcd_test.bit`) to
`bitstreams/`. Then (~20 s):

```python
import ret_run
ret_run.run()          # or run(foreign=(), stops=(1,)) for a short run
```

Scenarios, each with a fresh seed written first (write checked bit-exact):

| scenario | between write and read |
|---|---|
| `control_read` / `control_idle` / `control_rst` | nothing / 1 s idle, clock running / rst_n pulse (write gate) |
| `reload` | `retention.bit` loaded again (GP10 held low) |
| `blank` | `blank.bit` loaded, 1 s at 3.125 MHz, then `retention.bit` |
| `skew2`, `lcd_test` | that design loaded and running 1 s (its own pins held), then `retention.bit` |
| `stop1`, `stop10` | fabric clock stopped 1 s / 10 s |

`board.load` runs the chip at 10 MHz during every configuration (the config receiver needs it), so the old design and
the partly written config are clocked while frames arrive: a reload covers that too.

Per scenario the runner prints `UNCHANGED` / `CHANGED`, words changed per memory (RegFile nibbles, SRAM bytes) and
bits 0->1 / 1->0; on a change the full image (`img <scenario> <seed> <hex>`). The first read (`img powerup`) shows what
the chip held before. Save the output to a log, then on the host:

```sh
python3 tools/ret_read.py <log> [--json out.json]
```

Per scenario and memory: words changed and their addresses, data bits changed per position (a D pin), address bits
constant over the changed words (a W_ADR / A pin), Hamming histogram, most common new values, words that hold an
earlier pattern (stale seed or powerup image). Verdict: `write` (one value in >= 4 words, or a stale pattern), `flip`
(single-bit changes only), `multi`.

## Reading the results

| result | meaning |
|---|---|
| `reload` UNCHANGED | contents survive reconfiguration with the same bitstream |
| `blank` changed, RegFiles only | a default-mux W_en writes (e.g. X4Y12 W_en = N2END3) |
| `skew2` / `lcd_test` changed in memories the design does not use | unused blocks written by the foreign design's routing (compare with the blank fabric's default-mux fan-out into RegFile W_en / D / W_ADR pins) |
| `stop*` flips | decay without clock (SRAM / latch retention) |
| `control_*` changed | the test itself is wrong (write gate, read path) |

`blank` / foreign designs do write (board result below), and the tie-off (`common/tools/tie_fasm.py`) does not help.

## Board result (chip 1, run 1, 2026-12-08)

`ret_run.run()` with the package above: every write bit-exact, no CRC error.

| scenario | words changed | RegFile nibbles | SRAM bytes | bits 0->1 / 1->0 |
|---|---|---|---|---|
| `control_read` / `control_idle` / `control_rst` | 0 | - | - | - |
| `reload` | 0 | - | - | - |
| `blank` | 76 | 46 in 10 of 12 | 30 in 6 of 6 | 31 / 154 |
| `skew2` | 626 | 222 in 12 of 12 | 404 in 6 of 6 | 483 / 1410 |
| `lcd_test` | 121 | 96 in 11 of 12 | 25 in 6 of 6 | 91 / 201 |
| `stop1` / `stop10` | 0 | - | - | - |

- The contents survive reconfiguration (`reload`), 10 s without clock and the reset pin: no decay, the read path and
  the write gate are right.
- Every other configuration writes the memories it does not use, even the all-zero `blank.bit`. These are writes, not
  decay: the addresses are few and mostly have few 1 bits (word 0 in all 6 SRAMs and in most RegFiles, then 4, 32, 36,
  64, 128 ..), and the new values are mostly 0 (1->0 dominates). Unused W_en / CEN / GWEN, address and data pins sit
  on their default mux inputs: mostly 0, a few toggle.
- In `blank`, X4Y11 got word 0 = 0 and word 4 = 4: its W_ADR2 and D2 carry the same signal (the default-mux fan-out of
  X4Y12 BD2 into X4Y11 W_en / D2 / W_ADR2), with all other address and data bits 0. X4Y8 (W_en from the same fan-out)
  changed words 0, 1, 4, 5, 9.
- `ret_read.py` calls many of these `multi` (data varies with the toggling D pins); with `stop*` at 0 they are writes
  too.
- `lcd_test.bit` has no logic (0 LC, wires only) and its pins are held, yet it wrote 121 words. The follow-up runs
  (next section) show that the load itself writes, not the running design.

## Board result: tie-off and load chains (chip 1, 2026-12-08)

Tie run (`tieoff-e3d3dfb3`, call in the tie-off section): controls and `reload` UNCHANGED; `blank_tied` 47 words,
`lcd_test` (untied) 62, `lcd_test_tied` 74, in RegFiles and in all 6 SRAMs, same signature as run 1 (word 0 / value 0,
low addresses).

Load chains (`pico/ret_chain.py`): retention.bit writes a seed, the listed bitstreams are loaded one after the other
(each running 1 s at 3.125 MHz unless noted), retention.bit reads back. T / B = `lcd_test_tied` / `blank_tied`
(identical 36 ties), L / U = `lcd_test` / `blank`.

| chain | words changed |
|---|---|
| `t1` [T] | 31 |
| `t5` [T, B, T, B, T] | 99 |
| `u1` [L] | 72 |
| `u5` [L, U, L, U, L] | 142 |
| `t1_dwell0` [T], 0 s | 89 |
| `t1_dwell10s` [T], 10 s | 87 |

- The time spent in the other design does not matter (0 s and 10 s alike): the writes happen during the loads.
- One load into a tied design and back changes 31 .. 89 words (4 runs), no fewer than an untied one (62, 72, 121):
  the ties buy nothing.
- More loads, more words (`t5`, `u5`). Whether a load between two tied bitstreams writes as well is not settled: `t5`
  99 lies just above the single-load spread (one run).
- Only reloading the identical bitstream keeps every word: then no config bit changes during the load.
- Not tried: a partial reconfiguration (`pr_test`) whose frames leave the memories' write-control tiles untouched.

Why: the fabric, the SRAM clock and the configuration logic share the chip clock (`chip_core.sv`: `clk` drives
`fabric_config`, the SPI receiver and `fabric_wrapper` UserCLK; `CLK_SRAM = UserCLK`). So the fabric is clocked while
the frames arrive, and the clock cannot be stopped during a load. RegFile W_en is not gated during configuration, and
the GF_SRAM is even forced enabled during it (next section). Write enables, addresses and data glitch through partial
configurations and write mostly address 0 / value 0.

### Silicon finding: GF_SRAM enabled during configuration

`ip/tile_library/primitives/GF_SRAM_512x8/GF_SRAM_512x8.v` (gf180mcu-fabulous-fpga, tapeout source):
`assign CEN_SRAM = CEN && CONFIGURED_top;`. CEN is active low, so while `CONFIGURED_top` = 0 the SRAM is enabled
whatever the fabric drives. Probably meant: `CEN || !CONFIGURED_top`, disabled during configuration. `fabric_config.sv`
clears `configured_o` at the bitstream start and sets it at desync, so this holds for the whole load, partial
reconfiguration included. Any GWEN low on a clock edge during the load then writes. RegFile W_en has no such gate.
Upstream mole99/gf180mcu-fabulous-fpga main 97da81d (tag 1.0.0, the tapeout), branch fix-antenna b9b8463 and PR #1
00c3ad2 all have the same line (`GF_SRAM_512x8.v:49`): no fixed revision. The PDK model
`gf180mcu_fd_ip_sram__sram512x8m8wm1.v` confirms CEN active low (write when CEN falls with !CEN & !GWEN & !(&WEN)).

## Tie-off tool (`common/tools/tie_fasm.py`, `TIE=1` only)

Blocks the write enables of the GF_SRAMs / RegFiles a design leaves free, on the routed fasm. On chip 1 it does not
stop the writes (they happen during the load, above), so build.sh does not run it by default: only recipes that set
`TIE=1`, the board check `tieoff-*` and `doom_dec_tied-*` (no run-time writes into Doom's free RegFiles). Also kept
for a fabric without the configuration-time problem. Gate `tie_check.py`:

- free GF_SRAM: CEN = GWEN = VCC0 (in-tile mux inputs, 4 bits each).
- free RegFile: W_en has no constant input (X4 tiles have no GND / VCC). It is routed from a constant-0 wire that no
  design net uses, over free wires. Constants are propagated as in `loop_check.py`; e.g. a free LC is all-zero config,
  and the cell (`LUT4c_frame_config_dffesr`: `O = c_out_mux ? flop : LUT_out`) then outputs LUT INIT 0 = 0. Not
  re-selected: wires of design nets, muxes the fasm already sets, and wires a used cell reads over default muxes.
- No netlist cells, placement and design routing unchanged (timing too). The gate proves the free-block pins constant
  and the design routing unchanged. `sim/tie_selftest.py <work dir>` makes the gate fail on purpose: untied, one tie
  removed, a design mux moved, a used cell's default chain moved.
- Dry run on pinned builds: Doom (`doom_dec-1dee29ee`: 3 free RegFiles X4Y1, X4Y2, X4Y12, 6 free LCs) ties with 12
  features (= `doom_dec_tied-3a6762a3`), flash_loader 36 features, rf_* 12.
- Not covered: memories a design uses read-only (its RTL must hold W_en low, CEN / GWEN high). Greyhound has the
  same RegFile W_en mux (8 inputs, default N2END3, no constant); its flow is unchanged.

Board check, package `bitstreams/gf180/tieoff-e3d3dfb3/`:

| file | what |
|---|---|
| `lcd_test_tied.bit` | the pinned `lcd_test.bit` (same placement and routing, rebuilt exactly before the ties) + 36 ties |
| `blank_tied.bit` | `retention-833074c9/blank.bit` (rebuilt exactly) + the same 36 ties; loops still not registered |

Copy both to the Pico's `bitstreams/` next to the retention files and `lcd_test.bit`, then (~15 s):

```python
import ret_run
ret_run.run(foreign=(ret_run.FOREIGN[1], ("lcd_test_tied", "bitstreams/lcd_test_tied.bit", ret_run.FOREIGN[1][2])),
            blank="bitstreams/blank_tied.bit", stops=())
```

The tied ones were expected UNCHANGED if the running design wrote. They changed as much as the untied ones (result
above). The load chains: `import ret_chain; ret_chain.run()` (`pico/ret_chain.py`, same files + `blank.bit`, ~1 min).

## Build and gates (host)

```sh
sim/run_tests.sh <outdir>   # pins current, MicroPython heap 96K, RTL tb + check.py, pico_mock.py x 6 faults + chain
nix develop .#gf180 -c bitstreams/gf180/build.sh retention-833074c9   # rebuild + byte check (repo root)
OUT=<dir> nix develop .#gf180 -c bitstreams/gf180/build.sh tieoff-e3d3dfb3  # tie package (+ untied = pinned checks)
python3 platform/gf180/retention_test/sim/tie_selftest.py <dir>/tieoff-e3d3dfb3   # tie gate must fail on broken fasms
```

`sim/tb_retention.sv`: random memory contents, reset with flops at x (no write may happen), wrong keys and a read
during a write dropped, rst_n pulse keeps the contents, two seeds; `sim/check.py` checks every frame (CRC, header,
data = memory image or pattern). `sim/pico_mock.py <dir> <fault>` runs `ret_run.run()` against a fake chip and
`tools/ret_read.py` on its log: none, blank (X4Y12 words written), foreign (skew2 one word, lcd_test SRAM range
zeroed), decay (SRAM bit flips with the clock stopped), crc (corrupted frame), nowrite (dead writes); `chain` runs
`pico/ret_chain.py` instead (every chain UNCHANGED).
