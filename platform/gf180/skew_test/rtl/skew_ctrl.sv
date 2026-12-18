// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// skew_ctrl: window schedule and UART readout of skew_probe's sticky chain (README.md "Frame format").
// Every clk: only the baud counter bc, tick_pre, tick (1 clk in BAUD_DIV) and the registered enables en_*. Everything
// else changes in the tick clk only (flop enable = tick or en_*), so its paths have BAUD_DIV clk
// (tools/skew_model.py checks both classes). The sticky chain's
// shift pulse = registered tick_pre & sh_en, one flop per half probe column (skew_probe): high in the tick clk.
// Window: 2^WIN_T ticks; the taps count (acc) from tick GUARD_T on, then one UART frame (8N1, LSB first, one bit per
// tick: baud = clk / BAUD_DIV) shifts the sticky chain out (which leaves it cleared), then psel toggles.
//   A5 | seq[6:0] psel | N_STK sticky bits (chain_out first, LSB first per byte) | crc8 | 5A
// crc8: polynomial 0x07, init 0, MSB-first register, bit-serial over the data bits of bytes 1 .. N_STK/8 + 1 in wire
// order (feedback = crc[7] ^ bit).
`default_nettype none
module skew_ctrl #(
  parameter N_STK = 72,           // sticky chain length, a multiple of 8
  parameter BAUD_DIV = 16,        // a power of 2
  parameter WIN_T = 11,           // window = 2^WIN_T ticks
  parameter GUARD_T = 1           // ticks without counting after the frame (pad mux settles)
) (
  input  wire clk,
  input  wire rst_n,              // low = reset (synchronised here; hold it >= BAUD_DIV clk)
  input  wire chain_out,
  output reg  rst,                // synchronised reset, registered (probe's toggle-reset copies)
  output reg  acc,
  output reg  tick_pre,           // high 1 clk before tick
  output wire sh_en,              // the next tick loads a sticky bit into uart_tx: the chain moves on at that tick
  output reg  psel,
  output reg  uart_tx
);
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A;
  localparam [7:0] CRC_POLY = 8'h07;
  localparam NB = N_STK / 8;
  localparam N_BYTES = NB + 4;
  localparam SEQ_W = 7;

  reg [1:0] rs;
  reg rst_d;                                       // rst one clk later: the tick flops act 1 clk after tick_pre
  always @(posedge clk) begin
    rs <= {rs[0], rst_n};
    rst <= !rs[1];
    rst_d <= rst;
  end

  // every clk
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_PRE2 = BAUD_DIV - 3;
  reg [BCW-1:0] bc;
  reg tick;                                        // high in the last clk of each bit time
  always @(posedge clk) begin
    bc <= rst ? {BCW{1'b0}} : bc + 1'b1;
    tick_pre <= rst || bc == BC_PRE2;              // every clk in reset: the tick flops take their reset
    tick <= tick_pre;
  end

  // on tick: state = the bit loaded into uart_tx at the next tick
  localparam NBW = 4;
  localparam [NBW-1:0] NB_STOP = 9;
  localparam IW = $clog2(N_BYTES);
  localparam [IW-1:0] IDX_META = 1, IDX_STK0 = 2, IDX_STKL = NB + 1, IDX_CRC = NB + 2, IDX_LAST = N_BYTES - 1;
  localparam [WIN_T-1:0] WIN_LAST = {WIN_T{1'b1}};
  localparam [WIN_T-1:0] WIN_ACC = GUARD_T;
  reg [NBW-1:0] nb;
  reg [IW-1:0] idx;
  reg sending;
  reg [7:0] crc;
  reg [WIN_T-1:0] win;
  reg [SEQ_W-1:0] seq;

  wire [7:0] meta = {seq, psel};
  wire [2:0] bi = nb[2:0] - 1'b1;                 // data bit index for nb = 1..8
  wire data_bit = nb != 0 && nb != NB_STOP;
  wire stk_byte = idx >= IDX_STK0 && idx <= IDX_STKL;
  reg dbit;
  always @* begin
    if (idx == 0) dbit = MAGIC[bi];
    else if (idx == IDX_META) dbit = meta[bi];
    else if (stk_byte) dbit = chain_out;
    else if (idx == IDX_CRC) dbit = crc[0];
    else dbit = TRAIL[bi];
  end
  wire txbit = nb == 0 ? 1'b0 : (nb == NB_STOP ? 1'b1 : dbit);
  wire crc_fb = crc[7] ^ dbit;
  // the sticky bit goes into uart_tx and the chain moves on at the same tick
  assign sh_en = sending && data_bit && stk_byte;

  // registered enables (high in the tick clk): each enable pin sees one flop, no logic
  wire last_bit = nb == NB_STOP;
  wire frame_end = sending && last_bit && idx == IDX_LAST;
  wire crc_act = sending && data_bit && idx >= IDX_META && idx <= IDX_CRC;
  reg en_idx, en_crc, en_end;
  always @(posedge clk) begin
    en_idx <= tick_pre && (rst || !sending || last_bit);
    en_crc <= tick_pre && (rst || !sending || crc_act);
    en_end <= tick_pre && (rst || frame_end);
  end

  // every tick: next values without hold branches (the enable stays = tick)
  always @(posedge clk) begin
    if (tick) begin
      if (rst_d) begin
        win <= 0;
        acc <= 1'b0;
        sending <= 1'b0;
        nb <= 0;
        uart_tx <= 1'b1;
      end else begin
        win <= sending ? {WIN_T{1'b0}} : win + 1'b1;
        acc <= !sending && win >= WIN_ACC - 1'b1 && win != WIN_LAST;
        sending <= sending ? !frame_end : win == WIN_LAST;
        nb <= sending && !last_bit ? nb + 1'b1 : {NBW{1'b0}};
        uart_tx <= sending ? txbit : 1'b1;
      end
    end
  end
  always @(posedge clk) begin
    if (en_idx) begin
      if (rst_d || !sending || idx == IDX_LAST) idx <= 0;
      else idx <= idx + 1'b1;
    end
    if (en_crc) begin
      if (rst_d || !sending) crc <= 0;
      else if (idx == IDX_CRC) crc <= {1'b0, crc[7:1]};
      else crc <= {crc[6:0], 1'b0} ^ (crc_fb ? CRC_POLY : 8'h00);
    end
    if (en_end) begin
      if (rst_d) begin
        seq <= 0;
        psel <= 1'b0;
      end else begin
        seq <= seq + 1'b1;
        psel <= !psel;
      end
    end
  end
endmodule
