// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 QSPI Pmod flash loader core: RP2040 SPI1 <-> Pmod flash, wires only (no clock). Flash WP# / HOLD# (SD2 / SD3)
// high, unused pads high-Z. The chip selects are made by flash_loader_dec_top (decoder Pmod).
// qpi_exit = 1: QPI framing for the mode exits (Pico bit-bangs exact SCK counts): SD3 = SD1 = MOSI, SD2 = SD0 = 1, so a
// nibble is Fh (MOSI 1) or 5h (MOSI 0): flash FFh (QPI exit, continuous-read mode bits), PSRAM F5h (QPI exit).
`default_nettype none
module flash_loader_top #(
  parameter N_NC = 35
) (
  input  wire            gp_sck,          // RP2040 GP10 = SPI1 SCK
  input  wire            gp_mosi,         // RP2040 GP11 = SPI1 TX
  output wire            gp_miso,         // RP2040 GP12 = SPI1 RX
  input  wire            gp_cs_n,         // RP2040 GP13
  input  wire            qpi_exit,        // RP2040 GP9: QPI framing (SD1..3 from MOSI)
  output wire            qspi_sck,
  output wire            qspi_sd0,        // flash DI
  inout  wire            qspi_sd1,        // flash DO
  output wire            qspi_sd2,        // flash WP#
  output wire            qspi_sd3,        // flash HOLD#
  output wire            qspi_cs_rom_n,
  inout  wire [N_NC-1:0] nc
);
  localparam INACTIVE = 1'b1;

  assign qspi_sck       = gp_sck;
  assign qspi_sd0       = gp_mosi | qpi_exit;
  assign gp_miso        = qspi_sd1;
  assign qspi_sd1       = qpi_exit ? gp_mosi : 1'bz;
  assign qspi_cs_rom_n  = gp_cs_n;
  assign qspi_sd2       = INACTIVE;
  assign qspi_sd3       = gp_mosi | !qpi_exit;   // SPI framing: HOLD# inactive

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
