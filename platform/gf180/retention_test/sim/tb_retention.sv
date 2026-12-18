// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_retention: retention_top (zero-delay cells, random memory contents) driven as pico/ret_run.py does; writes a log
// (+OUT) that sim/check.py checks:
//   M <label> <hex>   the memories' image (frame data order) right before the frame of that step was requested
//   F <label> <hex>   every frame received, labelled with the step it belongs to
//   N <label> <n>     frames received so far
// Steps: reset held (flops x: no write may happen), powerup read, write with a wrong key (dropped), write seed 1 with a
// read command while the write runs (dropped), rst_n pulse (contents kept, counters reset), write seed 2, read.
`timescale 1ns/1ps
`default_nettype none
module tb_retention;
  localparam real T_CLK = 100.0;
  localparam BAUD_DIV = 16;
  localparam HALF_BIT = BAUD_DIV / 2;
  localparam N_BYTES = 3272;
  localparam NRP = 6, NSR = 6, RF_WORDS = 32, SR_WORDS = 512;
  localparam RST_CLK = 200;
  localparam IDLE_CLK = 600000;          // > one frame: a dropped command must not send one
  localparam [7:0] CMD_W = 8'h57, CMD_R = 8'h52, R_KEY = 8'hAD;
  localparam [7:0] SEED1 = 8'h3C, SEED2 = 8'hC3, BAD_KEY = 8'h00;
  localparam TIMEOUT_CLK = 12000000;
  localparam LABEL_W = 8 * 16;

  integer seed = 11;
  reg clk = 0, rst_n = 0, rx = 1;
  wire tx;
  wire [44:0] nc;
  always #(T_CLK / 2) clk = !clk;

  retention_top dut (.rx(rx), .uart_tx(tx), .rst_n(rst_n), .nc(nc));

  integer fd, nfr = 0;
  reg [LABEL_W-1:0] label = "reset";
  reg [8*256-1:0] fname;
  reg [7:0] b;

  task automatic send(input [7:0] v);
    integer j;
    begin
      rx = 0;
      repeat (BAUD_DIV) @(posedge clk);
      for (j = 0; j < 8; j = j + 1) begin
        rx = v[j];
        repeat (BAUD_DIV) @(posedge clk);
      end
      rx = 1;
      repeat (BAUD_DIV) @(posedge clk);
    end
  endtask

  task automatic frames(input integer n);
    integer t;
    begin
      t = nfr + n;
      wait (nfr >= t);
    end
  endtask

`define RFP(U, LO, HI) for (a = 0; a < RF_WORDS; a = a + 1) $fwrite(fd, "%x%x", dut.u.HI.mem[a], dut.u.LO.mem[a]);
`define SRD(S) for (a = 0; a < SR_WORDS; a = a + 1) $fwrite(fd, "%x", dut.u.S.mem[a]);
  task automatic image(input [LABEL_W-1:0] l);
    integer a;
    begin
      $fwrite(fd, "M %0s ", l);
      `RFP(0, rf0, rf1) `RFP(1, rf2, rf3) `RFP(2, rf4, rf5) `RFP(3, rf6, rf7) `RFP(4, rf8, rf9) `RFP(5, rf10, rf11)
      `SRD(sr0) `SRD(sr1) `SRD(sr2) `SRD(sr3) `SRD(sr4) `SRD(sr5)
      $fwrite(fd, "\n");
    end
  endtask
`undef RFP
`undef SRD

  initial begin
    repeat (TIMEOUT_CLK) @(posedge clk);
    $display("TB FAIL: timeout after %0d frames", nfr);
    $finish;
  end

  initial begin
    if (!$value$plusargs("OUT=%s", fname)) fname = "tb.txt";
    fd = $fopen(fname, "w");
    image("start");
    repeat (RST_CLK) @(posedge clk);
    image("powerup");
    rst_n = 1;
    repeat (RST_CLK) @(posedge clk);
    label = "powerup";
    send(CMD_R); send(R_KEY);
    frames(1);
    label = "badkey";
    send(CMD_W); send(SEED1); send(BAD_KEY);
    send(CMD_R); send(8'h00);              // read with a wrong key: dropped too
    repeat (IDLE_CLK) @(posedge clk);
    $fwrite(fd, "N badkey %0d\n", nfr);
    image("badkey");
    send(CMD_R); send(R_KEY);
    frames(1);
    label = "write1";
    send(CMD_W); send(SEED1); send(~SEED1);
    send(CMD_R); send(R_KEY);              // while the write runs: dropped
    frames(1);
    repeat (IDLE_CLK) @(posedge clk);
    $fwrite(fd, "N write1 %0d\n", nfr);
    rst_n = 0;
    repeat (RST_CLK) @(posedge clk);
    rst_n = 1;
    repeat (RST_CLK) @(posedge clk);
    image("after_rst");
    label = "after_rst";
    send(CMD_R); send(R_KEY);
    frames(1);
    label = "write2";
    send(CMD_W); send(SEED2); send(~SEED2);
    frames(1);
    image("read2");
    label = "read2";
    send(CMD_R); send(R_KEY);
    frames(1);
    $fclose(fd);
    $display("TB PASS: %0d frames", nfr);
    $finish;
  end

  // UART receiver: 8N1, LSB first; one line per N_BYTES (count restarts at reset)
  reg [8*N_BYTES-1:0] fr;
  integer nbyte = 0;
  always @(negedge rst_n) nbyte = 0;
  initial forever begin
    @(negedge tx);
    if (rst_n) begin
      repeat (HALF_BIT) @(posedge clk);
      if (tx !== 1'b0) begin
        $display("TB FAIL: start bit");
        $finish;
      end
      b = 8'h00;
      repeat (8) begin
        repeat (BAUD_DIV) @(posedge clk);
        b = {tx, b[7:1]};
      end
      repeat (BAUD_DIV) @(posedge clk);
      if (tx !== 1'b1) begin
        $display("TB FAIL: stop bit");
        $finish;
      end
      fr = {fr[8*(N_BYTES-1)-1:0], b};
      nbyte = nbyte + 1;
      if (nbyte == N_BYTES) begin
        $fwrite(fd, "F %0s %x\n", label, fr);
        nbyte = 0;
        nfr = nfr + 1;
      end
    end
  end
endmodule
