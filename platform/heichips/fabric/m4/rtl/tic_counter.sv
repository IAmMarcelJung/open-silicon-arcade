// Doom tic counter for ExoTiny GPI (CONF MIN has no CSRs): TICW-bit counter at TIC_HZ, software unwraps it.
`default_nettype none

module tic_counter #(
  parameter int CLK_HZ = 50_000_000,
  parameter int TIC_HZ = 35,
  parameter int TICW   = 6
) (
  input  wire            clk,
  input  wire            rst,        // active high, synchronous (maps to FF SR pins)
  output logic [TICW-1:0] tic
);
  localparam int DIV = CLK_HZ / TIC_HZ;
  localparam int PW  = $clog2(DIV);
  logic [PW-1:0] pre;

  // down-counter reloads a constant, so only rst clears FFs (GBUF reset reaches FF SR pins only)
  wire tc = (pre == '0);
  always_ff @(posedge clk) begin
    if (rst)     pre <= '0;
    else         pre <= tc ? PW'(DIV - 1) : pre - 1'b1;
  end
  always_ff @(posedge clk) begin
    if (rst)     tic <= '0;
    else if (tc) tic <= tic + 1'b1;
  end
endmodule
