// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 flash loader for the decoder Pmod (qspi_flash_psram_pmod, 74AHC138 not fitted, CS bridged: flash + one PSRAM):
// flash_loader_top's wires; ram_sel = 1 routes the RP2040 CS to the PSRAM instead of the flash (the other CS stays
// high), so the Pico can read both chips' IDs. Pins: syn/gen_pcf.py.
`default_nettype none
module flash_loader_dec_top #(
  parameter N_NC = 35
) (
  input  wire            gp_sck,
  input  wire            gp_mosi,
  output wire            gp_miso,
  input  wire            gp_cs_n,
  input  wire            qpi_exit,
  input  wire            ram_sel,         // RP2040 GP8: 0 = flash, 1 = PSRAM
  output wire            qspi_sck,
  output wire            qspi_sd0,
  inout  wire            qspi_sd1,
  output wire            qspi_sd2,
  output wire            qspi_sd3,
  output wire            qspi_cs_rom_n,
  output wire            qspi_cs_ram_n,
  inout  wire [N_NC-1:0] nc
);
  wire cs_n;

  flash_loader_top #(.N_NC(N_NC)) u (
    .gp_sck(gp_sck), .gp_mosi(gp_mosi), .gp_miso(gp_miso), .gp_cs_n(gp_cs_n), .qpi_exit(qpi_exit),
    .qspi_sck(qspi_sck), .qspi_sd0(qspi_sd0), .qspi_sd1(qspi_sd1), .qspi_sd2(qspi_sd2), .qspi_sd3(qspi_sd3),
    .qspi_cs_rom_n(cs_n), .nc(nc));

  assign qspi_cs_rom_n = cs_n | ram_sel;
  assign qspi_cs_ram_n = cs_n | !ram_sel;
endmodule
