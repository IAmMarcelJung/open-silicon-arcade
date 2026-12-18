// nb_icache: 2 KB direct-mapped I-cache for nb_core, 16 B lines, IR = data SRAM outputs.
// 4 GF_SRAM_512x8 byte lanes + 1 GF_SRAM tag store ({valid, PC[17:11]}). pcr = ~PC[XW+1:2] is THE program counter,
// stored inverted: +1 word = pcr + all-ones on the carry chain (Co = Ci | q with I2 = inc), so no carry ever fires when
// not incrementing. Jump target: shift-in from the top, one PC nibble per pc_sh (nibbles 0..NSH-1 in order: pcr >> 4,
// top nibble = ~pc_nxt); XW = 4 NSH - 2 so the 2-bit offset of PC[3:2] works out after NSH shifts. All pcr FFs share
// one enable (nextpnr packs FF + LUT4_HA only if a tile's FFs share EN; per-nibble enables cost 10 LC).
// One LUT4_HA per bit below PCR_W; the bits above (PC >= 2^(11+TAG_W), always 0) only shift.
// While shifting, original nibble c sits at pcr[5:2] for c = 1..NSH-1 (core: pcn index remap during jump passes).
// SRAM indices and tags use the inverted bits consistently.
// Reset: sweep invalidating all tags (pcr counts), then the first lookup at PC 0 starts by itself.
// Line fill: `fill_req` to nb_seq (line address from the core), 32 nibbles at its strobes, cnt = 31 - strobe
// (word = ~cnt[4:3] -> SRAM word index cnt[4:3], same inversion as pcr), tag written at the ack.
// Handshake: `req` (1 clk, SRAM read at its edge) -> C_CHK registers the tag hit -> C_CHK2 `ir_ok` on a hit (else
// fill, re-read, ir_ok). The extra clk gives every path from SRAM Q (IR, tag) two clks: the fabric model does not time
// SRAM Q, and on chip 1 the single-cycle IR -> decode -> n / sEX loads at the fetch edge limited the clock.
// IR valid on `q` until the next req. Code must lie below 2^(11+TAG_W) bytes (256 KB).
`default_nettype none
`ifndef NIB_TAG_W
`define NIB_TAG_W 7
`endif
module nb_icache (
  input  wire        clk,
  input  wire        rst,
  input  wire        req,            // read the instruction at pcr (pcr final in this cycle)
  output wire        ir_ok,          // q = instruction at pcr (registered hit, 2 clks after the read)
  output wire [31:0] q,
  input  wire        inc,            // pcr += 1 word (FF enable only)
  input  wire        jsh,            // static per instruction: jump pass (carry-chain LUTs select the shift source)
  input  wire        pc_sh,          // jump target: shift in the next PC nibble (pc_nxt), nibbles 0..NSH-1
  input  wire [3:0]  pc_nxt,
  output wire        fill_req,
  input  wire [4:0]  scnt,           // nb_seq counter (DATA: 31 - strobe)
  input  wire        ack,
  input  wire        qshift,
  input  wire [3:0]  qnib,
  output wire [4*((`NIB_TAG_W+14)/4)-3:0] pcr_o  // PC[XW+1:2]
);
  localparam TAG_W = `NIB_TAG_W;               // PC[10+TAG_W:11]; > 7 only in sim (behavioural tag store)
  localparam PCR_W = 9 + TAG_W;                // PC[10+TAG_W:2]: counting bits
  localparam NSH   = (PCR_W + 2 + 3) / 4;      // jump target nibbles shifted in
  localparam XW    = 4 * NSH - 2;              // pcr width = PC[XW+1:2]
  localparam IDX_LO = 2, IDX_HI = 8;           // pcr[8:2] = PC[10:4] = line index
  localparam PC_LSB = 2;                       // pcr bit k = PC[k + PC_LSB]
  localparam [15:0] L_PC = 16'h9F90;           // LUT4_HA: I2 ? ~(I1 ^ Ci) : I3    (I1 = ~pc, I2 = inc, I3 = pcr[k+4])
  localparam [15:0] L_PCT = 16'h909F;          // LUT4_HA: I2 ? ~(I1 ^ Ci) : ~I3   (top nibble: I3 = nxt)
  localparam [15:0] L_CSTART = 16'h0000;       // carry start: Co = I1 & I2
  localparam NGRP = (PCR_W + PC_LSB + 3) / 4;  // PC nibble groups in pcr
  localparam [2:0] C_INIT = 3'd0, C_IDLE = 3'd1, C_RD = 3'd2, C_CHK = 3'd3, C_FILL = 3'd4, C_CHK2 = 3'd5;
  reg  [2:0] cs;
  reg  [XW-1:0] pcr;
  wire [TAG_W:0] tq;                           // {valid, tag}
  wire init = (cs == C_INIT);
  wire rd   = (cs == C_RD) | ((cs == C_IDLE) & req);
  wire fill = (cs == C_FILL);
  assign fill_req = fill;
  assign pcr_o = ~pcr;
  wire hit = tq[TAG_W] & (tq[TAG_W-1:0] == pcr[PCR_W-1:PCR_W-TAG_W]);
  reg  hit_r;                                   // tag hit, registered in C_CHK (tag Q -> compare -> FF)
  always @(posedge clk) hit_r <= hit;
  assign ir_ok = (cs == C_CHK2) & hit_r;

  // ---- pcr (inverted PC): +1 on the carry chain or shift-in of a jump target nibble; counts during the reset sweep
  wire [PCR_W:0] cy;
  wire [XW-1:0] pcr_d;
  wire [XW+3:0] shs = {~pc_nxt, pcr};           // shift source: pcr[k] <- shs[k+4]
  // chain LUT select I2 from static decode (count unless in a jump pass), not from the 1-clk inc pulse: the inc ->
  // pcr path then only reaches the shared FF enable (timing). Invariant: a pc_sh step is never the last
  // step of a jump pass (nibbles NSH..7 follow), so jsh (pass2, IR) is stable at every pc_sh / inc / init edge.
  wire cnt_i2 = init | ~jsh;
  reg  sweep_end;                               // PC[10:2] all ones seen (registered: one extra count, harmless)
  always @(posedge clk) sweep_end <= init & ~|pcr[IDX_HI:0];
  wire srst = rst | (init & sweep_end);         // PC = 0
  LUT4_HA #(.INIT(L_CSTART), .I0MUX(1'b1)) c_start (.O(), .Co(cy[0]), .I0(1'b0), .I1(1'b0), .I2(1'b0), .I3(1'b0), .Ci());
  genvar k;
  wire en = inc | init | srst | pc_sh;              // FF enable gates the sync set; one enable for all bits
  generate for (k = 0; k < XW; k = k + 1) begin : g_pcr
    if (k < PCR_W) begin : g_c
      LUT4_HA #(.INIT(k + 4 < XW ? L_PC : L_PCT), .I0MUX(1'b1)) l (.O(pcr_d[k]), .Co(cy[k+1]),
        .I0(1'b0), .I1(pcr[k]), .I2(cnt_i2), .I3(k + 4 < XW ? pcr[k+4] : pc_nxt[k+4-XW]), .Ci(cy[k]));
    end else begin : g_s                        // shift only: hold while counting (else garbage in PC[XW+1:PCR_W+2],
      assign pcr_d[k] = cnt_i2 ? pcr[k] : shs[k+4];   // which the jump-pass reads of nibble NSH-1 see)
    end
    always @(posedge clk) if (en) pcr[k] <= srst ? 1'b1 : pcr_d[k];
  end endgenerate

  // ---- SRAMs
  wire [8:0] da = fill ? {pcr[IDX_HI:IDX_LO], scnt[4:3]} : pcr[8:0];   // word index inverted like pcr
  wire [8:0] ta = {2'b00, pcr[IDX_HI:IDX_LO]};
  wire tag_we = init | (fill & ack);
  wire [TAG_W:0] td = {~init, pcr[PCR_W-1:PCR_W-TAG_W]};   // the sweep only clears the valid bit
  wire [7:0] wen = {{4{~scnt[0]}}, {4{scnt[0]}}};      // active low: high nibble first (scnt[0] = 1)
  genvar g;
  generate for (g = 0; g < 4; g = g + 1) begin : g_ic
    wire [1:0] lane = ~scnt[2:1];                      // strobe s = 31 - scnt: lane = s[2:1]
    wire lane_we = fill & qshift & (lane == g);
    GF_SRAM_512x8 i_d (
      .A0(da[0]), .A1(da[1]), .A2(da[2]), .A3(da[3]), .A4(da[4]), .A5(da[5]), .A6(da[6]), .A7(da[7]), .A8(da[8]),
      .WEN0(wen[0]), .WEN1(wen[1]), .WEN2(wen[2]), .WEN3(wen[3]), .WEN4(wen[4]), .WEN5(wen[5]), .WEN6(wen[6]), .WEN7(wen[7]),
      .D0(qnib[0]), .D1(qnib[1]), .D2(qnib[2]), .D3(qnib[3]), .D4(qnib[0]), .D5(qnib[1]), .D6(qnib[2]), .D7(qnib[3]),
      .GWEN(~lane_we), .CEN(~(rd | lane_we)),
      .Q0(q[8*g]), .Q1(q[8*g+1]), .Q2(q[8*g+2]), .Q3(q[8*g+3]), .Q4(q[8*g+4]), .Q5(q[8*g+5]), .Q6(q[8*g+6]), .Q7(q[8*g+7]));
  end endgenerate
  generate if (TAG_W <= 7) begin : g_tag_sram
    GF_SRAM_512x8 i_tag (
      .A0(ta[0]), .A1(ta[1]), .A2(ta[2]), .A3(ta[3]), .A4(ta[4]), .A5(ta[5]), .A6(ta[6]), .A7(ta[7]), .A8(ta[8]),
      .WEN0(1'b0), .WEN1(1'b0), .WEN2(1'b0), .WEN3(1'b0), .WEN4(1'b0), .WEN5(1'b0), .WEN6(1'b0), .WEN7(1'b0),
      .D0(td[0]), .D1(td[1]), .D2(td[2]), .D3(td[3]), .D4(td[4]), .D5(td[5]), .D6(td[6]), .D7(td[7]),
      .GWEN(~tag_we), .CEN(~(rd | tag_we)),
      .Q0(tq[0]), .Q1(tq[1]), .Q2(tq[2]), .Q3(tq[3]), .Q4(tq[4]), .Q5(tq[5]), .Q6(tq[6]), .Q7(tq[7]));
  end else begin : g_tag_sim   // sim only: wide tags for big test images (riscv-arch-test jal/bgeu/bltu)
    reg [TAG_W:0] tmem [0:127];
    reg [TAG_W:0] tq_r;
    always @(posedge clk) if (tag_we) tmem[ta[6:0]] <= td; else if (rd) tq_r <= tmem[ta[6:0]];
    assign tq = tq_r;
  end endgenerate

  // ---- control
  always @(posedge clk) begin
    if (rst) cs <= C_INIT;
    else case (cs)
      C_INIT:  if (sweep_end) cs <= C_RD;          // first lookup at PC 0
      C_IDLE:  if (req) cs <= C_CHK;
      C_RD:    cs <= C_CHK;
      C_CHK:   cs <= C_CHK2;
      C_CHK2:  cs <= hit_r ? C_IDLE : C_FILL;
      C_FILL:  if (ack) cs <= C_RD;
      default: cs <= C_IDLE;
    endcase
  end
endmodule
