// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_bounce_top: the packaged top st7735_bounce (upstream RTL, real constants) from sw0 release through init + FRAMES
// frames; logs what the Pico captures: 'S <nibble>' per SCK fall with CS low (nibble = {CS, SCK, D/C, MOSI}) and
// 'T seg <clk>' at each segment's last step (init, then body / tail per frame; clk from sw0 high). bounce_model.py
// check compares it with the model. Also runs on the post-synthesis netlist (yosys write_verilog + prims).
//   iverilog -g2012 -o tb sim/tb_bounce_top.sv rtl/*.v && vvp tb +OUT=cap.txt +FRAMES=2
`timescale 1ns/1ps
`default_nettype none
module Global_Clock (output wire CLK);
  assign CLK = tb.clk;
endmodule

module WARMBOOT (input wire SLOT0, SLOT1, SLOT2, SLOT3, BOOT, output wire RESET);
  assign RESET = tb.por;
endmodule

module tb;
  localparam HALF_NS = 100;               // 5 MHz
  localparam POR_CLKS = 4;
  localparam SEG_INIT = 17 * 8 + 8;       // start-up bytes + RAMWR
  localparam BODY = (160 * 128 - 1) * 16;  // pixels 0..20478
  localparam TAIL = 16 + 8 + 8;            // last pixel, NOP, RAMWR
  localparam MAX_CLKS = 8_000_000;
  reg clk = 0, por = 1, sw0 = 0;
  always #HALF_NS clk = ~clk;

  wire sclk, mosi, cs, dc, trst;
  wire [5:0] rgb;
  st7735_bounce dut (.sw0(sw0), .tft2_sclk(sclk), .tft2_mosi(mosi), .tft2_cs(cs), .tft2_dc(dc), .tft2_rst(trst),
    .rgb0_r(rgb[0]), .rgb0_g(rgb[1]), .rgb0_b(rgb[2]), .rgb1_r(rgb[3]), .rgb1_g(rgb[4]), .rgb1_b(rgb[5]));

  integer fd, frames, n = 0, seg = 0, next_end = SEG_INIT, clks = 0, t0 = 0, errors = 0;
  always @(posedge clk) clks <= clks + 1;

  always @(negedge sclk) if (sw0 && !cs) begin
    $fdisplay(fd, "S %h", {cs, sclk, dc, mosi});
    n = n + 1;
    if (n == next_end) begin
      $fdisplay(fd, "T seg %0d", clks - t0);
      seg = seg + 1;
      next_end = next_end + (seg % 2 ? BODY : TAIL);
    end
    if (seg == 1 + 2 * frames) begin
      if (trst !== 1'b1) begin $display("tft_rst not released"); errors = errors + 1; end
      $fclose(fd);
      if (errors) $display("TB FAIL"); else $display("TB PASS: %0d steps, %0d clk", n, clks - t0);
      $finish;
    end
  end

  reg [8*256-1:0] out;
  initial begin
    if (!$value$plusargs("OUT=%s", out)) out = "cap.txt";
    if (!$value$plusargs("FRAMES=%d", frames)) frames = 2;
    fd = $fopen(out, "w");
    repeat (POR_CLKS) @(negedge clk);
    por = 0;
    repeat (POR_CLKS) @(negedge clk);
    if (trst !== 1'b0 || cs !== 1'b1) begin $display("in reset: tft_rst %b cs %b", trst, cs); errors = errors + 1; end
    t0 = clks;
    sw0 = 1;
    repeat (MAX_CLKS) @(posedge clk);
    $display("TB FAIL: timeout, %0d steps", n);
    $finish;
  end
endmodule
