// gf180 FABulous pin top for nb_gf_soc (pins: ../pins.pcf).
// nc: every fabric pad the design does not use, held high-Z by an explicit IO cell with T = 1. Without it an unused
// IO's T/I muxes keep their all-zero config default (W2MID6/7, W2MID0), which follow user LUTs after P&R, so the pad
// drives board nets (RP2040 GPIO8/9, QSPI Pmod CS2, RGB LEDs, free Pmod pins) whenever that LUT is 0.
`default_nettype none
module nb_gf_top #(parameter N_NC = 28) (
  inout  wire [3:0] qspi_sd,
  output wire       qspi_sck,
  output wire       qspi_cs_rom_n,
  output wire       qspi_cs_ram_n,
  output wire       lcd_sck,
  output wire       lcd_sdo,
  output wire       lcd_dc,
  output wire       lcd_cs_n,
  output wire       lcd_rst_n,   // = cpu_rst_n (LCD reset with the CPU)
  input  wire       cpu_rst_n,   // RP2040 GPIO
  input  wire [3:0] btn,
  output wire       dbg_sck,     // LCD SPI mirrored to the RP2040 (debug capture)
  output wire       dbg_sdo,
  output wire       dbg_sel,
  inout  wire [N_NC-1:0] nc      // unused pads (pins_lean.pcf), never driven
);
  wire clk;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  wire [3:0] sd_o, sd_oe;
  genvar i;
  generate for (i = 0; i < 4; i++) begin : g_sd
    assign qspi_sd[i] = sd_oe[i] ? sd_o[i] : 1'bz;
  end endgenerate

  nb_gf_soc soc (
    .clk(clk), .rst_n(cpu_rst_n), .btn(btn),
    .qspi_cs_rom_n(qspi_cs_rom_n), .qspi_cs_ram_n(qspi_cs_ram_n), .qspi_sck(qspi_sck),
    .qspi_sd_i(qspi_sd), .qspi_sd_o(sd_o), .qspi_sd_oe(sd_oe),
    .lcd_sck(lcd_sck), .lcd_sdo(lcd_sdo), .lcd_dc(lcd_dc), .lcd_cs_n(lcd_cs_n));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled (pad OE = ~T)
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));   // I/O/Q/CLK unconnected
  end endgenerate

  assign lcd_rst_n = cpu_rst_n;
  assign dbg_sck = lcd_sck;
  assign dbg_sdo = lcd_sdo;
  assign dbg_sel = lcd_cs_n;
endmodule
