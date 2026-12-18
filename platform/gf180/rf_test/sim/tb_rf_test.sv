// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_rf_test: rf_test core + UART receiver (bytes -> +OUT file, one hex byte per line) + fault injection.
// +FAULT=<n> +T=<tile> +U=<tile>: 0 none, 1 dead W_en, 2 W_en stuck 1, 3 W_en of T = W_en of U, 4 AD0 stuck 0,
// 5 BD3 stuck 1, 6 W_ADR4 stuck 0. +WINS=<n>: frames to wait for.
`timescale 1ns/1ps
module tb_rf_test;
  parameter AREG = 0, BREG = 0, DUMP = 0;
  localparam BAUD_DIV = 16;
  localparam WIN_LOG2 = 0;
  localparam real T_CLK = 100.0;          // 10 MHz
  localparam BITS = 8;
  localparam RST_CLKS = 10;
  localparam F_NONE = 0, F_DEAD = 1, F_ON = 2, F_SWAP = 3, F_AD0 = 4, F_BD3 = 5, F_WA4 = 6;
  localparam TIMEOUT_CLKS = 4000000;

  reg clk = 0, rst_n = 0;
  always #(T_CLK / 2) clk = ~clk;
  wire uart_tx;
  rf_test #(.AREG(AREG), .BREG(BREG), .DUMP(DUMP), .BAUD_DIV(BAUD_DIV), .WIN_LOG2(WIN_LOG2)) dut (
    .clk(clk), .rst_n(rst_n), .uart_tx(uart_tx));

  integer fault = F_NONE, ft = 0, fu = 0, wins = 3, fd, i;
  reg [8*256-1:0] out;
  wire swap_src = dut.wen[fu];
  reg [7:0] b, prev;

`define FALL(stmt_for) \
  case (ft) 0: stmt_for(0) 1: stmt_for(1) 2: stmt_for(2) 3: stmt_for(3) 4: stmt_for(4) 5: stmt_for(5) \
            6: stmt_for(6) 7: stmt_for(7) 8: stmt_for(8) 9: stmt_for(9) 10: stmt_for(10) 11: stmt_for(11) endcase
`define F_DEAD_(n) force dut.rf``n.W_en = 1'b0;
`define F_ON_(n)   force dut.rf``n.W_en = 1'b1;
`define F_SWAP_(n) force dut.rf``n.W_en = swap_src;
`define F_AD0_(n)  force dut.rf``n.AD0 = 1'b0;
`define F_BD3_(n)  force dut.rf``n.BD3 = 1'b1;
`define F_WA4_(n)  force dut.rf``n.W_ADR4 = 1'b0;

  initial begin
    if (!$value$plusargs("OUT=%s", out)) out = "uart.hex";
    void'($value$plusargs("FAULT=%d", fault));
    void'($value$plusargs("T=%d", ft));
    void'($value$plusargs("U=%d", fu));
    void'($value$plusargs("WINS=%d", wins));
    fd = $fopen(out, "w");
    case (fault)
      F_DEAD: `FALL(`F_DEAD_)
      F_ON:   `FALL(`F_ON_)
      F_SWAP: `FALL(`F_SWAP_)
      F_AD0:  `FALL(`F_AD0_)
      F_BD3:  `FALL(`F_BD3_)
      F_WA4:  `FALL(`F_WA4_)
      default: ;
    endcase
    repeat (RST_CLKS) @(posedge clk);
    rst_n = 1;
  end

  // UART receiver: sample mid-bit
  initial begin
    prev = 0;
    forever begin
      @(negedge uart_tx);
      repeat (BAUD_DIV / 2) @(posedge clk);
      for (i = 0; i < BITS; i = i + 1) begin
        repeat (BAUD_DIV) @(posedge clk);
        b[i] = uart_tx;
      end
      repeat (BAUD_DIV) @(posedge clk);
      if (uart_tx !== 1'b1) $display("TB: framing error");
      $fdisplay(fd, "%02x", b);
    end
  end

  localparam END_CLKS = 4 * BAUD_DIV;
  always @(posedge clk)
    if (dut.win == wins && !dut.busy) begin repeat (END_CLKS) @(posedge clk); $fclose(fd); $finish; end

  initial begin
    repeat (TIMEOUT_CLKS) @(posedge clk);
    $display("TB: TIMEOUT"); $fclose(fd); $finish;
  end
endmodule
