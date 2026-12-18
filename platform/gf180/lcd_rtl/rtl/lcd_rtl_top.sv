// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 LCD RTL test: Doom's gf_periph (PAL = 1, the doom package's file) driven by lcd_rtl_seq instead of the CPU.
// Pins = Doom's (LCD on J13 Bank3, cpu_rst_n = LCD reset, debug SPI mirror to the RP2040) + status UART to GP9.
// Unused pads high-Z. Pins: syn/gen_pcf.py.
`default_nettype none
module lcd_rtl_top #(
  parameter WAIT_PRE = 6,
  parameter N_NC = 38
) (
  output wire            lcd_sck,
  output wire            lcd_sdo,
  output wire            lcd_dc,
  output wire            lcd_cs_n,
  output wire            lcd_rst_n,   // = cpu_rst_n, as Doom
  input  wire            cpu_rst_n,   // RP2040 GP10
  output wire            dbg_sck,     // LCD SPI mirrored to the RP2040, as Doom
  output wire            dbg_sdo,
  output wire            dbg_sel,
  output wire            uart_tx,     // RP2040 GP9 (UART1 RX)
  inout  wire [N_NC-1:0] nc
);
  localparam [0:0] PAL = 1'b1;        // as nb_gf_soc
  localparam [3:0] NO_BTN = 4'd0;
  wire clk;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  wire       rst, spi_busy, pw_stb, pw_gpo, pw_spi, pw_pal;
  wire [7:0] pw_dat;
  gf_periph #(.PAL(PAL)) i_periph (
    .clk(clk), .rst_n(cpu_rst_n), .rst(rst), .btn(NO_BTN), .status(),
    .pw_stb(pw_stb), .pw_gpo(pw_gpo), .pw_spi(pw_spi), .pw_pal(pw_pal), .pw_dat(pw_dat), .spi_busy(spi_busy),
    .lcd_sck(lcd_sck), .lcd_sdo(lcd_sdo), .lcd_dc(lcd_dc), .lcd_cs_n(lcd_cs_n));

  lcd_rtl_seq #(.WAIT_PRE(WAIT_PRE)) i_seq (
    .clk(clk), .rst(rst), .spi_busy(spi_busy), .lcd_sck(lcd_sck), .lcd_sdo(lcd_sdo), .lcd_dc(lcd_dc),
    .pw_stb(pw_stb), .pw_gpo(pw_gpo), .pw_spi(pw_spi), .pw_pal(pw_pal), .pw_dat(pw_dat), .uart_tx(uart_tx));

  assign lcd_rst_n = cpu_rst_n;
  assign dbg_sck = lcd_sck;
  assign dbg_sdo = lcd_sdo;
  assign dbg_sel = lcd_cs_n;

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
