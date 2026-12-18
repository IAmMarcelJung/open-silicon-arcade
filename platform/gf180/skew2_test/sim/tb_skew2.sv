// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_skew2: skew2_test_top (zero-delay cells, ring stages with the delays of `include "ring_dly.vh", short window) with
// injected faults per window; decodes the UART and writes one line per frame (hex bytes) to +OUT, and per window the
// mode controls (mode col_hold ch_on sel ring_en, hex) to +CTL. sim/check.py checks both against tools/skew2_map.py
// and the fault schedule below. Monitors: every toggle of a released column toggles in phase with its column, the
// toggles of a held column stay 0 (TB FAIL otherwise).
// Window (= frame seq) -> injected fault (mode = seq mod N_MODES; v2 modes, v2b in brackets: -DTB_N_MODES=16
// -DTB_W_S1U=6 for the v2b RTL):
//   0 aL0: capture D of X1 up Y12 (first sticky stage), X7 dn Y11 (last stage), X3 dn Y1 forced to 1 for PULSE_CLK clk
//   1 aL1 [aL0n]: X1 up pad stage P2 forced to 1 (not in the L = 1 [0] path: no fails) + X1 up Y5 capture pulse
//   2 aL2 [aL1]: X3 down-chain node Y4 replaced by its value one clk late (X3 dn Y4..Y11 fail)
//   3 aL3 [aL2]: X3 up pad stage P2 forced to 1 (in the L = 3 [2] path: every X3 up tap fails)
//   TB_W_S1U s1u: X1 dn node Y3 forced to 1 (held chain: no fails) + X1 up node Y8 one clk late (X1 up Y8..Y2 fail)
//   others: none
`timescale 1ns/1ps
`default_nettype none
`ifndef TB_N_MODES
`define TB_N_MODES 14
`endif
`ifndef TB_W_S1U
`define TB_W_S1U 4
`endif
module tb_skew2;
  localparam real T_CLK = 100.0;
  localparam BAUD_DIV = 16;
  localparam WIN_T = 6;
  localparam N_BYTES = 15;
  localparam N_FRAMES = `TB_N_MODES + 1;
  localparam PULSE_CLK = 3;
  localparam PULSE_AT = 5;          // clk after acc rises
  localparam RST_CLK = 40;
  localparam HALF_BIT = BAUD_DIV / 2;
  localparam [7:0] BYTE_X = 8'h00;
  localparam TIMEOUT_CLK = 400000;
  localparam N_ROWS = 12;

  reg clk = 0, rst_n = 0;
  wire tx;
  wire [45:0] nc;
  always #(T_CLK / 2) clk = !clk;

  skew2_test_top #(.WIN_T(WIN_T)) dut (.rst_n(rst_n), .uart_tx(tx), .nc(nc));
  `include "ring_dly.vh"

  // late copies (inputs of the replaced nodes)
  reg late3 = 0, late1 = 0;
  always @(posedge clk) begin
    late3 <= dut.p.c3y3_dn;
    late1 <= dut.p.c1y9_up;
  end

  integer fd, fc, nfr = 0, win = 0;
  reg [8*256-1:0] fname, cname;
  initial begin
    repeat (TIMEOUT_CLK) @(posedge clk);
    $display("TB FAIL: timeout after %0d frames", nfr);
    $finish;
  end
  initial begin
    if (!$value$plusargs("OUT=%s", fname)) fname = "frames.txt";
    if (!$value$plusargs("CTL=%s", cname)) cname = "ctl.txt";
    fd = $fopen(fname, "w");
    fc = $fopen(cname, "w");
    repeat (RST_CLK) @(posedge clk);
    rst_n = 1;
  end

  // toggle monitor: per column, the 12 toggles equal (released) or all 0 (held), checked between clock edges
  wire [N_ROWS-1:0] t1 = {dut.p.c1y12_tog, dut.p.c1y11_tog, dut.p.c1y10_tog, dut.p.c1y9_tog, dut.p.c1y8_tog,
                          dut.p.c1y7_tog, dut.p.c1y6_tog, dut.p.c1y5_tog, dut.p.c1y4_tog, dut.p.c1y3_tog,
                          dut.p.c1y2_tog, dut.p.c1y1_tog};
  wire [N_ROWS-1:0] t3 = {dut.p.c3y12_tog, dut.p.c3y11_tog, dut.p.c3y10_tog, dut.p.c3y9_tog, dut.p.c3y8_tog,
                          dut.p.c3y7_tog, dut.p.c3y6_tog, dut.p.c3y5_tog, dut.p.c3y4_tog, dut.p.c3y3_tog,
                          dut.p.c3y2_tog, dut.p.c3y1_tog};
  wire [N_ROWS-1:0] t7 = {dut.p.c7y12_tog, dut.p.c7y11_tog, dut.p.c7y10_tog, dut.p.c7y9_tog, dut.p.c7y8_tog,
                          dut.p.c7y7_tog, dut.p.c7y6_tog, dut.p.c7y5_tog, dut.p.c7y4_tog, dut.p.c7y3_tog,
                          dut.p.c7y2_tog, dut.p.c7y1_tog};
  integer nphase = 0, nhold = 0;
  always @(negedge clk) if (dut.u.acc) begin
    if (!(t1 == 0 || &t1) || !(t3 == 0 || &t3) || !(t7 == 0 || &t7)) nphase = nphase + 1;
    if ((dut.col_hold[0] && t1 != 0) || (dut.col_hold[1] && t3 != 0) || (dut.col_hold[2] && t7 != 0)) nhold = nhold + 1;
  end

  // fault schedule and control log, stepped by acc
  always @(posedge dut.u.acc) begin
    $fwrite(fc, "%0d %x %x %x %x\n", dut.u.mode, dut.col_hold, dut.ch_on, dut.sel, dut.ring_en);
    case (win)
      0: begin
        repeat (PULSE_AT) @(posedge clk);
        force dut.p.c1y12_eu_d = 1'b1;
        force dut.p.c7y11_ed_d = 1'b1;
        force dut.p.c3y1_ed_d = 1'b1;
        repeat (PULSE_CLK) @(posedge clk);
        release dut.p.c1y12_eu_d;
        release dut.p.c7y11_ed_d;
        release dut.p.c3y1_ed_d;
      end
      1: begin
        force dut.p.c1_up_pad2_l.O = 1'b1;
        repeat (PULSE_AT) @(posedge clk);
        force dut.p.c1y5_eu_d = 1'b1;
        repeat (PULSE_CLK) @(posedge clk);
        release dut.p.c1y5_eu_d;
        @(negedge dut.u.acc);
        release dut.p.c1_up_pad2_l.O;
      end
      2: begin
        force dut.p.c3y4_dn = late3;
        @(negedge dut.u.acc);
        release dut.p.c3y4_dn;
      end
      3: begin
        force dut.p.c3_up_pad2_l.O = 1'b1;
        @(negedge dut.u.acc);
        release dut.p.c3_up_pad2_l.O;
      end
      `TB_W_S1U: begin
        force dut.p.c1y3_dn = 1'b1;
        force dut.p.c1y8_up = late1;
        @(negedge dut.u.acc);
        release dut.p.c1y3_dn;
        release dut.p.c1y8_up;
      end
      default: ;
    endcase
    win = win + 1;
  end

  // UART receiver: 8N1, LSB first, BAUD_DIV clk per bit
  reg [7:0] b;
  integer i, k;
  initial begin
    @(posedge rst_n);
    for (k = 0; k < N_FRAMES; k = k + 1) begin
      for (i = 0; i < N_BYTES; i = i + 1) begin
        @(negedge tx);
        repeat (HALF_BIT) @(posedge clk);
        if (tx !== 1'b0) begin
          $display("TB FAIL: start bit");
          $finish;
        end
        b = BYTE_X;
        repeat (8) begin
          repeat (BAUD_DIV) @(posedge clk);
          b = {tx, b[7:1]};
        end
        repeat (BAUD_DIV) @(posedge clk);
        if (tx !== 1'b1) begin
          $display("TB FAIL: stop bit");
          $finish;
        end
        $fwrite(fd, "%02x", b);
      end
      $fwrite(fd, "\n");
      nfr = nfr + 1;
    end
    $fclose(fd);
    $fclose(fc);
    if (nphase || nhold) $display("TB FAIL: toggles out of phase in %0d clk, held column toggling in %0d clk", nphase, nhold);
    else $display("TB PASS: %0d frames, toggles in phase, held columns quiet", nfr);
    $finish;
  end
endmodule
