// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// Sim model of RegFile_32x4 (gf180 tile primitive): sync write, ports A/B async or registered (AD_reg / BD_reg),
// random power-up content (silicon: unknown).
`timescale 1ns/1ps
module RegFile_32x4 #(parameter AD_reg = 1'b0, parameter BD_reg = 1'b0) (
  input D0, D1, D2, D3, W_ADR0, W_ADR1, W_ADR2, W_ADR3, W_ADR4, W_en,
  output AD0, AD1, AD2, AD3, input A_ADR0, A_ADR1, A_ADR2, A_ADR3, A_ADR4,
  output BD0, BD1, BD2, BD3, input B_ADR0, B_ADR1, B_ADR2, B_ADR3, B_ADR4, input CLK);
  localparam NA = 32;
  reg [3:0] mem [0:NA-1];
  reg [3:0] aq, bq;
  integer i;
  initial for (i = 0; i < NA; i = i + 1) mem[i] = $random;
  wire [4:0] wa = {W_ADR4, W_ADR3, W_ADR2, W_ADR1, W_ADR0};
  wire [4:0] aa = {A_ADR4, A_ADR3, A_ADR2, A_ADR1, A_ADR0};
  wire [4:0] ba = {B_ADR4, B_ADR3, B_ADR2, B_ADR1, B_ADR0};
  always @(posedge CLK) begin
    if (W_en) mem[wa] <= {D3, D2, D1, D0};
    aq <= mem[aa];
    bq <= mem[ba];
  end
  assign {AD3, AD2, AD1, AD0} = AD_reg ? aq : mem[aa];
  assign {BD3, BD2, BD1, BD0} = BD_reg ? bq : mem[ba];
endmodule

// fabric FF primitive (explicit keep FFs in rf_test)
module LUTFF (input CLK, D, output reg O);
  always @(posedge CLK) O <= D;
endmodule
