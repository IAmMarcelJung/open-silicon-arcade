// tic_counter unit test: small CLK_HZ so a tic is DIV clocks; checks reset value, period and wrap.
`timescale 1ns / 1ps
`default_nettype none

module tic_tb;
  localparam int TIC_HZ  = 35;
  localparam int DIV     = 10;
  localparam int CLK_HZ  = TIC_HZ * DIV;
  localparam int TICW    = 6;
  localparam int TICS    = 2 * (1 << TICW) + 3;  // run past two wraps
  localparam int RST_CLK = 3;

  logic clk = 1'b0, rst = 1'b1;
  wire [TICW-1:0] tic;
  int errors = 0;
  int n;
  logic [TICW-1:0] prev;

  tic_counter #(.CLK_HZ(CLK_HZ), .TIC_HZ(TIC_HZ), .TICW(TICW)) dut (.clk(clk), .rst(rst), .tic(tic));

  always #5 clk = ~clk;

  initial begin
    repeat (RST_CLK) @(posedge clk);
    #1 rst = 1'b0;
    if (tic !== '0) begin $display("ERROR reset tic=%0d", tic); errors++; end
    // first tic one clock after reset (pre == 0), then every DIV clocks
    for (int t = 1; t <= TICS; t++) begin
      n = 0;
      prev = tic;
      do begin @(posedge clk); #1 n++; end while (tic == prev && n <= DIV);
      if (tic !== TICW'(t)) begin $display("ERROR tic=%0d want %0d", tic, TICW'(t)); errors++; end
      if (t > 1 && n != DIV) begin $display("ERROR period %0d want %0d at tic %0d", n, DIV, t); errors++; end
    end
    if (errors == 0) $display("TIC PASS (%0d tics, period %0d)", TICS, DIV);
    else $display("TIC FAIL %0d errors", errors);
    $finish;
  end
endmodule
