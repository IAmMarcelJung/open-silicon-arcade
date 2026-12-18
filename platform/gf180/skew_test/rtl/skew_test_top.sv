// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 clock-skew probe (README.md): pinned probe columns (skew_probe, generated) + schedule/UART (skew_ctrl).
// Pins: syn/gen_pcf.py. Unused pads: explicit IO cells with T = 1 (high-Z).
`default_nettype none
module skew_test_top #(
  parameter N_STK = 72,           // 24 sticky bits per probe column (tools/skew_map.py)
  parameter WIN_T = 11,           // window = 2^WIN_T ticks of 16 clk (skew_ctrl)
  parameter N_NC = 46
) (
  input  wire            rst_n,       // fpga[45] <- RP2040 GP10
  output wire            uart_tx,     // fpga[46] -> RP2040 GP9 (UART1 RX)
  inout  wire [N_NC-1:0] nc
);
  wire clk, rst, acc, tick_pre, sh_en, psel, chain_out;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  skew_probe p (.clk(clk), .rst(rst), .acc(acc), .tick_pre(tick_pre), .sh_en(sh_en), .psel(psel),
                .chain_out(chain_out));
  skew_ctrl #(.N_STK(N_STK), .WIN_T(WIN_T)) u (.clk(clk), .rst_n(rst_n), .chain_out(chain_out), .rst(rst), .acc(acc),
                                .tick_pre(tick_pre), .sh_en(sh_en), .psel(psel), .uart_tx(uart_tx));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
