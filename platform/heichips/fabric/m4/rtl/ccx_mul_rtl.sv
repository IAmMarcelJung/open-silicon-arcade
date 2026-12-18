// CCX multiply unit for FazyRV ExoTiny (CHUNKSIZE 4), bit-serial signed shift-add, sized for the 288-LC fabric.
// sel=1: FIXMUL (a*b)>>16 (signed, product bits 47:16); sel=0: MUL low 32 bits (signed == unsigned).
// Protocol: req high with operand chunk 0, chunks 0..7 LSB first on consecutive clocks; result chunks 0..7
// LSB first, resp high with the last chunk. Latency is free (CPU waits for resp).
// Datapath: one 34-bit adder (add/sub via XOR + carry-in); load, FIXMUL alignment and output all use the same
// {hi,lo} >> CHUNK shift, so each lo bit has only two sources.
`default_nettype none

module ccx_mul_rtl #(
  parameter int CHUNK    = 4,
  parameter int XLEN     = 32,
  parameter int FRACBITS = 16
) (
  input  wire             clk,
  input  wire             rst,        // active high, synchronous (maps to FF SR pins)
  input  wire             req,
  input  wire             sel,
  input  wire [CHUNK-1:0] rs_a,
  input  wire [CHUNK-1:0] rs_b,
  output wire [CHUNK-1:0] res,
  output wire             resp
);
  localparam int CHUNKS     = XLEN / CHUNK;
  localparam int FIX_SHIFTS = FRACBITS / CHUNK;   // alignment shifts before a FIXMUL result
  localparam int CW         = $clog2(XLEN);

  typedef enum logic [1:0] {IDLE, LOAD, MUL, SHIFT} state_t;
  state_t state;

  logic [XLEN-1:0] a, hi, lo;       // multiplicand, product high / low (low starts as multiplier b)
  logic [CW-1:0]   cnt;
  logic            fix;
  wire             last = (cnt == CW'(XLEN - 1));
  // add a for multiplier bits 0..30, subtract for bit 31 (weight -2^31): hi + (a' ^ sub) + sub
  wire             sub    = lo[0] & last;
  wire [XLEN:0]    opnd   = (lo[0] ? {a[XLEN-1], a} : '0) ^ {(XLEN+1){sub}};
  wire [XLEN+1:0]  sum_ci = {hi[XLEN-1], hi, 1'b1} + {opnd, sub};
  wire [XLEN:0]    sum    = sum_ci[XLEN+1:1];
  wire [CW-1:0]    out_last = fix ? CW'(FIX_SHIFTS + CHUNKS - 1) : CW'(CHUNKS - 1);

  assign res  = lo[CHUNK-1:0];
  assign resp = (state == SHIFT) && (cnt == out_last);

  always_ff @(posedge clk) begin
    if (rst) state <= IDLE;
    else case (state)
      IDLE: if (req) begin
        a     <= {rs_a, a[XLEN-1:CHUNK]};
        lo    <= {rs_b, lo[XLEN-1:CHUNK]};
        hi    <= '0;
        fix   <= sel;
        cnt   <= CW'(1);
        state <= LOAD;
      end
      LOAD: begin
        a   <= {rs_a, a[XLEN-1:CHUNK]};
        lo  <= {rs_b, lo[XLEN-1:CHUNK]};
        cnt <= cnt + 1'b1;
        if (cnt == CW'(CHUNKS - 1)) begin cnt <= '0; state <= MUL; end
      end
      MUL: begin
        hi  <= sum[XLEN:1];
        lo  <= {sum[0], lo[XLEN-1:1]};
        cnt <= cnt + 1'b1;
        if (last) begin cnt <= '0; state <= SHIFT; end
      end
      SHIFT: begin                  // FIXMUL: FIX_SHIFTS alignment steps, then CHUNKS output chunks
        {hi, lo} <= {hi, lo} >> CHUNK;
        cnt <= cnt + 1'b1;
        if (resp) state <= IDLE;
      end
    endcase
  end
endmodule
