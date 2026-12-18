// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// Simulation models of the fabric primitives skew2_test uses (as bitstreams/gf180/fabric/primitives/prims.v, but the
// clock comes from the testbench: tb_skew2.clk). LUT4 delay DLY (ns, default 0): the testbench gives the ring
// stages a delay (defparams made by sim/run_tests.sh), so the rings oscillate at a known period.
`timescale 1ns/1ps
`default_nettype none
module LUT4 (output wire O, input wire I0, I1, I2, I3);
  parameter [15:0] INIT = 0;
  parameter real DLY = 0.0;
  wire [3:0] i = {I3 === 1'b1, I2 === 1'b1, I1 === 1'b1, I0 === 1'b1};   // unconnected inputs read 0
  assign #(DLY) O = INIT[i];
endmodule

module LUTFF (input wire CLK, D, output reg O);
  initial O = 1'b0;
  always @(posedge CLK) O <= D;
endmodule

module Global_Clock (output wire CLK);
  assign CLK = tb_skew2.clk;
endmodule

module IO_1_bidirectional_frame_config_pass (input wire CLK, T, I, output wire Q, O, inout wire PAD);
  assign PAD = T ? 1'bz : I;
  assign O = PAD;
  assign Q = 1'b0;
endmodule
