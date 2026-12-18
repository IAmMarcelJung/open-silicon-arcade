// CCX multiply unit for FazyRV ExoTiny (CHUNKSIZE 4), bit-serial signed shift-add, hand-mapped onto the
// FABulous LUT4_HA carry chain: ~1 LC per product bit.
// sel=1: FIXMUL (a*b)>>16 (signed, product bits 47:16); sel=0: MUL low 32 bits (signed == unsigned).
// Protocol: req high with operand chunk 0, chunks 0..7 LSB first on consecutive clocks; result chunks 0..7
// LSB first, resp high with the last chunk. Latency is free (CPU waits for resp).
//
// Slice k (k = 0..XLEN, k = XLEN is the sign extension): I1 = hi[k], I2 = a[k], I3 = add_en, Ci = chain.
// O = add_en ? hi[k] + a[k] + Ci : hi[k]; the carry is computed either way but unused when add_en = 0.
// {hi, lo} <= {O[XLEN:1], O[0], lo[XLEN-1:1]} is one step: add-and-shift (multiplier bit lo[0] = 1),
// plain arithmetic shift (lo[0] = 0, or the FIXMUL alignment steps).
// Last multiplier bit (weight -2^31): a is inverted in place one step earlier and the chain starts with Ci = 1.
//
// No clock enables, no sync resets (an 8-LC tile shares ONE SR and ONE EN net; the placer does not model it):
// every register updates every clock. hi shifts right with zero fill outside MUL (top slice I1 gated), so it is 0
// after XLEN non-MUL clocks: LOAD (8) + OUT (8) + the CPU's next fetch (>= 22) guarantee that (sim assertion).
// a and lo shift in operand chunks whenever they are not multiplying; loading and result output are that shift.
`default_nettype none

module ccx_mul #(
  parameter int CHUNK    = 4,
  parameter int XLEN     = 32,
  parameter int FRACBITS = 16
) (
  input  wire             clk,
  input  wire             rst,        // active high, synchronous
  input  wire             req,
  input  wire             sel,
  input  wire [CHUNK-1:0] rs_a,
  input  wire [CHUNK-1:0] rs_b,
  output wire [CHUNK-1:0] res,
  output wire             resp
);
  localparam int CHUNKS     = XLEN / CHUNK;
  localparam int CW         = $clog2(XLEN + FRACBITS);
  localparam int LAST_ADD   = XLEN - 1;
  localparam int FIX_STEPS  = XLEN + FRACBITS;   // FIXMUL: 16 extra shift steps -> lo = product[47:16]
  // O = I3 ? I0^I1^I2 : I1 with I0 = Ci (I0MUX); INIT index = {I3, I2, I1, I0}
  localparam logic [15:0] SLICE_INIT = 16'h96CC;

  typedef enum logic [1:0] {IDLE, LOAD, MUL, OUT} state_t;
  state_t state;

  logic [XLEN-1:0] a, hi, lo;
  logic [CW-1:0]   cnt;
  logic            fix;
  wire  [XLEN:0]   o;
  wire  [XLEN+1:0] carry;
  wire             in_add = (cnt <= CW'(LAST_ADD));
  wire             in_mul = (state == MUL);
  wire             add_en = lo[0] & in_add & in_mul;
  wire             hi_top = hi[XLEN-1] & in_mul;      // sign extension in MUL, zero fill otherwise
  wire             ci_sub = (cnt == CW'(LAST_ADD));
  wire             mul_end = (cnt == (fix ? CW'(FIX_STEPS - 1) : CW'(LAST_ADD)));

  assign res  = lo[CHUNK-1:0];
  assign resp = (state == OUT) && (cnt == CW'(CHUNKS - 1));

  LUT4_HA #(.INIT(16'b0), .I0MUX(1'b1)) i_carry_start (
    .I0(), .I1(ci_sub), .I2(ci_sub), .I3(), .Ci(), .O(), .Co(carry[0]));   // Co = I1 (as yosys' carry_start)

  genvar k;
  generate for (k = 0; k <= XLEN; k++) begin : g_slice
    localparam int B = (k < XLEN) ? k : XLEN - 1;
    LUT4_HA #(.INIT(SLICE_INIT), .I0MUX(1'b1)) i_slice (
      .I0(), .I1((k < XLEN) ? hi[B] : hi_top), .I2(a[B]), .I3(add_en), .Ci(carry[k]), .O(o[k]), .Co(carry[k+1]));
  end endgenerate

  // datapath: every clock
  always_ff @(posedge clk) begin
    hi <= o[XLEN:1];
    if (in_mul) begin
      lo <= {o[0], lo[XLEN-1:1]};
      if (cnt == CW'(LAST_ADD - 1)) a <= ~a;
    end else begin
      lo <= {rs_b, lo[XLEN-1:CHUNK]};   // operand load (IDLE/LOAD) = result output (OUT)
      a  <= {rs_a, a[XLEN-1:CHUNK]};
    end
  end

  // control
  always_ff @(posedge clk) begin
    cnt <= cnt + 1'b1;
    if (rst) state <= IDLE;
    else case (state)
      IDLE: begin
        fix <= sel;
        cnt <= CW'(1);
        if (req) state <= LOAD;
      end
      LOAD: if (cnt == CW'(CHUNKS - 1)) begin cnt <= '0; state <= MUL; end
      MUL:  if (mul_end) begin cnt <= '0; state <= OUT; end
      OUT:  if (resp) state <= IDLE;
    endcase
  end

`ifdef SIM
  always @(posedge clk) if (!rst && state == LOAD && cnt == CW'(CHUNKS - 1) && hi !== '0)
    $error("ccx_mul: hi not cleared at MUL start (req too soon after the previous resp)");
`endif
endmodule
