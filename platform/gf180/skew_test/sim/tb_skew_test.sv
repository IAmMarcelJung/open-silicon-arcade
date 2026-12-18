// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_skew_test: skew_test_top (zero-delay cells, short window) with injected tap failures per window; decodes the UART
// and writes one line per frame (hex bytes) to +OUT. sim/check.py checks the frames against the schedule below.
// Window (= frame seq) -> injected fault:
//   0, 1, 5: none
//   2: X1 up Y5 capture forced to 1 for PULSE_CLK clk (intermittent error of one tap)
//   3: X3 down-chain node Y4 replaced by its value one clk late (consistently late: X3 dn Y4..Y12 fail every clk)
//   4: X7 dn Y12 (first sticky stage), X1 up Y12 (last stage) and X3 dn Y1 forced to 1 for PULSE_CLK clk
`timescale 1ns/1ps
`default_nettype none
module tb_skew_test;
  localparam real T_CLK = 100.0;
  localparam BAUD_DIV = 16;
  localparam WIN_T = 4;
  localparam N_BYTES = 13;
  localparam N_FRAMES = 6;
  localparam PULSE_CLK = 3;
  localparam PULSE_AT = 5;          // clk after acc rises
  localparam RST_CLK = 40;
  localparam HALF_BIT = BAUD_DIV / 2;
  localparam [7:0] BYTE_X = 8'h00;
  localparam TIMEOUT_CLK = 100000;

  reg clk = 0, rst_n = 0;
  wire tx;
  wire [45:0] nc;
  always #(T_CLK / 2) clk = !clk;

  skew_test_top #(.WIN_T(WIN_T)) dut (.rst_n(rst_n), .uart_tx(tx), .nc(nc));

  // late copy of X3's down chain at Y3 (input of node Y4)
  reg late = 0;
  always @(posedge clk) late <= dut.p.c3y3_dn;

  integer fd, nfr = 0, win = 0;
  reg [8*256-1:0] fname;
  initial begin
    repeat (TIMEOUT_CLK) @(posedge clk);
    $display("TB FAIL: timeout after %0d frames", nfr);
    $finish;
  end
  initial begin
    if (!$value$plusargs("OUT=%s", fname)) fname = "frames.txt";
    fd = $fopen(fname, "w");
    repeat (RST_CLK) @(posedge clk);
    rst_n = 1;
  end

  // fault schedule, stepped by acc
  always @(posedge dut.u.acc) begin
    case (win)
      2: begin
        repeat (PULSE_AT) @(posedge clk);
        force dut.p.c1y5_eu_d = 1'b1;
        repeat (PULSE_CLK) @(posedge clk);
        release dut.p.c1y5_eu_d;
      end
      3: begin
        force dut.p.c3y4_dn = late;
        @(negedge dut.u.acc);
        release dut.p.c3y4_dn;
      end
      4: begin
        repeat (PULSE_AT) @(posedge clk);
        force dut.p.c7y12_ed_d = 1'b1;
        force dut.p.c1y12_eu_d = 1'b1;
        force dut.p.c3y1_ed_d = 1'b1;
        repeat (PULSE_CLK) @(posedge clk);
        release dut.p.c7y12_ed_d;
        release dut.p.c1y12_eu_d;
        release dut.p.c3y1_ed_d;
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
    $display("TB PASS: %0d frames", nfr);
    $finish;
  end
endmodule
