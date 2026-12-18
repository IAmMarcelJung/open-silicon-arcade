// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// rf_test: first-silicon test of all 12 RegFile_32x4 tiles (X4Y1..X4Y12) of the gf180 FABulous fabric.
// Schedule = one counter: slot s (8 clk) per address a; block k: 0..11 = write (tile k only with data ^ key k; all tiles
// for P_ZERO/P_ONES), 12 = read R1, 13 = read R2, 14..15 idle; pattern p (8); pass. Reads: port A at a, port B at ~a,
// compared per tile against pattern ^ key. During reads W_en = 0 and D/W_ADR carry wrong data, so a stuck-on or
// misrouted W_en corrupts the tile and R2 sees it. All control signals are counter slices or registered decodes.
// Every 2^WIN_LOG2 passes: summary frame over UART (DUMP = 0: per-tile fail flags A/B + first fail).
// DUMP = 1 (separate bitstream, no compare logic): the summary is followed by a dump of all 12 x 32 words (A and B
// nibble per word, A_ADR = B_ADR) as left by the last pattern of the pass.
`default_nettype none
module rf_test #(
  parameter AREG     = 0,     // RegFile port A registered read (AD_reg)
  parameter BREG     = 0,     // RegFile port B registered read (BD_reg)
  parameter DUMP     = 0,     // 1: dump instead of compare
  parameter BAUD_DIV = 16,    // clk per UART bit
  parameter WIN_LOG2 = 4      // passes per frame = 2^WIN_LOG2
) (
  input  wire clk,
  input  wire rst_n,          // from the pad (RP2040), synchronised here (fabric FFs have no async reset)
  output wire uart_tx
);
  localparam NT = 12;                     // RegFile tiles
  localparam AW = 5;                      // 32 words per tile
  localparam DW = 4;
  localparam KW = 4;                      // block field
  localparam PW = 3;                      // 8 patterns
  localparam SW = 3;                      // 8 clk per slot
  localparam LOW = SW + AW;               // low counter = {a, s}
  localparam HIW = KW + PW + WIN_LOG2;    // high counter = {pass, p, k}
  localparam [PW-1:0] P_ZERO = 3'd0, P_ONES = 3'd1, P_CHK = 3'd2, P_CHKN = 3'd3,
                      P_ADR = 3'd4, P_ADRX = 3'd5, P_ADRN = 3'd6, P_ADRXN = 3'd7;
  localparam [PW-1:0] P_FIRST_KEYED = P_CHK;       // patterns below are written to all tiles at once
  localparam [DW-1:0] CHK = 4'b0101;
  localparam [KW-1:0] K_R1 = NT, K_R2 = NT + 1;
  // slot (a changes at s=0): pattern stage 1 -> s1, expected -> s2, write data -> s3, W_en pulse at S_WR; read
  // address -> s1, RF out (registered read: s2), partial compare FFs every clk, sticky flags at S_CMP, 2-stage
  // any-fail OR, first-fail record at S_REC. Strobes: slot pre-decode (2 clk ahead) -> strobe (1 clk ahead) -> use.
  localparam [SW-1:0] S_WR = 3'd4, S_CMP = 3'd3, S_REC = 3'd7;
  localparam [SW-1:0] PRE = 3'd2;
  localparam [LOW-1:0] LOW_PRE_WRAP = {LOW{1'b1}} - 1'b1;
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A, D_MAGIC = 8'hD5, D_TRAIL = 8'h5D, RSVD = 8'h00;
  localparam [3:0] VERSION = 4'd3;
  localparam WINW = 8;                    // window counter (wraps; the host unwraps)
  localparam N_SUM = 10;                  // summary frame bytes
  localparam IW = 4;
  localparam [IW-1:0] I_LAST = N_SUM - 1;
  localparam DCW = KW + AW;               // dump counter {tile, a}
  localparam [KW-1:0] T_LAST = NT - 1;

  // ---------------- reset sync
  localparam NSYNC = 2;
  reg [NSYNC-1:0] rs;
  always @(posedge clk) rs <= {rs[NSYNC-2:0], rst_n};
  wire rst = ~rs[NSYNC-1];

  // ---------------- schedule counter (low/high, registered carry)
  reg [LOW-1:0] lo;
  reg [HIW-1:0] hi;
  reg lo_wrap;                            // lo wraps at the end of this clk
  reg run;                                // 0 while a frame is sent
  wire [SW-1:0] s = lo[SW-1:0];
  wire [AW-1:0] a = lo[LOW-1:SW];
  wire [KW-1:0] k = hi[KW-1:0];
  wire [PW-1:0] p = hi[KW+PW-1:KW];
  reg hi_ones;                            // &hi, registered (hi is stable for 2^LOW clk)
  reg win_end;                            // last clk of a window (registered like lo_wrap)
  always @(posedge clk) hi_ones <= &hi;

  // registered decodes of the block / pattern state
  reg wr_ph, rd_ph, r2, all_mode;
  always @(posedge clk) begin
    wr_ph    <= k < NT;
    rd_ph    <= (k == K_R1) || (k == K_R2);
    r2       <= k == K_R2;
    all_mode <= p < P_FIRST_KEYED;
  end

  // patterns pat(p, a): ZERO 0, ONES F, CHK 5 ^ a0, CHKN A ^ a0, ADR a, ADRX a ^ a4 (separates a / a + 16), ADRN ~a,
  // ADRXN ~a ^ a4. Two stages, one LUT each: p2 = 1: u = a ^ (p0 & a4) ^ p1; p2 = 0: w = p1 ? CHK ^ a0 ^ p0 : p0.
  localparam P_ADR_BIT = 2;
  reg [DW-1:0] ua, wa, ub, wb;            // stage 1 for addr a (port A / write) and ~a (port B)
  reg p_adr;
  reg [DW-1:0] exp_a, exp_b, expk_a, expk_b;   // stage 2: expected (and keyed copy), FF outputs for the compare
  wire [AW-1:0] na = ~a;
  integer j;
  always @(posedge clk) begin
    p_adr <= p[P_ADR_BIT];
    for (j = 0; j < DW; j = j + 1) begin
      ua[j] <= a[j]  ^ (p[0] & a[AW-1])  ^ p[1];
      ub[j] <= na[j] ^ (p[0] & na[AW-1]) ^ p[1];
      wa[j] <= p[1] ? CHK[j] ^ a[0]  ^ p[0] : p[0];
      wb[j] <= p[1] ? CHK[j] ^ na[0] ^ p[0] : p[0];
    end
    exp_a  <= p_adr ? ua : wa;
    exp_b  <= p_adr ? ub : wb;
    expk_a <= (p_adr ? ua : wa) ^ {DW{~all_mode}};
    expk_b <= (p_adr ? ub : wb) ^ {DW{~all_mode}};
  end

  // ---------------- RegFile ports (all registered)
  reg [NT-1:0] wen;
  reg [AW-1:0] wadr;
  reg [DW-1:0] wd;
  // read addresses: one FF copy per tile group (explicit keep FFs: yosys would merge plain copies), so no single FF
  // drives all 12 rows
  localparam NGRP = 3;
  wire [AW-1:0] ra_d, rb_d;
  wire [AW-1:0] ra [0:NGRP-1];
  wire [AW-1:0] rb [0:NGRP-1];
  reg [DCW-1:0] dc;                       // dump counter {tile, a} (DUMP only)
  wire [KW-1:0] dt = dc[DCW-1:AW];
  wire [AW-1:0] da = dc[AW-1:0];
  reg tx;                                 // frame being sent
  always @(posedge clk) begin
    wadr   <= a;
    wd     <= wr_ph ? exp_a ^ (all_mode ? {DW{1'b0}} : k) : ~exp_a;   // reads: wrong data on D
  end
  reg s_wr_pre, s_cmp_pre, s_rec_pre, wr_go;
  always @(posedge clk) begin
    s_wr_pre  <= s == S_WR - PRE;
    s_cmp_pre <= s == S_CMP - PRE;
    s_rec_pre <= s == S_REC - PRE;
    wr_go <= run && wr_ph && s_wr_pre;
  end
  assign ra_d = (DUMP && tx) ? da : a;
  assign rb_d = (DUMP && tx) ? da : ~a;
  genvar u, i;
  generate for (u = 0; u < NGRP; u = u + 1) begin : g_radr
    for (i = 0; i < AW; i = i + 1) begin : g_b
      (* keep *) LUTFF ffa (.CLK(clk), .D(ra_d[i]), .O(ra[u][i]));
      (* keep *) LUTFF ffb (.CLK(clk), .D(rb_d[i]), .O(rb[u][i]));
    end
  end endgenerate
  generate for (u = 0; u < NT; u = u + 1) begin : g_wen
    localparam [KW-1:0] KU = u;
    reg ksel;
    always @(posedge clk) begin
      ksel   <= k == KU;
      wen[u] <= wr_go && (all_mode || ksel);
    end
  end endgenerate

  wire [DW-1:0] ad [0:NT-1];
  wire [DW-1:0] bd [0:NT-1];

`define RF(T, G, BEL_NAME) \
  (* keep, BEL = BEL_NAME *) RegFile_32x4 #(.AD_reg(AREG), .BD_reg(BREG)) rf``T ( \
    .D0(wd[0]), .D1(wd[1]), .D2(wd[2]), .D3(wd[3]), \
    .W_ADR0(wadr[0]), .W_ADR1(wadr[1]), .W_ADR2(wadr[2]), .W_ADR3(wadr[3]), .W_ADR4(wadr[4]), .W_en(wen[T]), \
    .AD0(ad[T][0]), .AD1(ad[T][1]), .AD2(ad[T][2]), .AD3(ad[T][3]), \
    .A_ADR0(ra[G][0]), .A_ADR1(ra[G][1]), .A_ADR2(ra[G][2]), .A_ADR3(ra[G][3]), .A_ADR4(ra[G][4]), \
    .BD0(bd[T][0]), .BD1(bd[T][1]), .BD2(bd[T][2]), .BD3(bd[T][3]), \
    .B_ADR0(rb[G][0]), .B_ADR1(rb[G][1]), .B_ADR2(rb[G][2]), .B_ADR3(rb[G][3]), .B_ADR4(rb[G][4]), .CLK(clk));
  `RF(0,  0, "X4Y1/A")
  `RF(1,  0, "X4Y2/A")
  `RF(2,  0, "X4Y3/A")
  `RF(3,  0, "X4Y4/A")
  `RF(4,  1, "X4Y5/A")
  `RF(5,  1, "X4Y6/A")
  `RF(6,  1, "X4Y7/A")
  `RF(7,  1, "X4Y8/A")
  `RF(8,  2, "X4Y9/A")
  `RF(9,  2, "X4Y10/A")
  `RF(10, 2, "X4Y11/A")
  `RF(11, 2, "X4Y12/A")
`undef RF

  // ---------------- compare (tile key K(u) = u folded into each tile's expected value)
  reg [NT-1:0] fa, fb;                    // sticky per window
  reg ff_v, ff_port, ff_r2;
  reg [PW-1:0] ff_p;
  reg [AW-1:0] ff_a;
  wire [NT-1:0] ma, mb;
  // any fail in {fa, fb}: group ORs, then one OR, both registered
  localparam GRP = 4;
  localparam NG = 2 * NT / GRP;
  wire [2*NT-1:0] fab = {fb, fa};
  reg  [NG-1:0] fail_g;
  reg  any_fail, any_fail_a;
  integer g;
  always @(posedge clk) begin
    for (g = 0; g < NG; g = g + 1) fail_g[g] <= |fab[g*GRP +: GRP];
    any_fail   <= |fail_g;
    any_fail_a <= |fail_g[NG/2-1:0];      // fa groups
  end
  generate if (!DUMP) begin : g_cmp_on
    for (u = 0; u < NT; u = u + 1) begin : g_cmp
      localparam [DW-1:0] KEY = u;
      wire [DW-1:0] ea, eb;
      for (i = 0; i < DW; i = i + 1) begin : g_b   // bit i from expk_* where KEY[i] = 1 (constant pick)
        assign ea[i] = KEY[i] ? expk_a[i] : exp_a[i];
        assign eb[i] = KEY[i] ? expk_b[i] : exp_b[i];
      end
      // one LUT4 per bit pair (2 data + 2 expected), registered in the same LC
      reg a01, a23, b01, b23;
      always @(posedge clk) begin
        a01 <= |(ad[u][1:0] ^ ea[1:0]);
        a23 <= |(ad[u][3:2] ^ ea[3:2]);
        b01 <= |(bd[u][1:0] ^ eb[1:0]);
        b23 <= |(bd[u][3:2] ^ eb[3:2]);
      end
      assign ma[u] = a01 | a23;
      assign mb[u] = b01 | b23;
    end
  end else begin : g_cmp_off
    assign ma = {NT{1'b0}};
    assign mb = {NT{1'b0}};
  end endgenerate

  // ---------------- UART TX (8N1, LSB first; line = FF output)
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_LAST = BAUD_DIV - 1;
  localparam FRAME_BITS = 10;
  localparam NBW = 4;
  localparam [NBW-1:0] NB_LAST = FRAME_BITS - 1;
  reg [FRAME_BITS-1:0] sh;
  reg [BCW-1:0] bc;
  reg [NBW-1:0] nb;
  reg busy;
  assign uart_tx = sh[0];

  // ---------------- frame sequencer: summary bytes, then (DUMP) header, 384 words, trailer
  localparam [1:0] TS_SUM = 2'd0, TS_DH = 2'd1, TS_DD = 2'd2, TS_DT = 2'd3;
  reg [1:0] ts;
  reg [IW-1:0] idx;
  reg [WINW-1:0] win;
  // summary byte = AND-OR over a registered one-hot of idx (idx changes only at go)
  wire [7:0] sb [0:N_SUM-1];
  assign sb[0] = MAGIC;
  assign sb[1] = {VERSION, AREG[0], BREG[0], DUMP[0], 1'b0};
  assign sb[2] = RSVD;
  assign sb[3] = win;
  assign sb[4] = fa[7:0];
  assign sb[5] = {fb[3:0], fa[NT-1:8]};
  assign sb[6] = fb[NT-1:4];
  assign sb[7] = {ff_v, ff_port, ff_r2, 2'b00, ff_p};
  assign sb[8] = {3'b000, ff_a};
  assign sb[9] = TRAIL;
  // dump word {AD, BD} of tile dt: registered one-hot dsel, then a 3-stage AND-OR (pairs, triples, final OR)
  localparam NPAIR = NT / 2;
  localparam NTRI = NPAIR / 3;
  reg [NT-1:0] dsel;
  reg [7:0] dp1 [0:NPAIR-1];
  reg [7:0] dp2 [0:NTRI-1];
  reg [7:0] dump_q;
  integer q;
  always @(posedge clk) begin
    for (q = 0; q < NT; q = q + 1) dsel[q] <= dt == q;
    for (q = 0; q < NPAIR; q = q + 1)
      dp1[q] <= ({8{dsel[2*q]}} & {ad[2*q], bd[2*q]}) | ({8{dsel[2*q+1]}} & {ad[2*q+1], bd[2*q+1]});
    for (q = 0; q < NTRI; q = q + 1) dp2[q] <= dp1[3*q] | dp1[3*q+1] | dp1[3*q+2];
    dump_q <= dp2[0] | dp2[1];
  end
  // frame byte = AND-OR over a registered one-hot of (ts, idx); all sources change only at go (>= 1 byte time ahead)
  reg [N_SUM-1:0] oh;
  reg oh_dh, oh_dd, oh_dt;
  reg [7:0] next_byte;
  always @(posedge clk) begin
    for (q = 0; q < N_SUM; q = q + 1) oh[q] <= (!DUMP || ts == TS_SUM) && idx == q;
    oh_dh <= DUMP && ts == TS_DH;
    oh_dd <= DUMP && ts == TS_DD;
    oh_dt <= DUMP && ts == TS_DT;
  end
  always @* begin
    next_byte = ({8{oh_dh}} & D_MAGIC) | ({8{oh_dd}} & dump_q) | ({8{oh_dt}} & D_TRAIL);
    for (q = 0; q < N_SUM; q = q + 1) next_byte = next_byte | ({8{oh[q]}} & sb[q]);
  end
  reg  [7:0] byte_q;                      // next byte, registered
  reg go, fin;                            // registered strobes: load the next byte / frame done
  reg sum_last, dump_last, last_byte;     // sequencer decodes (below)
  // flags: registered enables that already include clr (the fabric FF's sync reset acts only when enabled)
  reg clr, flag_en, ff_en;
  always @(posedge clk) begin
    clr     <= rst || (go && last_byte);
    flag_en <= rst || (go && last_byte) || (run && rd_ph && s_cmp_pre);                   // at S_CMP
    ff_en   <= rst || (go && last_byte) || (run && rd_ph && s_rec_pre && !ff_v && any_fail);  // at S_REC
  end
  always @(posedge clk) begin
    if (flag_en) begin
      if (clr) begin fa <= 0; fb <= 0; end
      else begin fa <= fa | ma; fb <= fb | mb; end
    end
    if (ff_en) begin
      if (clr) begin ff_v <= 1'b0; ff_port <= 1'b0; ff_r2 <= 1'b0; ff_p <= 0; ff_a <= 0; end
      else begin ff_v <= 1'b1; ff_port <= ~any_fail_a; ff_r2 <= r2; ff_p <= p; ff_a <= a; end
    end
  end
  // sequencer decodes, registered (idx / ts / dc change only at go, at most once per byte time)
  always @(posedge clk) begin
    byte_q    <= next_byte;
    sum_last  <= idx == I_LAST;
    dump_last <= (dt == T_LAST) && (&da);
    last_byte <= DUMP ? (ts == TS_DT) : (idx == I_LAST);
  end

  always @(posedge clk) begin
    if (rst) begin
      lo <= 0; hi <= 0; lo_wrap <= 1'b0; win_end <= 1'b0; run <= 1'b0; tx <= 1'b0; win <= 0;
      ts <= TS_SUM; idx <= 0; dc <= 0; go <= 1'b0; fin <= 1'b0;
      sh <= {FRAME_BITS{1'b1}}; busy <= 1'b0;   // bc, nb: reset by each load
    end else begin
      // schedule (run = 0 for one clk after reset / a frame, so the registered decodes settle)
      lo_wrap <= run && (lo == LOW_PRE_WRAP);
      win_end <= run && (lo == LOW_PRE_WRAP) && hi_ones;
      if (run) lo <= lo + 1'b1;
      if (lo_wrap) hi <= hi + 1'b1;
      if (win_end) begin run <= 1'b0; tx <= 1'b1; end
      else if (!tx) run <= 1'b1;

      // frame
      go  <= tx && !busy && !go && !fin;
      fin <= go && last_byte;
      if (fin) begin
        tx <= 1'b0; win <= win + 1'b1; ts <= TS_SUM; idx <= 0; dc <= 0;
      end
      if (go) begin
        sh <= {1'b1, byte_q, 1'b0}; bc <= 0; nb <= 0; busy <= 1'b1;
        case (ts)
          TS_SUM: if (sum_last) begin idx <= 0; ts <= TS_DH; end else idx <= idx + 1'b1;
          TS_DH:  ts <= TS_DD;
          TS_DD:  begin
                    dc <= dc + 1'b1;
                    if (dump_last) ts <= TS_DT;
                  end
          default: ;
        endcase
      end else if (busy) begin
        bc <= bc + 1'b1;
        if (bc == BC_LAST) begin
          bc <= 0;
          sh <= {1'b1, sh[FRAME_BITS-1:1]};
          nb <= nb + 1'b1;
          if (nb == NB_LAST) busy <= 1'b0;
        end
      end
    end
  end
endmodule
