// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 pin top for pr_test (pins: rf_test's pcf). Unused pads: explicit IO cells with T = 1 (high-Z). WARMBOOT only
// for its RESET output (= chip config busy); BOOT = 0 (passive SPI mode ignores it anyway).
`default_nettype none
module pr_test_top #(
  parameter VARIANT = 0,
  parameter N_NC = 46
) (
  input  wire            rst_n,       // fpga[45] <- RP2040 GP10
  output wire            uart_tx,     // fpga[46] -> RP2040 GP9 (UART1 RX)
  inout  wire [N_NC-1:0] nc
);
  wire clk, cfg_busy;
  (* keep *) Global_Clock clk_i (.CLK(clk));
  localparam [0:0] NO_BOOT = 1'b0;
  (* keep *) WARMBOOT wb (.SLOT0(NO_BOOT), .SLOT1(NO_BOOT), .SLOT2(NO_BOOT), .SLOT3(NO_BOOT), .BOOT(NO_BOOT),
                          .RESET(cfg_busy));

  pr_test #(.VARIANT(VARIANT)) u (.clk(clk), .rst_n(rst_n), .cfg_busy(cfg_busy), .uart_tx(uart_tx));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
