// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// lcd_test_top: every RP2040 input reaches its LCD pin alone (walking one / walking zero), unused pads stay high-Z.
//   iverilog -g2012 -o tb sim/tb_lcd_test.sv rtl/lcd_test_top.sv && vvp tb
`timescale 1ns/1ps
`default_nettype none
module IO_1_bidirectional_frame_config_pass (inout wire PAD, input wire T);   // unused pads only
  assign PAD = T ? 1'bz : 1'b0;
endmodule

module tb;
  localparam N = 5, N_NC = 38, SETTLE = 10;
  reg  [N-1:0] gp;           // {rst_n, cs_n, dc, mosi, sck}
  wire [N-1:0] lcd;
  wire [N_NC-1:0] nc;
  integer i, inv, errors = 0;

  lcd_test_top dut (.gp_sck(gp[0]), .gp_mosi(gp[1]), .gp_dc(gp[2]), .gp_cs_n(gp[3]), .gp_rst_n(gp[4]),
                    .lcd_sck(lcd[0]), .lcd_sdo(lcd[1]), .lcd_dc(lcd[2]), .lcd_cs_n(lcd[3]), .lcd_rst_n(lcd[4]),
                    .nc(nc));

  initial begin
    for (inv = 0; inv < 2; inv++)
      for (i = 0; i < N; i++) begin
        gp = (1 << i) ^ {N{inv[0]}};
        #SETTLE;
        if (lcd !== gp) begin errors++; $display("FAIL gp %b -> lcd %b", gp, lcd); end
      end
    if (nc !== {N_NC{1'bz}}) begin errors++; $display("FAIL nc %b", nc); end
    if (errors) $display("TB FAIL (%0d)", errors); else $display("TB PASS");
    $finish;
  end
endmodule
