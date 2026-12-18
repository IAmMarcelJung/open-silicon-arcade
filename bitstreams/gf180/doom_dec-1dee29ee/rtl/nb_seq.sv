// nb_seq: the one memory sequencer of the nb SoC: I$ line fills, loads/stores to QSPI flash and
// PSRAM (QPI, byte addressed), periph reads (status nibbles) and periph writes (gf_periph pw_*).
// Protocol timing: SCK = clk/2, steps on ph = 1 cycles (SCK falls at the step edge, outputs
// change there), read nibbles sampled at the end of the ph = 0 cycle (SCK rising), CS/SCK registered. ph only runs
// during a transfer (fixed latency from the request). No held flash burst (worth 0.5 % of Doom clocks).
// One 5-bit down counter per phase, the phase ends at cnt = 0:
//   INIT  SPI frames of 8 bits on sd0, SD3..1 = 1 (WP#/HOLD# inactive; a warm start finds both chips in QPI: they
//         decode EEh/EFh/FEh = no command and stay in QPI). s_irst: one 32-bit phase, cnt 31..0, frame = cnt[4:3]:
//         PSRAM 66h, flash 99h, PSRAM 99h, flash 38h (PSRAM power-up reset, APS6404L sec. 8; flash 99h without 66h
//         = no-op, it only gives the PSRAM its CS-high gap; flash QPI enable), CS swap per frame. Then s_iram:
//         PSRAM 35h (QPI enable), cnt 7..0 = bit index.
//   ADDR  8 nibbles, cnt 7,6 = command (0Bh read / 38h write), 5..0 = address nibble index (core: anib)
//   DUMMY flash 2 / PSRAM 4 SCK
//   DATA  fill 32 nibbles (cnt 31..0: I$ lane/word), load / store 2 x bytes, periph read 8 / write 2 (no CS)
`default_nettype none
module nb_seq (
  input  wire       clk,
  input  wire       rst,
  // requests (level, held until ack): I$ line fill or core data access
  input  wire       fill,
  input  wire       dreq,
  input  wire       wr,          // store
  input  wire       ram,         // PSRAM (else flash)
  input  wire       per,         // periph access (no QSPI)
  input  wire [1:0] size,        // f3[1:0]: 0 byte, 1 half, 2 word
  output wire       ack,         // 1 clk: access done
  output wire [4:0] cnt_o,
  input  wire [3:0] anib,        // address nibble cnt[2:0] (core, combinational)
  input  wire [3:0] wnib,        // store nibble (core, advances at each write qshift)
  output wire       qshift,
  output wire [3:0] qnib,
  // periph (gf_periph)
  input  wire [3:0] status,
  input  wire       spi_busy,
  output wire       pw_stb,
  output wire [7:0] pw_dat,
  // pins
  output reg        cs_rom_n,
  output reg        cs_ram_n,
  output reg        sck,
  input  wire [3:0] sd_i,
  output wire [3:0] sd_o,
  output wire [3:0] sd_oe
);
  localparam [7:0] CMD_QPI_RAM = 8'h35;            // s_iram
  localparam [7:0] CMD_QPI_ROM = 8'h38;            // s_irst frame 0
  localparam [4:0] N_BITS  = 5'd7;              // INIT bits / ADDR nibbles / word nibbles - 1
  localparam [4:0] N_IRST  = 5'd31;             // INIT reset phase: 4 frames x 8 bits - 1
  localparam [4:0] N_FILL  = 5'd31;             // 16 B line = 32 nibbles - 1
  localparam [4:0] N_DROM  = 5'd1;              // flash 2 dummy SCK - 1
  localparam [4:0] N_DRAM  = 5'd3;              // PSRAM 4 wait SCK - 1
  localparam [4:0] N_PWR   = 5'd1;              // periph write: 2 nibbles - 1
  localparam [1:0] SZ_B = 2'd0;
  localparam [15:0] L_DEC    = 16'h9F90;        // LUT4_HA: I2 ? ~(I1 ^ Ci) : I3  (I2 = count down, I3 = load value)
  localparam [15:0] L_CSTART = 16'h0000;

  // one-hot state
  reg s_irst, s_iram, s_idle, s_addr, s_dum, s_data;
  reg ph, endq, pre;
  reg [4:0] cnt;
  assign cnt_o = cnt;
  wire init  = s_irst | s_iram;
  wire req   = fill | dreq;
  wire pwr   = per & wr;
  wire start = s_idle & req & ~(pwr & spi_busy);   // periph write waits for the LCD SPI
  wire se    = ph & endq;                          // last step of a phase
  assign ack = s_data & se;
  wire mem_ack = ack, dmem = dreq & ~per;          // testbench trace probes

  // ---- next phase
  always @(posedge clk) begin
    pre <= rst;
    if (rst) begin
      {s_irst, s_iram, s_idle, s_addr, s_dum, s_data} <= 6'b100000;
    end else begin
      s_irst <= s_irst & ~se;
      s_iram <= (s_irst & se) | (s_iram & ~se);
      s_idle <= (s_iram & se) | ack | (s_idle & ~start);
      s_addr <= (start & ~per) | (s_addr & ~se);
      s_dum  <= (s_addr & se & ~wr) | (s_dum & ~se);
      s_data <= (start & per) | (s_addr & se & wr) | (s_dum & se) | (s_data & ~se);
    end
  end

  // ---- counter: load at the start of each phase, else count down at every step (FF enable)
  wire       ld = start | se;
  wire [4:0] v;
  assign v[0] = 1'b1;
  // DATA length: from s_addr (store) or s_dum (load) = 2 x bytes - 1, fill 31; INIT frames 7
  assign v[1] = s_idle ? ~pwr : s_addr ? (wr ? (size != SZ_B) : ram) : (~s_dum | fill | (size != SZ_B));
  assign v[2] = s_idle ? ~pwr : s_addr ? (wr & size[1]) : (~s_dum | fill | size[1]);
  assign v[4:3] = {2{s_dum & fill}};
  wire [5:0] cy;
  wire [4:0] cnt_d;
  LUT4_HA #(.INIT(L_CSTART), .I0MUX(1'b1)) c_cs (.O(), .Co(cy[0]), .I0(1'b0), .I1(1'b0), .I2(1'b0), .I3(1'b0), .Ci());
  genvar b;
  generate for (b = 0; b < 5; b = b + 1) begin : g_cnt
    LUT4_HA #(.INIT(L_DEC), .I0MUX(1'b1)) l (.O(cnt_d[b]), .Co(cy[b+1]), .I0(1'b0), .I1(cnt[b]), .I2(~ld), .I3(v[b]),
                                             .Ci(cy[b]));
  end endgenerate
  always @(posedge clk)
    if (rst) cnt <= N_IRST;
    else if (ph | ld) cnt <= cnt_d;

  // ---- phase clock, end flag (registered in the ph = 0 cycle, used at the step)
  always @(posedge clk) begin
    ph   <= ~rst & ~pre & ~s_idle & ~ph;
    endq <= ph ? endq : (cnt == 5'd0);
    sck  <= ~rst & ~pre & ~s_idle & ~ph;
  end

  // ---- chip selects: low from the start of a transfer (or after reset for INIT) to its last step.
  // *_y = next value without a start; start (spi_busy path) enters only the last LUT, into D (no FF enable).
  localparam [15:0] L_CS_RAM = 16'hA2AA;        // O = (I1 & ~I2 & I3) ? 0 : I0   (I0 y, I1 start, I2 per, I3 ram)
  localparam [15:0] L_CS_ROM = 16'hAAA2;        // O = (I1 & ~I2 & ~I3) ? 0 : I0
  // INIT: both CS swap at every s_irst frame end (cnt[2:0] = 0 at a step; the last frame (flash) -> s_iram (PSRAM))
  wire tg = s_irst & ph & ~(cnt[2] | cnt[1] | cnt[0]);
  (* keep *) wire ram_y = pre ? 1'b0 : tg ? ~cs_ram_n : ((s_iram & se) | ack) | cs_ram_n;
  (* keep *) wire rom_y = tg ? ~cs_rom_n : ack | cs_rom_n;
  wire cs_ram_d, cs_rom_d;
  (* keep *) LUT4 #(.INIT(L_CS_RAM)) l_csr (.O(cs_ram_d), .I0(ram_y), .I1(start), .I2(per), .I3(ram));
  (* keep *) LUT4 #(.INIT(L_CS_ROM)) l_csf (.O(cs_rom_d), .I0(rom_y), .I1(start), .I2(per), .I3(ram));
  always @(posedge clk) begin
    if (rst) begin
      cs_ram_n <= 1'b1; cs_rom_n <= 1'b1;
    end else begin
      cs_ram_n <= cs_ram_d; cs_rom_n <= cs_rom_d;
    end
  end

  // ---- data
  assign qshift = s_data & (wr ? ph : ~ph);      // write: nibble consumed at the step; read: sampled at SCK rising
  assign qnib   = per ? status : sd_i;
  reg [3:0] pdh;                                 // periph write: high nibble (first strobe)
  always @(posedge clk) if (s_data & ph & pwr & cnt[0]) pdh <= wnib;
  assign pw_stb = ack & pwr;
  assign pw_dat = {pdh, wnib};

  // ---- pins: command / address / store nibbles, INIT bits on sd0
  wire cmdph = s_addr & cnt[2] & cnt[1];         // cnt 7: cmd high nibble, 6: low (read 0Bh, write 38h)
  wire [3:0] kcmd = {~cnt[0], 1'b0, ~(wr ^ cnt[0]), ~(wr ^ cnt[0])};
  wire rbit = cnt[0] ^ cnt[1] ^ ~(cnt[4] & cnt[3]);   // frame 3: 66h, 2/1: 99h (bit i = i[0] ^ i[1], 99h inverted)
  wire frm0 = ~(cnt[4] | cnt[3]);
  wire ibit = s_irst ? (frm0 ? CMD_QPI_ROM[cnt[2:0]] : rbit) : CMD_QPI_RAM[cnt[2:0]];
  wire [3:0] anx = cmdph ? kcmd : anib;
  assign sd_o  = s_addr ? anx : (init ? {3'b111, ibit} : wnib);
  wire drive = s_addr | (s_data & wr);
  assign sd_oe = {4{drive | init}};              // (rst: tPU is long over when the bitstream is loaded)
endmodule
