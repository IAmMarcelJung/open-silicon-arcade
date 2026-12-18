// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// osc_test: counts what clk sees of NPROBE asynchronous probe wires (taps on unused-block loops, osc_test_top).
// Per probe: 2-flop synchroniser, rising edges and clocks-high over a window of 2^WIN_LOG2 clk.
// Every window one UART frame (8N1, LSB first, baud = clk / BAUD_DIV), 3 + 4 * NPROBE + 1 bytes:
//   A5 | seq[15:0] | per probe: rise[15:0] high[15:0] | 5A   (multi-byte fields LSB first)
// high counts to 2^WIN_LOG2 at most: WIN_LOG2 < CNT_W.
// rnd: 16-bit LFSR, one step per clk, for the kick inputs (osc_test_top).
`default_nettype none
module osc_test #(
  parameter NPROBE = 2,
  parameter BAUD_DIV = 16,
  parameter WIN_LOG2 = 15,
  parameter NRND = 9
) (
  input  wire              clk,
  input  wire              rst_n,     // low = reset (synchronised here)
  input  wire [NPROBE-1:0] probe,     // asynchronous
  output wire [NPROBE-1:0] sampled,   // probe after the synchroniser
  output wire              uart_tx,
  output wire [NRND-1:0]   rnd
);
  localparam SEQ_W = 16;
  localparam CNT_W = 16;
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A;
  localparam N_BYTES = 3 + 4 * NPROBE + 1;

  reg [1:0] rs;
  always @(posedge clk) rs <= {rs[0], rst_n};
  wire rst = !rs[1];

  // LFSR x^16 + x^14 + x^13 + x^11 + 1, never stuck at 0
  localparam LFSR_W = 16;
  localparam [LFSR_W-1:0] SEED = 16'hACE1;
  reg [LFSR_W-1:0] lfsr;
  wire fb_bit = lfsr[15] ^ lfsr[13] ^ lfsr[12] ^ lfsr[10];
  always @(posedge clk) lfsr <= (rst || lfsr == 0) ? SEED : {lfsr[LFSR_W-2:0], fb_bit};
  assign rnd = lfsr[NRND-1:0];

  // window
  reg [WIN_LOG2-1:0] win;
  reg [SEQ_W-1:0] seq;
  wire tick = &win;
  always @(posedge clk) begin
    if (rst) begin
      win <= 0;
      seq <= 0;
    end else begin
      win <= win + 1'b1;
      if (tick) seq <= seq + 1'b1;
    end
  end

  // per probe: synchroniser, counters, snapshot at tick
  reg [NPROBE-1:0] s1, s2, s3;
  always @(posedge clk) begin
    s1 <= probe;
    s2 <= s1;
    s3 <= s2;
  end
  assign sampled = s2;
  reg [CNT_W-1:0] rise [0:NPROBE-1];
  reg [CNT_W-1:0] high [0:NPROBE-1];
  reg [CNT_W-1:0] q_rise [0:NPROBE-1];
  reg [CNT_W-1:0] q_high [0:NPROBE-1];
  genvar i;
  generate for (i = 0; i < NPROBE; i++) begin : g_cnt
    always @(posedge clk) begin
      if (rst || tick) begin
        rise[i] <= 0;
        high[i] <= 0;
      end else begin
        rise[i] <= rise[i] + (s2[i] & !s3[i]);
        high[i] <= high[i] + s2[i];
      end
      if (tick) begin
        q_rise[i] <= rise[i] + (s2[i] & !s3[i]);
        q_high[i] <= high[i] + s2[i];
      end
    end
  end endgenerate
  reg [SEQ_W-1:0] q_seq;
  reg go;
  always @(posedge clk) begin
    go <= !rst && tick;
    if (tick) q_seq <= seq;
  end

  wire [7:0] fb [0:N_BYTES-1];
  assign fb[0] = MAGIC;
  assign fb[1] = q_seq[7:0];
  assign fb[2] = q_seq[15:8];
  generate for (i = 0; i < NPROBE; i++) begin : g_fb
    assign fb[3 + 4 * i] = q_rise[i][7:0];
    assign fb[4 + 4 * i] = q_rise[i][15:8];
    assign fb[5 + 4 * i] = q_high[i][7:0];
    assign fb[6 + 4 * i] = q_high[i][15:8];
  end endgenerate
  assign fb[N_BYTES-1] = TRAIL;

  // UART TX (as pr_test)
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_LAST = BAUD_DIV - 1;
  localparam FRAME_BITS = 10;
  localparam NBW = 4;
  localparam [NBW-1:0] NB_LAST = FRAME_BITS - 1;
  localparam IW = $clog2(N_BYTES);
  localparam [IW-1:0] IDX_LAST = N_BYTES - 1;
  localparam [FRAME_BITS-1:0] IDLE = {FRAME_BITS{1'b1}};
  reg [FRAME_BITS-1:0] sh;
  reg [BCW-1:0] bc;
  reg [NBW-1:0] nb;
  reg [IW-1:0] idx;
  reg sending, busy_tx;
  wire [7:0] cur = fb[idx];
  assign uart_tx = sh[0];
  always @(posedge clk) begin
    if (rst) begin
      sh <= IDLE;
      bc <= 0;
      nb <= 0;
      idx <= 0;
      sending <= 1'b0;
      busy_tx <= 1'b0;
    end else if (busy_tx) begin
      if (bc == BC_LAST) begin
        bc <= 0;
        sh <= {1'b1, sh[FRAME_BITS-1:1]};
        if (nb == NB_LAST) begin
          busy_tx <= 1'b0;
          if (idx == IDX_LAST) sending <= 1'b0;
          else idx <= idx + 1'b1;
        end else begin
          nb <= nb + 1'b1;
        end
      end else begin
        bc <= bc + 1'b1;
      end
    end else if (go) begin
      sending <= 1'b1;
      idx <= 0;
    end else if (sending) begin
      sh <= {1'b1, cur, 1'b0};
      nb <= 0;
      busy_tx <= 1'b1;
    end
  end
endmodule
