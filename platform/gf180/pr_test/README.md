# pr_test: gf180 partial reconfiguration test

Does the gf180 chip take a configuration packet with only some frames while the fabric design keeps running?
Fabric-only design (no CPU) that reports over UART to the board RP2040, two variants that differ only in 8 LUT
INITs, and partial packets between them. Passive SPI mode (fpga_mode = 1), the Pico sends everything.

## What the chip RTL does during a load (chip_core.sv, fabric_config.sv, fabric_spi_receiver.sv)

- Receiver: shifts MOSI on SCK falling edges (SCK, CS, MOSI synchronised to the chip clock) while CS is low; every
  32 bits = one word. Its bit counter is reset **only by chip reset**, not by CS high: a transfer that is not whole
  words misaligns every later word until the next chip reset (`sim/cfg_check.py` case `byte`). CS high between
  packets is fine as long as each packet is whole words.
- Config FSM: ignores words until the sync word `FAB0FAB1`; then per frame one header word (`column << 27 | frame
  mask`, bits 19:0 are a one-hot MASK: several bits = same data into several frames) and 14 row words; bit 20 set =
  desync. A frame is written once its 14th row arrives: one clock of frame strobe, all 14 rows of that column at
  once, data stable. Frames not in the packet are not touched.
- `busy` (= `fpga_busy` pin and the WARMBOOT tile's RESET output) is high from the sync word to desync.
- `configured` drops at the sync word and rises at desync. While it is low: **every fabric output pad is high-Z**
  (chip_core gates fpga_oe) and the GF SRAM macros are disabled (CEN). Chip reset (rst_n) also clears it, and it stays
  low until the next desync.
- Not affected: the fabric clock (no gating), fabric flip-flops (no reset from the config path), RegFiles, inputs.
  So a design keeps running during a load but cannot drive pins until desync.
- Busy time = (packet words after the sync word) x 32 x chip clocks per SPI bit.

## Design (`rtl/`)

`pr_test_top` (pins = `rf_test/syn/rf_test.pcf`: `rst_n` fpga[45] = GP10, `uart_tx` fpga[46] = GP9, other pads
high-Z) + WARMBOOT (only its RESET output = config busy). Every 16384 clk one frame (8N1, baud = clk / 16), 14 bytes:
`A5 | seq[23:0] | cyc[31:0] | tab | bcnt[23:0] | nload | 5A` (`pico/pr_decode.py`).

| field | meaning | check |
|---|---|---|
| `seq`, `cyc` | frame number, clock count (keeper counters) | `cyc == seq << 14`; seq consecutive; gap across a load fits the wall time (no restart) |
| `tab` | outputs of the 8 swappable LUT4 (input = seq[3:0]) | per bit: variant A or B (B = ~A) -> LUT mask |
| `bcnt` | clocks with config busy high | grew by the packet's busy time -> design ran during the load |
| `nload` | rising edges of config busy | +1 per packet |

The 8 LUTs are placed in 4 columns (`pr_decode.COL_LUTS`, checked by `sim/lut_map.py` at build time):
X1 = bits 1,2 (0x06), X2 = bits 4,5 (0x30), X3 = bit 0 (0x01), X5 = bits 3,6,7 (0xC8). The rewritten frames also
hold keeper / UART logic of the same columns, rewritten with unchanged values.

## Packages and packets (`bitstreams/gf180/`)

| file | package | what |
|---|---|---|
| `pr_a.bit` | `pr_a-5ec55947` | full bitstream, variant A (md5 bf0502e8) |
| `pr_b.bit` | `pr_b-7e34ee86` | full bitstream, variant B (md5 011ba956) |
| `pr_a2b.bin` | `pr_b-7e34ee86` | 10 frames (X1 f15,18; X2 f17-19; X3 f15; X5 f15,16,18,19), content B: mask -> ff (156 words) |
| `pr_b2a.bin` | `pr_b-7e34ee86` | the same frames, content A: mask -> 00 |
| `pr_c3_b.bin` | `pr_b-7e34ee86` | column X3 only (1 frame), content B: mask bit 01 (21 words) |
| `pr_empty.bin` | `pr_b-7e34ee86` | sync + desync only (6 words) |

A packet = the full bitstream's 5 header words (first byte 0x00: the board's config flash on the same wires sees a
NOP) + frames + desync. `tools/bit_partial.py diff BASE.bit NEW.bit OUT.bin [--cols ..]` makes one from any two
gf180 bitstreams, `empty OUT.bin` the empty one, `show FILE` lists the frames. `build.sh pr_b-7e34ee86` regenerates
the packets from the pinned `pr_a.bit` and checks them against `SHA256SUMS`.

## Running it (board)

Copy to the Pico: `pico/{pr_decode,pr_run}.py`, `platform/gf180/pico/gf180_board.py`; `pr_a.bit` and the four
`.bin` to `:bitstreams/`. Then

    import pr_run; pr_run.run()

It loads `pr_a.bit` (design in reset), runs it at 125 MHz / 32 = 3.91 MHz (nextpnr 6.59 MHz), reads 500 ms of
frames, then per step sends the packets with `gf180_board.load_partial` (one CS-low transfer each, no chip reset,
clock unchanged, SPI = clk / 10) and reads 500 ms again:

| step | expected mask |
|---|---|
| `pr_c3_b` | 01 |
| `pr_a2b` | ff |
| `pr_b2a` | 00 |
| `pr_empty` | 00 |
| `pr_c3_b` + `pr_a2b` + `pr_b2a` back to back | 00 (nload +3) |
| `pr_c3_b` | 01 |
| config flash JEDEC ID (chip held in reset), release, `pr_empty` | 01, design did not restart |

Expected output (host mock, `sim/pico_mock.py`):

    pr_a.bit loaded, design clock 3.906 MHz
    start: 120 frames, mask 00, OK
    pr_c3_b.bin -> mask 01: 119 frames, 0 junk B, load 2 ms, gap 1 frames, busy 5120 clk (~5120): OK
    pr_a2b.bin -> mask ff: 120 frames, 0 junk B, load 13 ms, gap 4 frames, busy 48320 clk (~48320): OK
    pr_b2a.bin -> mask 00: 119 frames, 0 junk B, load 13 ms, gap 4 frames, busy 48320 clk (~48320): OK
    pr_empty.bin -> mask 00: 119 frames, 0 junk B, load 1 ms, gap 1 frames, busy 320 clk (~320): OK
    pr_c3_b.bin+pr_a2b.bin+pr_b2a.bin -> mask 00: 119 frames, 0 junk B, load 28 ms, gap 7 frames, busy 101760 clk (~101760): OK
    pr_c3_b.bin -> mask 01: 119 frames, 0 junk B, load 2 ms, gap 2 frames, busy 5120 clk (~5120): OK
    config flash JEDEC id: ef4016
    chip reset (JEDEC read) + empty packet -> mask 01: 119 frames: OK
    RESULT: PASS

On the board expect some junk bytes per load (the UART pad goes high-Z mid-frame; GP9 has its pull-up on) and
fewer frames per window if MicroPython parses slower than 238 frames/s (the UART buffer holds the rest).
A failing line names the check: `LUT mask` (frames not written / wrong frames), `keeper` or `seq gap` (flops lost
state or restarted), `busy` (design not clocked during the load), `nload` / `no frame with a new packet count`
(packet not taken: check the receiver alignment, i.e. reset the chip and start again).

## Host checks (no board)

    sim/run_sim.sh <outdir>                          # RTL (A and B) -> UART stream decodes with pr_decode.py
    sim/cfg_check.py <chip ip dir> <pkg dir> <out>   # chip receiver + config FSM RTL (iverilog) on the packet sequence
    sim/pico_mock.py <pkg dir> [restart|flip|ignore|noapply]   # pr_run.py against a fake chip; faults must FAIL
`<chip ip dir>` = `ip/` of the chip repo mole99/gf180mcu-fabulous-fpga (fabric_config/); `<pkg dir>` holds `pr_a.bit`, `pr_b.bit` and the packets.
`cfg_check.py` sequences: `main` (the board sequence: every latch equals the emulator after every transfer), `word`
(a stray 0x00 word between packets: harmless), `byte` (a stray byte: the next packet is ignored, as the RTL says).

## Upstream tools (evaluated, not used)

- FPGA-Research/FABulousPartialReconfigurationTool (a2fb48e): splits pips / BELs per region (`regions.csv`: region
  grid, shared BELs with an authority region, transit paths, interchangeable regions), runs yosys + nextpnr per region,
  relocates by shifting the tile coordinates of FASM lines, merges into one full bitstream and writes the frames that
  differ from the last loaded state (same idea as `tools/bit_partial.py diff`); upload over the MPW2 FABulous_board
  UART. Not usable here without changes: it only swaps `bel.txt` / `bel.v2.txt`, while our nextpnr reads `bel.v3.txt`
  (placement would not be confined to the region); its frame size is (fabric rows - 1) words = 13, ours is 15
  (header + 14 rows incl. the terminal rows) so the frame diff misaligns; the relocation anchor is picked by string
  sort (`X1Y10` < `X1Y2`); no bounds check on shifted lines; loader = UART board. Region frames always span the
  whole column height, as here.
- FPGA-Research/byteman: Xilinx 7-series / UltraScale(+) only, no FABulous support.
