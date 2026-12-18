// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// loopsw_ctrl: commands from the Pico, RegFile write port and port-A readback, ruler windows, UART frames
// (README.md "Frame", pico/loopsw_map.py).
// Timing classes (tools/loopsw_model.py): flops without enable change every clk (synchronisers, bc, tick_pre, tick,
// rx bit clock rbc / rsmp / rbusy, strobes, k_* = conditions of slow state, en_* = registered enables). Every flop
// with an enable (slow state) loads only on a strobe that comes at most once per BAUD_DIV clk, and its output is used
// only at such a strobe at least BAUD_DIV clk later: paths from it have BAUD_DIV clk. Fast paths: one or two LUTs.
// rst is quasi-static (rst_n held >= 2 BAUD_DIV clk; after its release nothing moves before the first tick or rx
// edge), so its paths count as BAUD_DIV clk too: a flop that sees the release a clk late does no harm.
// RX (8N1, baud = clk / BAUD_DIV, 16x oversampled): CMD_WRITE then RF_WORDS bytes = the words (low nibble) of
// addresses 0 .. 31, one write each (wa/wd set, then W_en high for one clk at the next tick but one);
// CMD_CFG | {pen, psel}.
// Window = 2^WIN_T ticks: at its end clr copies the stickies (q_*) and clears them, then one frame, one bit per tick:
//   A5 | seq | {pen, psel, writes[5:0]} | near[7:0] near[11:8] | far[7:0] far[11:8] | 32 x {0, word} | xor | 5A
// seq = number of the window the stickies come from (window 0 starts at the reset release: stale, dropped).
`default_nettype none
module loopsw_ctrl #(
  parameter NTAP = 12,
  parameter BAUD_DIV = 16,       // a power of 2
  parameter WIN_T = 11           // window = 2^WIN_T ticks
) (
  input  wire            clk,
  input  wire            rst_n,      // low = reset (synchronised here; hold it >= 2 BAUD_DIV clk)
  input  wire            rx,
  output reg             uart_tx,
  output reg             rst,        // synchronised reset, registered
  output reg             clr,        // stickies copied and cleared (window end; every clk in reset)
  input  wire [NTAP-1:0] stk_near,
  input  wire [NTAP-1:0] stk_far,
  output reg  [4:0]      wa,         // RegFile write port
  output reg  [3:0]      wd,
  output reg             wen_q,
  output reg  [4:0]      ra,         // RegFile port A (registered read)
  input  wire [3:0]      ad,
  output reg             psel,
  output reg             pen
);
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A;
  localparam [7:0] CMD_WRITE = 8'h57;
  localparam [5:0] CMD_CFG_HI = 6'h18;            // CMD_CFG = 0x60 = {CMD_CFG_HI, pen, psel}
  localparam RF_WORDS = 32;
  localparam N_BYTES = 41;
  localparam IW = 6;
  localparam [IW-1:0] IDX_SEQ = 1, IDX_STATUS = 2, IDX_N0 = 3, IDX_N1 = 4, IDX_F0 = 5, IDX_F1 = 6, IDX_RAM = 7,
                      IDX_CHK = IDX_RAM + RF_WORDS, IDX_LAST = N_BYTES - 1;
  localparam STK_W = 16;
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_PRE = BAUD_DIV - 2;    // tick high in the clk where bc = BAUD_DIV - 1
  localparam RX_LAG = 3;                          // clk from the rx edge to rbc = 0 (synchroniser, start detect)
  localparam [BCW-1:0] RX_MID = BAUD_DIV / 2 - RX_LAG;   // rxd sampled about mid-bit
  localparam NBW = 4;
  localparam [NBW-1:0] NB_STOP = 9;

  // every clk: counters, strobes, conditions of the slow state (k_*), registered enables (en_*)
  localparam [BCW-1:0] BC_PRE2 = BAUD_DIV - 3;   // tick_pre high in the clk before tick
  reg [1:0] rs, rxs;
  reg [BCW-1:0] bc, rbc;
  reg tick_pre, tick, rbusy, rsmp, rvalid;
  reg k_zero, k_stop, k_data, k_wr, k_cw, k_cfg, k_lastw, k_end, k_start, k_chk, k_last;
  reg wr_v, cw_v, cfg_v, en_bit, en_end, en_start;
  reg [NBW-1:0] rbn;
  reg [WIN_T-1:0] wt;
  reg [7:0] rsh;
  reg wgo, sending, pend;
  reg [NBW-1:0] nb;
  reg [IW-1:0] idx;
  localparam WPW = 6;
  localparam [WPW-1:0] WP_IDLE = RF_WORDS;
  reg [WPW-1:0] wptr;
  wire rxd = rxs[1];
  always @(posedge clk) begin
    rs <= {rs[0], rst_n};
    rst <= !rs[1];
    rxs <= {rxs[0], rx};
    bc <= rst ? {BCW{1'b0}} : bc + 1'b1;
    tick_pre <= !rst && bc == BC_PRE2;
    tick <= tick_pre;
    clr <= rst || (tick && &wt);
    rbc <= rbusy ? rbc + 1'b1 : {BCW{1'b0}};
    rsmp <= rbusy && rbc == RX_MID;
    if (rst) rbusy <= 1'b0;
    else if (!rbusy) rbusy <= !rxd;
    else if (rsmp && ((k_zero && rxd) || k_stop)) rbusy <= 1'b0;   // start glitch or stop bit: idle
    k_zero <= rbn == 0;
    k_stop <= rbn == NB_STOP;
    k_data <= rbn != 0 && rbn != NB_STOP;
    k_wr <= !wptr[WPW-1];
    k_cw <= rsh == CMD_WRITE;
    k_cfg <= rsh[7:2] == CMD_CFG_HI;
    k_lastw <= &wptr[4:0];
    k_end <= sending && nb == NB_STOP;
    k_start <= !sending && pend;
    k_chk <= idx != 0 && idx != IDX_CHK;
    k_last <= idx == IDX_LAST;
    rvalid <= rsmp && k_stop && rxd;                                // framing error: byte dropped
    wr_v <= rvalid && k_wr;
    cw_v <= rvalid && !k_wr && k_cw;
    cfg_v <= rvalid && !k_wr && !k_cw && k_cfg;
    en_bit <= tick_pre && sending;
    en_end <= tick_pre && k_end;
    en_start <= tick_pre && k_start;
    wen_q <= tick && wgo;
  end

  // RX bit counter and shift register: on rsmp
  always @(posedge clk) begin
    if (!rbusy) rbn <= 0;
    else if (rsmp) rbn <= rbn + 1'b1;
    if (rsmp && k_data) rsh <= {rxd, rsh[7:1]};
  end

  // commands; a write pends until the next tick (wgo), W_en at the tick after that
  reg [5:0] wcnt;
  reg wpend;
  always @(posedge clk) begin
    if (rst) begin
      wptr <= WP_IDLE;
      wcnt <= 0;
      psel <= 1'b0;
      pen <= 1'b0;
      wpend <= 1'b0;
      wgo <= 1'b0;
    end else begin
      if (wr_v) begin
        wa <= wptr[4:0];
        wd <= rsh[3:0];
        wptr <= wptr + 1'b1;
        if (k_lastw) wcnt <= wcnt + 1'b1;
      end
      if (cw_v) wptr <= 0;
      if (cfg_v) {pen, psel} <= rsh[1:0];
      if (wr_v) wpend <= 1'b1;
      else if (tick) wpend <= 1'b0;
      if (tick) wgo <= wpend;
    end
  end

  // window (in ticks) and snapshot (on clr)
  reg [7:0] seq, q_seq;
  reg [NTAP-1:0] q_near, q_far;
  always @(posedge clk) begin
    if (rst) wt <= 0;
    else if (tick) wt <= wt + 1'b1;
    if (rst) seq <= 0;
    else if (clr) seq <= seq + 1'b1;
    if (clr) begin
      q_seq <= seq;
      q_near <= stk_near;
      q_far <= stk_far;
    end
  end
  wire [STK_W-1:0] n16 = {{(STK_W-NTAP){1'b0}}, q_near};
  wire [STK_W-1:0] f16 = {{(STK_W-NTAP){1'b0}}, q_far};

  // TX: one bit per tick; the byte index advances after its stop bit; ra = address of the next byte
  reg [7:0] chk;
  reg [7:0] cur;
  always @* begin
    case (idx)
      0:          cur = MAGIC;
      IDX_SEQ:    cur = q_seq;
      IDX_STATUS: cur = {pen, psel, wcnt};
      IDX_N0:     cur = n16[7:0];
      IDX_N1:     cur = n16[15:8];
      IDX_F0:     cur = f16[7:0];
      IDX_F1:     cur = f16[15:8];
      IDX_CHK:    cur = chk;
      IDX_LAST:   cur = TRAIL;
      default:    cur = {4'h0, ad};
    endcase
  end
  wire [2:0] bi = nb[2:0] - 1'b1;
  wire dbit = nb == 0 ? 1'b0 : nb == NB_STOP ? 1'b1 : cur[bi];
  wire [IW-1:0] idx_nx = idx + 1'b1;
  always @(posedge clk) begin
    if (rst) begin
      uart_tx <= 1'b1;
      sending <= 1'b0;
      pend <= 1'b0;
      nb <= 0;
    end else begin
      if (clr) pend <= 1'b1;
      else if (en_start) pend <= 1'b0;
      if (tick) uart_tx <= sending ? dbit : 1'b1;
      if (en_bit) nb <= nb == NB_STOP ? {NBW{1'b0}} : nb + 1'b1;
      if (en_start) begin
        sending <= 1'b1;
        idx <= 0;
        chk <= 0;
      end
      if (en_end) begin
        idx <= idx_nx;
        ra <= idx_nx[4:0] - IDX_RAM[4:0];
        chk <= chk ^ (k_chk ? cur : 8'h00);
        if (k_last) sending <= 1'b0;
      end
    end
  end
endmodule
