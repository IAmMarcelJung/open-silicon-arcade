// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// Simulation models of the fabric primitives loopsw_test uses (as bitstreams/gf180/fabric/primitives/prims.v, but the
// clock comes from the testbench: tb_loopsw.clk). RegFile_32x4: random power-up contents (silicon: unknown) and port
// B read with a delay, so that the loop of port B rings in simulation.
`timescale 1ns/1ps
`default_nettype none
module LUT4 (output wire O, input wire I0, I1, I2, I3);
  parameter [15:0] INIT = 0;
  wire [3:0] i = {I3 === 1'b1, I2 === 1'b1, I1 === 1'b1, I0 === 1'b1};   // unconnected inputs read 0
  assign O = INIT[i];
endmodule

module LUTFF (input wire CLK, D, output reg O);
  initial O = 1'b0;
  always @(posedge CLK) O <= D;
endmodule

module Global_Clock (output wire CLK);
  assign CLK = tb_loopsw.clk;
endmodule

module IO_1_bidirectional_frame_config_pass (input wire CLK, T, I, output wire Q, O, inout wire PAD);
  assign PAD = T ? 1'bz : I;
  assign O = PAD;
  assign Q = 1'b0;
endmodule

module RegFile_32x4 #(parameter AD_reg = 1'b0, parameter BD_reg = 1'b0, parameter real T_B = 1.0) (
  input wire D0, D1, D2, D3, W_ADR0, W_ADR1, W_ADR2, W_ADR3, W_ADR4, W_en,
  output wire AD0, AD1, AD2, AD3, input wire A_ADR0, A_ADR1, A_ADR2, A_ADR3, A_ADR4,
  output wire BD0, BD1, BD2, BD3, input wire B_ADR0, B_ADR1, B_ADR2, B_ADR3, B_ADR4, input wire CLK);
  localparam NA = 32;
  reg [3:0] mem [0:NA-1];
  reg [3:0] aq, bq;
  integer i;
  initial for (i = 0; i < NA; i = i + 1) mem[i] = $random(tb_loopsw.seed);
  wire [4:0] wa = {W_ADR4, W_ADR3, W_ADR2, W_ADR1, W_ADR0};
  wire [4:0] aa = {A_ADR4, A_ADR3, A_ADR2, A_ADR1, A_ADR0};
  wire [4:0] ba = {B_ADR4 === 1'b1, B_ADR3 === 1'b1, B_ADR2 === 1'b1, B_ADR1 === 1'b1, B_ADR0 === 1'b1};
  always @(posedge CLK) begin
    if (W_en) mem[wa] <= {D3, D2, D1, D0};
    aq <= mem[aa];
    bq <= mem[ba];
  end
  wire [3:0] bd_async;                        // port B address -> data: T_B (tb: defparam, one loop step)
  assign #(T_B) bd_async = mem[ba];
  assign {AD3, AD2, AD1, AD0} = AD_reg ? aq : mem[aa];
  assign {BD3, BD2, BD1, BD0} = BD_reg ? bq : bd_async;
endmodule
