// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 pin top for the retention test (README.md; pins: syn/gen_pcf.py). Unused pads: IO cells with T = 1 (high-Z).
`default_nettype none
module retention_top #(
  parameter N_NC = 45
) (
  input  wire            rx,          // fpga[47] <- RP2040 GP8 (UART1 TX)
  output wire            uart_tx,     // fpga[46] -> RP2040 GP9 (UART1 RX)
  input  wire            rst_n,       // fpga[45] <- RP2040 GP10 (low = reset; also blocks every write)
  inout  wire [N_NC-1:0] nc
);
  wire clk;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  retention u (.clk(clk), .rst_n(rst_n), .rx(rx), .uart_tx(uart_tx));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
