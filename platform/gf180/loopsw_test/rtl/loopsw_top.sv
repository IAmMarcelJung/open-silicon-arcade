// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 loop switch test (README.md). The RegFile X4Y12 is the design's: write port and port A are routed by nextpnr.
// Port B is wired as the unused-block loop of the blank fabric: B_ADR = {BD0, BD3, 0, BD1, BD0}, B_ADR2 from the
// constant-0 LUT X3Y12.G. syn/lock_route.py binds these nets to the blank fabric's default-mux paths before routing
// (syn/loop_paths.json), so the loop runs on exactly the default routing; tools/loopsw_fasm.py checks it. The contents,
// written by the Pico, switch the loop: still, or a ring of a known cycle.
// Probe LUTs: I0 = inject, I1 = psel (probe_b); tools/loopsw_fasm.py routes the loop taps to the free inputs and sets
// the INIT: probe_a = BD0 ^ inject, probe_b = (psel ? BD3 : BD1) ^ inject. Probe pads drive only while pen = 1.
// Victim: loopsw_ruler (generated), two delay rulers, near the loop and far from it. Pins: syn/gen_pcf.py.
// SCOPE = 1 (package loopsw_scope): copies of both probes on the Pmod J5 (Bank1) pads fpga[27] / fpga[25] (nc pads, same
// I and T). BD_REG = 1 (loopsw_scope_reg): port B read registered: the loop steps once per clk (no combinational loop).
`default_nettype none
module loopsw_top #(
  parameter N_NC = 42,
  parameter WIN_T = 11,          // window = 2^WIN_T UART ticks (shorter in the testbench)
  parameter SCOPE = 0,
  parameter [0:0] BD_REG = 1'b0
) (
  input  wire            rx,         // RP2040 GP8 (UART1 TX)
  output wire            uart_tx,    // RP2040 GP9 (UART1 RX)
  input  wire            rst_n,      // RP2040 GP10
  inout  wire            probe_a_p,  // RP2040 GP11 (PWM5 B)
  input  wire            inject,     // RP2040 GP12
  inout  wire            probe_b_p,  // RP2040 GP13 (PWM6 B)
  inout  wire [N_NC-1:0] nc
);
  localparam NTAP = 12;
  wire clk, rst, clr, psel, pen, wen_q, probe_a, probe_b;
  wire [4:0] wa, ra;
  wire [3:0] wd, ad;
  (* keep *) wire lsw_b0, lsw_b1, lsw_b2, lsw_b3;    // loop nets (names used by syn/loop_paths.json)
  wire [NTAP-1:0] stk_near, stk_far;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  // W_en also needs the rst_n pad high: no write while the Pico holds reset (flops power up random)
  wire wen = wen_q & rst_n;
  (* keep, BEL="X4Y12/A" *) RegFile_32x4 #(.AD_reg(1'b1), .BD_reg(BD_REG)) rf (
    .D0(wd[0]), .D1(wd[1]), .D2(wd[2]), .D3(wd[3]),
    .W_ADR0(wa[0]), .W_ADR1(wa[1]), .W_ADR2(wa[2]), .W_ADR3(wa[3]), .W_ADR4(wa[4]), .W_en(wen),
    .AD0(ad[0]), .AD1(ad[1]), .AD2(ad[2]), .AD3(ad[3]),
    .A_ADR0(ra[0]), .A_ADR1(ra[1]), .A_ADR2(ra[2]), .A_ADR3(ra[3]), .A_ADR4(ra[4]),
    .BD0(lsw_b0), .BD1(lsw_b1), .BD3(lsw_b3),
    .B_ADR0(lsw_b0), .B_ADR1(lsw_b1), .B_ADR2(lsw_b2), .B_ADR3(lsw_b3), .B_ADR4(lsw_b0),
    .CLK(clk));
  localparam [15:0] ZERO = 16'h0000;
  (* keep, BEL="X3Y12.G" *) LUT4 #(.INIT(ZERO)) b2_l (.O(lsw_b2), .I0(), .I1(), .I2(), .I3());

  // placeholder INITs (loopsw_fasm.py rewrites both) that use every design input, so synthesis keeps its connection
  localparam [15:0] PASS_I0 = 16'hAAAA, XOR_I0_I1 = 16'h6666;
  (* keep, BEL="X5Y12.H" *) LUT4 #(.INIT(PASS_I0)) probe_a_l (.O(probe_a), .I0(inject), .I1(), .I2(), .I3());
  (* keep, BEL="X3Y12.H" *) LUT4 #(.INIT(XOR_I0_I1)) probe_b_l (.O(probe_b), .I0(inject), .I1(psel), .I2(), .I3());
  (* keep *) IO_1_bidirectional_frame_config_pass io_pa (.PAD(probe_a_p), .I(probe_a), .T(!pen));
  (* keep *) IO_1_bidirectional_frame_config_pass io_pb (.PAD(probe_b_p), .I(probe_b), .T(!pen));

  loopsw_ctrl #(.NTAP(NTAP), .WIN_T(WIN_T)) u (
    .clk(clk), .rst_n(rst_n), .rx(rx), .uart_tx(uart_tx), .rst(rst), .clr(clr), .stk_near(stk_near),
    .stk_far(stk_far), .wa(wa), .wd(wd), .wen_q(wen_q), .ra(ra), .ad(ad), .psel(psel), .pen(pen));
  loopsw_ruler ruler (.clk(clk), .rst(rst), .clr(clr), .stk_near(stk_near), .stk_far(stk_far));

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  localparam SCOPE_A_NC = 14;    // nc[14] = fpga[27] = J5 pin 1: probe A copy
  localparam SCOPE_B_NC = 16;    // nc[16] = fpga[25] = J5 pin 2: probe B copy
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    if (SCOPE && j == SCOPE_A_NC) begin : g_scope
      (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .I(probe_a), .T(!pen));
    end else if (SCOPE && j == SCOPE_B_NC) begin : g_scope
      (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .I(probe_b), .T(!pen));
    end else begin
      (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
    end
  end endgenerate
endmodule
