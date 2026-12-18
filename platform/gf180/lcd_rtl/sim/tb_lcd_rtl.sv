// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_lcd_rtl: lcd_rtl_top (+ Doom's gf_periph) with short waits; logs every LCD byte, LCD reset edge and UART byte to
// +OUT (check.py compares with lcd_rtl_model.py). Checks here: debug mirror = LCD pins, CS low, unused pads high-Z.
//   iverilog -g2012 -P tb.WAIT_PRE=2 -o tb sim/tb_lcd_rtl.sv rtl/lcd_rtl_top.sv rtl/lcd_rtl_seq.sv <gf_periph.sv>
//   vvp tb +OUT=cap.txt +REPORTS=4
`timescale 1ns/1ps
`default_nettype none
module Global_Clock (output wire CLK);
  assign CLK = tb.clk;
endmodule

module IO_1_bidirectional_frame_config_pass (inout wire PAD, input wire T);   // unused pads only
  assign PAD = T ? 1'bz : 1'b0;
endmodule

module GF_SRAM_512x8 (   // synchronous read; q holds while CEN = 1
  input wire A0, A1, A2, A3, A4, A5, A6, A7, A8,
  input wire WEN0, WEN1, WEN2, WEN3, WEN4, WEN5, WEN6, WEN7,
  input wire D0, D1, D2, D3, D4, D5, D6, D7,
  input wire GWEN, CEN,
  output wire Q0, Q1, Q2, Q3, Q4, Q5, Q6, Q7);
  localparam DEPTH = 512;
  reg [7:0] mem [0:DEPTH-1];
  reg [7:0] q;
  wire [8:0] a = {A8, A7, A6, A5, A4, A3, A2, A1, A0};
  wire [7:0] d = {D7, D6, D5, D4, D3, D2, D1, D0};
  wire [7:0] wen = {WEN7, WEN6, WEN5, WEN4, WEN3, WEN2, WEN1, WEN0};
  assign {Q7, Q6, Q5, Q4, Q3, Q2, Q1, Q0} = q;
  always @(posedge tb.clk) if (!CEN) begin
    if (!GWEN) begin
      mem[a] <= (mem[a] & wen) | (d & ~wen);
      q <= 8'bx;
    end else q <= mem[a];
  end
endmodule

module tb;
  parameter WAIT_PRE = 2;
  localparam N_NC = 38, BAUD_DIV = 16, BYTE_BITS = 8, PIXELS = 320 * 240;
  localparam HALF = 5;                      // ns
  localparam RST_CLKS = 20;
  localparam TIMEOUT_CLKS = 64'd40_000_000;
  reg clk = 1'b0, rst_n = 1'b0;
  always #HALF clk = ~clk;

  wire sck, sdo, dc, cs_n, lrst_n, dsck, dsdo, dsel, tx;
  wire [N_NC-1:0] nc;
  lcd_rtl_top #(.WAIT_PRE(WAIT_PRE)) dut (
    .lcd_sck(sck), .lcd_sdo(sdo), .lcd_dc(dc), .lcd_cs_n(cs_n), .lcd_rst_n(lrst_n), .cpu_rst_n(rst_n),
    .dbg_sck(dsck), .dbg_sdo(dsdo), .dbg_sel(dsel), .uart_tx(tx), .nc(nc));

  localparam REPORT_BYTES = 5;
  integer fd, errors = 0, want = 3, nbit = 0, nbytes = 0, ubytes = 0;
  string out;
  reg [63:0] cyc = 0;
  reg [7:0] sh;
  reg [BYTE_BITS-1:0] ub;
  always @(posedge clk) cyc <= cyc + 1;

  // LCD bytes (mode 0: sample at SCK rise)
  always @(posedge sck) begin
    if (cs_n !== 1'b0) begin errors++; $display("FAIL SCK rise with CS# %b", cs_n); end
    sh = {sh[6:0], sdo};
    nbit++;
    if (nbit == BYTE_BITS) begin
      $fdisplay(fd, "B %0d %0d %02x", cyc, dc, sh);
      nbit = 0; nbytes++;
    end
  end
  always @(lrst_n) $fdisplay(fd, "R %0d %0d", cyc, lrst_n);
  always @(posedge clk)
    if ({dsck, dsdo, dsel} !== {sck, sdo, cs_n}) begin errors++; $display("FAIL debug mirror"); end

  // UART 8N1 at clk / BAUD_DIV
  integer i;
  initial begin
    @(posedge rst_n);
    forever begin
      @(negedge tx);
      repeat (BAUD_DIV / 2) @(posedge clk);
      if (tx !== 1'b0) begin errors++; $display("FAIL UART start bit"); end
      for (i = 0; i < BYTE_BITS; i++) begin
        repeat (BAUD_DIV) @(posedge clk);
        ub[i] = tx;
      end
      repeat (BAUD_DIV) @(posedge clk);
      if (tx !== 1'b1) begin errors++; $display("FAIL UART stop bit"); end
      $fdisplay(fd, "U %0d %02x", cyc, ub);
      ubytes++;
      if (ubytes % REPORT_BYTES == 0) $display("report %0d at clk %0d (%0d LCD bytes)", ubytes / REPORT_BYTES, cyc, nbytes);
    end
  end

  initial begin
    if (!$value$plusargs("OUT=%s", out)) out = "cap.txt";
    void'($value$plusargs("REPORTS=%d", want));
    fd = $fopen(out, "w");
    $fdisplay(fd, "W %0d", PIXELS << WAIT_PRE);   // start-up wait, clk
    repeat (RST_CLKS) @(posedge clk);
    if (lrst_n !== 1'b0 || tx !== 1'b1) begin errors++; $display("FAIL in reset: LCD reset %b, UART %b", lrst_n, tx); end
    rst_n = 1'b1;
    fork
      wait (ubytes >= want * REPORT_BYTES);
      begin
        while (cyc < TIMEOUT_CLKS) @(posedge clk);
        errors++; $display("FAIL timeout");
      end
    join_any
    repeat (BAUD_DIV) @(posedge clk);
    if (nc !== {N_NC{1'bz}}) begin errors++; $display("FAIL nc %b", nc); end
    $fdisplay(fd, "E %0d", errors);
    $fclose(fd);
    if (errors) $display("TB FAIL (%0d)", errors); else $display("TB PASS");
    $finish;
  end
endmodule
