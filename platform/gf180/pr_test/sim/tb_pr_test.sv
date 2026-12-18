// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_pr_test: run pr_test, pulse cfg_busy (BUSY_AT, BUSY_CLKS) NLOADS times, write the received UART bytes (hex) to +OUT.
`timescale 1ns/1ps
`default_nettype none
module tb_pr_test;
  parameter VARIANT = 0;
  localparam BAUD_DIV = 16;
  localparam CLK_NS = 10;
  localparam RST_CLKS = 5;
  localparam FRAMES = 40;
  localparam FRAME_CLKS = 16384;
  localparam BUSY_AT = 3 * FRAME_CLKS + 777;   // first busy pulse, clk after reset
  localparam BUSY_CLKS = 1234;
  localparam BUSY_GAP = 5 * FRAME_CLKS;
  localparam NLOADS = 3;
  localparam DATA_BITS = 8;

  reg clk = 0, rst_n = 0, busy = 0;
  wire tx;
  always #(CLK_NS / 2) clk = ~clk;
  pr_test #(.VARIANT(VARIANT)) dut (.clk(clk), .rst_n(rst_n), .cfg_busy(busy), .uart_tx(tx));

  integer fd, k, j, n;
  reg [7:0] b;
  reg [1023:0] out;
  initial begin
    if (!$value$plusargs("OUT=%s", out)) out = "uart.hex";
    fd = $fopen(out, "w");
    repeat (RST_CLKS) @(posedge clk);
    rst_n = 1;
    repeat (BUSY_AT) @(posedge clk);
    for (j = 0; j < NLOADS; j = j + 1) begin
      busy = 1;
      repeat (BUSY_CLKS) @(posedge clk);
      busy = 0;
      repeat (BUSY_GAP) @(posedge clk);
    end
  end
  // UART RX: sample mid-bit
  initial begin
    n = 0;
    forever begin
      @(negedge tx);
      repeat (BAUD_DIV / 2) @(posedge clk);
      for (k = 0; k < DATA_BITS; k = k + 1) begin
        repeat (BAUD_DIV) @(posedge clk);
        b[k] = tx;
      end
      repeat (BAUD_DIV) @(posedge clk);
      $fdisplay(fd, "%02x", b);
      n = n + 1;
    end
  end
  initial begin
    #(CLK_NS * FRAME_CLKS * FRAMES);
    $fclose(fd);
    $finish;
  end
endmodule
