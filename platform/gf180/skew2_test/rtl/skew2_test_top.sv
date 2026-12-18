// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 clock-skew probe v2 (README.md): pinned probe columns + rings (skew2_probe, generated), window modes
// (skew2_modes, generated), schedule/UART (skew2_ctrl). Pins: as skew_test (../skew_test/syn/skew_test.pcf). Unused
// pads: explicit IO cells with T = 1 (high-Z).
`default_nettype none
module skew2_test_top #(
  parameter WIN_T = 10,           // window = 2^WIN_T ticks of 16 clk (skew2_ctrl)
  parameter N_NC = 46
) (
  input  wire            rst_n,       // fpga[45] <- RP2040 GP10
  output wire            uart_tx,     // fpga[46] -> RP2040 GP9 (UART1 RX)
  inout  wire [N_NC-1:0] nc
);
  localparam N_COL = 3, N_CH = 6, N_PAD = 3, N_RING = 2;   // tools/skew2_map.py
  wire clk, rst, acc, tick_pre, sh_en, chain_out;
  wire [N_COL-1:0] col_hold;
  wire [N_CH-1:0] ch_on;
  wire [N_PAD-1:0] sel;
  wire [N_RING-1:0] ring_en, ring_out;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  skew2_probe p (.clk(clk), .rst(rst), .col_hold(col_hold), .ch_on(ch_on), .acc(acc), .sel(sel), .tick_pre(tick_pre),
                 .sh_en(sh_en), .ring_en(ring_en), .ring_out(ring_out), .chain_out(chain_out));
  skew2_ctrl #(.WIN_T(WIN_T), .N_COL(N_COL), .N_CH(N_CH), .N_PAD(N_PAD), .N_RING(N_RING)) u (
    .clk(clk), .rst_n(rst_n), .chain_out(chain_out), .ring_out(ring_out), .rst(rst), .acc(acc), .tick_pre(tick_pre),
    .sh_en(sh_en), .col_hold(col_hold), .ch_on(ch_on), .sel(sel), .ring_en(ring_en), .uart_tx(uart_tx));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
