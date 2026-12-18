// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_osc_test: osc_test RTL with a short window. probe[0] = asynchronous square wave (SQ_PERIOD, not a multiple of
// the clock), probe[1] = constant 1. Decodes the UART and checks every full window: seq steps by one, probe 0
// rise = window * T_CLK / SQ_PERIOD (+-1) and high ~ half, probe 1 rise 0 and high = window. rnd (kick LFSR): seed
// in reset, then RND_MIN_DISTINCT of the 2^NRND values within RND_CLKS clk.
`timescale 1ns/1ps
`default_nettype none
module tb_osc_test;
  localparam real T_CLK = 100.0;
  localparam real SQ_PERIOD = 1000.3;
  localparam WIN_LOG2 = 11;
  localparam WIN = 1 << WIN_LOG2;
  localparam BAUD_DIV = 16;
  localparam N_BYTES = 12;
  localparam N_FRAMES = 6;
  localparam HIGH_TOL = 12;     // clk: square wave duty seen through whole clk periods
  localparam RISE_TOL = 1;
  localparam NRND = 9;
  localparam [NRND-1:0] RND_SEED = 9'h0E1;   // osc_test SEED 16'hACE1, low bits
  localparam RND_CLKS = 1000;
  localparam RND_MIN_DISTINCT = 400;

  reg clk = 0, rst_n = 0, sq = 0;
  wire [1:0] sampled;
  wire tx;
  wire [NRND-1:0] rnd;
  reg [(1<<NRND)-1:0] seen = 0;
  integer distinct = 0, rnd_clk = 0;
  always #(T_CLK / 2) clk = !clk;
  always #(SQ_PERIOD / 2) sq = !sq;

  osc_test #(.NPROBE(2), .BAUD_DIV(BAUD_DIV), .WIN_LOG2(WIN_LOG2), .NRND(NRND)) dut (
    .clk(clk), .rst_n(rst_n), .probe({1'b1, sq}), .sampled(sampled), .uart_tx(tx), .rnd(rnd));

  always @(posedge clk)
    if (rst_n && rnd_clk < RND_CLKS) begin
      rnd_clk <= rnd_clk + 1;
      if (!seen[rnd]) distinct = distinct + 1;
      seen[rnd] <= 1'b1;
    end

  reg [7:0] fr [0:N_BYTES-1];
  integer nb = 0, nf = 0, errs = 0, i, prev_seq = -1;
  integer want_rise;
  task automatic rx_byte(output reg [7:0] b);
    integer k;
    begin
      @(negedge tx);
      repeat (BAUD_DIV / 2) @(posedge clk);
      for (k = 0; k < 8; k++) begin
        repeat (BAUD_DIV) @(posedge clk);
        b[k] = tx;
      end
      repeat (BAUD_DIV) @(posedge clk);
    end
  endtask

  function integer le16(input integer o);
    le16 = fr[o] | (fr[o + 1] << 8);
  endfunction

  initial begin
    reg [7:0] b;
    want_rise = $rtoi(WIN * T_CLK / SQ_PERIOD);
    repeat (5) @(posedge clk);
    #1 if (rnd != RND_SEED) begin
      $display("rnd %03x in reset, want %03x", rnd, RND_SEED);
      errs++;
    end
    rst_n = 1;
    while (nf < N_FRAMES) begin
      rx_byte(b);
      if (nb == 0 && b != 8'hA5) continue;
      fr[nb] = b;
      nb++;
      if (nb == N_BYTES) begin
        nb = 0;
        if (fr[N_BYTES-1] != 8'h5A) begin
          $display("bad trailer %02x", fr[N_BYTES-1]);
          errs++;
        end
        $display("seq %0d | sq rise %0d high %0d | const rise %0d high %0d", le16(1), le16(3), le16(5), le16(7),
                 le16(9));
        if (prev_seq >= 0) begin       // first frame: window started at reset release
          if (le16(1) != prev_seq + 1) errs++;
          if (le16(3) < want_rise - RISE_TOL || le16(3) > want_rise + RISE_TOL) errs++;
          if (le16(5) < WIN / 2 - HIGH_TOL || le16(5) > WIN / 2 + HIGH_TOL) errs++;
          if (le16(7) != 0 || le16(9) != WIN) errs++;
        end
        prev_seq = le16(1);
        nf++;
      end
    end
    if (distinct < RND_MIN_DISTINCT) begin
      $display("rnd: %0d distinct values in %0d clk", distinct, RND_CLKS);
      errs++;
    end
    if (errs) $display("TB FAIL (%0d errors)", errs);
    else $display("TB PASS (%0d frames, want sq rise %0d, rnd %0d distinct)", nf, want_rise, distinct);
    $finish;
  end
endmodule
