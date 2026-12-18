// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// Simulation models of the fabric primitives retention_test uses (clock from the testbench: tb_retention.clk).
// RegFile_32x4 and GF_SRAM_512x8 power up with random contents (silicon: unknown / left by the previous design).
// GF_SRAM_512x8: synchronous; CEN low: GWEN low writes (WEN bit low = write that bit), else reads; Q holds while
// CEN high.
`timescale 1ns/1ps
`default_nettype none
module Global_Clock (output wire CLK);
  assign CLK = tb_retention.clk;
endmodule

module IO_1_bidirectional_frame_config_pass (input wire CLK, T, I, output wire Q, O, inout wire PAD);
  assign PAD = T ? 1'bz : I;
  assign O = PAD;
  assign Q = 1'b0;
endmodule

module RegFile_32x4 #(parameter AD_reg = 1'b0, parameter BD_reg = 1'b0) (
  input wire D0, D1, D2, D3, W_ADR0, W_ADR1, W_ADR2, W_ADR3, W_ADR4, W_en,
  output wire AD0, AD1, AD2, AD3, input wire A_ADR0, A_ADR1, A_ADR2, A_ADR3, A_ADR4,
  output wire BD0, BD1, BD2, BD3, input wire B_ADR0, B_ADR1, B_ADR2, B_ADR3, B_ADR4, input wire CLK);
  localparam NA = 32;
  reg [3:0] mem [0:NA-1];
  reg [3:0] aq, bq;
  integer i;
  initial for (i = 0; i < NA; i = i + 1) mem[i] = $random(tb_retention.seed);
  wire [4:0] wa = {W_ADR4, W_ADR3, W_ADR2, W_ADR1, W_ADR0};
  wire [4:0] aa = {A_ADR4, A_ADR3, A_ADR2, A_ADR1, A_ADR0};
  wire [4:0] ba = {B_ADR4, B_ADR3, B_ADR2, B_ADR1, B_ADR0};
  always @(posedge CLK) begin
    if (W_en === 1'bx) begin
      $display("TB FAIL: RegFile %m W_en = x");
      $finish;
    end
    if (W_en) mem[wa] <= {D3, D2, D1, D0};
    aq <= mem[aa];
    bq <= mem[ba];
  end
  assign {AD3, AD2, AD1, AD0} = AD_reg ? aq : mem[aa];
  assign {BD3, BD2, BD1, BD0} = BD_reg ? bq : mem[ba];
endmodule

module GF_SRAM_512x8 (
  input wire A0, A1, A2, A3, A4, A5, A6, A7, A8,
  input wire WEN0, WEN1, WEN2, WEN3, WEN4, WEN5, WEN6, WEN7,
  input wire D0, D1, D2, D3, D4, D5, D6, D7,
  input wire GWEN, CEN,
  output wire Q0, Q1, Q2, Q3, Q4, Q5, Q6, Q7);
  localparam DEPTH = 512;
  reg [7:0] mem [0:DEPTH-1];
  reg [7:0] q;
  integer i;
  initial for (i = 0; i < DEPTH; i = i + 1) mem[i] = $random(tb_retention.seed);
  wire [8:0] a = {A8, A7, A6, A5, A4, A3, A2, A1, A0};
  wire [7:0] d = {D7, D6, D5, D4, D3, D2, D1, D0};
  wire [7:0] wen = {WEN7, WEN6, WEN5, WEN4, WEN3, WEN2, WEN1, WEN0};
  assign {Q7, Q6, Q5, Q4, Q3, Q2, Q1, Q0} = q;
  always @(posedge tb_retention.clk) begin
    if (CEN === 1'bx || (!CEN && GWEN === 1'bx)) begin
      $display("TB FAIL: SRAM %m CEN / GWEN = x");
      $finish;
    end
    if (!CEN) begin
      if (!GWEN) begin
        mem[a] <= (mem[a] & wen) | (d & ~wen);
        q <= 8'bx;
      end else q <= mem[a];
    end
  end
endmodule
