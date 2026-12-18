// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 LCD pass-through: RP2040 GPIOs -> ILI9341 on J13 (Bank3, Doom's LCD pins), wires only (no clock). Unused pads
// high-Z. Pins: syn/gen_pcf.py.
`default_nettype none
module lcd_test_top #(
  parameter N_NC = 38
) (
  input  wire            gp_rst_n,   // RP2040 GP8
  input  wire            gp_sck,     // RP2040 GP10 = SPI1 SCK
  input  wire            gp_mosi,    // RP2040 GP11 = SPI1 TX
  input  wire            gp_dc,      // RP2040 GP12
  input  wire            gp_cs_n,    // RP2040 GP13
  output wire            lcd_sck,
  output wire            lcd_sdo,
  output wire            lcd_dc,
  output wire            lcd_cs_n,
  output wire            lcd_rst_n,
  inout  wire [N_NC-1:0] nc
);
  assign lcd_sck   = gp_sck;
  assign lcd_sdo   = gp_mosi;
  assign lcd_dc    = gp_dc;
  assign lcd_cs_n  = gp_cs_n;
  assign lcd_rst_n = gp_rst_n;

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
