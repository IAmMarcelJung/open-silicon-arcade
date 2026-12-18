// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// pr_test: partial reconfiguration probe. Variants A/B differ ONLY in the INITs of 8 explicit LUT4s (VARIANT); the
// rest (keeper counters, UART) must survive a partial load that rewrites those LUTs.
// Every 2^FRAME_LOG2 clk one UART frame (8N1, LSB first, baud = clk / BAUD_DIV), 14 bytes:
//   A5 | seq[23:0] | cyc[31:0] | tab | bcnt[23:0] | nload | 5A   (multi-byte fields LSB first)
// seq = frame number, cyc = clk count at the frame start (cyc = seq << FRAME_LOG2 while nothing restarts),
// tab = the 8 LUT outputs for input sel = seq[3:0], bcnt = clk cycles with config busy high (WARMBOOT RESET),
// nload = rising edges of config busy.
`default_nettype none
module pr_test #(
  parameter VARIANT = 0,
  parameter BAUD_DIV = 16,
  parameter FRAME_LOG2 = 14
) (
  input  wire clk,
  input  wire rst_n,          // low = reset (synchronised here)
  input  wire cfg_busy,       // fabric config busy (WARMBOOT RESET)
  output wire uart_tx
);
  // LUT i: bit i of tab; tables in pico/pr_decode.py (TAB_A, TAB_B)
  localparam [127:0] INIT_A = 128'h0FF0_33CC_5A5A_C3C3_9966_F00F_A55A_6996;
  localparam [127:0] INIT_B = 128'hF00F_CC33_A5A5_3C3C_6699_0FF0_5AA5_9669;
  localparam [127:0] INIT = VARIANT ? INIT_B : INIT_A;
  localparam NLUT = 8;
  localparam LUT_W = 16;
  localparam SEQ_W = 24;
  localparam CYC_W = 32;
  localparam BCNT_W = 24;
  localparam NLOAD_W = 8;
  localparam SEL_W = 4;
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A;
  localparam N_BYTES = 14;

  // reset sync (fabric FFs have no async reset)
  reg [1:0] rs;
  always @(posedge clk) rs <= {rs[0], rst_n};
  wire rst = !rs[1];

  // keeper
  reg [CYC_W-1:0] cyc;
  reg [SEQ_W-1:0] seq;
  reg [BCNT_W-1:0] bcnt;
  reg [NLOAD_W-1:0] nload;
  reg busy_q, busy_qq;
  wire tick = cyc[FRAME_LOG2-1:0] == 0;
  always @(posedge clk) begin
    busy_q <= cfg_busy;
    busy_qq <= busy_q;
    if (rst) begin
      cyc <= 0;
      bcnt <= 0;
      nload <= 0;
    end else begin
      cyc <= cyc + 1'b1;
      if (busy_q) bcnt <= bcnt + 1'b1;
      if (busy_q && !busy_qq) nload <= nload + 1'b1;
    end
  end

  // swappable LUTs, input = seq[3:0]
  wire [SEL_W-1:0] sel = seq[SEL_W-1:0];
  wire [NLUT-1:0] tab;
  genvar i;
  generate for (i = 0; i < NLUT; i++) begin : g_lut
    (* keep *) LUT4 #(.INIT(INIT[LUT_W*i +: LUT_W])) lut (
      .O(tab[i]), .I0(sel[0]), .I1(sel[1]), .I2(sel[2]), .I3(sel[3]));
  end endgenerate

  // snapshot at tick
  reg [SEQ_W-1:0] s_seq;
  reg [CYC_W-1:0] s_cyc;
  reg [NLUT-1:0] s_tab;
  reg [BCNT_W-1:0] s_bcnt;
  reg [NLOAD_W-1:0] s_nload;
  reg go;
  always @(posedge clk) begin
    go <= 1'b0;
    if (rst) begin
      seq <= 0;
    end else if (tick) begin
      s_seq <= seq;
      s_cyc <= cyc;
      s_tab <= tab;
      s_bcnt <= bcnt;
      s_nload <= nload;
      seq <= seq + 1'b1;
      go <= 1'b1;
    end
  end

  wire [7:0] fb [0:N_BYTES-1];
  assign fb[0] = MAGIC;
  assign fb[1] = s_seq[7:0];
  assign fb[2] = s_seq[15:8];
  assign fb[3] = s_seq[23:16];
  assign fb[4] = s_cyc[7:0];
  assign fb[5] = s_cyc[15:8];
  assign fb[6] = s_cyc[23:16];
  assign fb[7] = s_cyc[31:24];
  assign fb[8] = s_tab;
  assign fb[9] = s_bcnt[7:0];
  assign fb[10] = s_bcnt[15:8];
  assign fb[11] = s_bcnt[23:16];
  assign fb[12] = s_nload;
  assign fb[13] = TRAIL;

  // UART TX
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_LAST = BAUD_DIV - 1;
  localparam FRAME_BITS = 10;
  localparam NBW = 4;
  localparam [NBW-1:0] NB_LAST = FRAME_BITS - 1;
  localparam IW = 4;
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
