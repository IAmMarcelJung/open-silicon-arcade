// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 pin top for rf_test (pins: syn/gen_pcf.py). Unused pads: explicit IO cells with T = 1 (high-Z), else the
// IO's T/I muxes keep their config default and follow user LUTs.
`default_nettype none
module rf_test_top #(
  parameter AREG = 0,
  parameter BREG = 0,
  parameter DUMP = 0,
  parameter N_NC = 46
) (
  input  wire            rst_n,       // fpga[45] <- RP2040 GP10
  output wire            uart_tx,     // fpga[46] -> RP2040 GP9 (UART1 RX)
  inout  wire [N_NC-1:0] nc
);
  wire clk;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  rf_test #(.AREG(AREG), .BREG(BREG), .DUMP(DUMP)) u (.clk(clk), .rst_n(rst_n), .uart_tx(uart_tx));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
