// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// retention: writes a seeded pattern into all 12 RegFiles and all 6 GF_SRAMs and reads them back over the UART, so the
// Pico can check what survives a reconfiguration (README.md). Nothing is written without a command.
// Units u (one-hot sel): 0..5 = RegFile pair X4Y(2u+1) (low nibble) + X4Y(2u+2) (high nibble), 32 words;
// 6..11 = GF_SRAM X8Y2, X8Y4 .. X8Y12, 512 words. Every word is a byte; order u-major, then address.
// Pattern: 16-bit Galois LFSR (taps LFSR_TAPS, shift right), init {seed, ~seed}, one step per word after its write;
// word = lfsr[7:0] (pico/ret_map.py pattern()).
// Commands (UART RX, 8N1): CMD_W seed ~seed = write all, then a frame; CMD_R R_KEY = frame only. Other bytes reset the
// parser; commands while busy are dropped.
// Frame: A5 | VER | seq | {wcnt[3:0], 3'b0, after_write} | seed | 192 RegFile bytes | 3072 SRAM bytes | crc lo
// | crc hi | 5A. CRC-16 (poly 0x8408 reflected, init FFFF, no final xor) over A5 .. the last data byte, bit-serial on
// the TX bits.
// RegFiles: port A read; port B gets the same address (no default-mux loop), BD unused (rf_test covers port B).
// Write enables are ANDed with the rst_n pad: no write while the Pico holds reset (flops are random after a load).
// The counter a, lfsr and sel drive the memories directly: they change only at S_NEXT / at the byte take.
// Slot (8 clk per word): S_PULSE write or SRAM read pulse (one clk, the clk after S_PULSE), S_CAP first mux stage
// registered, S_RDY byte ready (TX takes it), S_NEXT (write) next word.
`default_nettype none
module retention #(
  parameter BAUD_DIV = 16          // clk per UART bit, a power of 2
) (
  input  wire clk,
  input  wire rst_n,
  input  wire rx,
  output reg  uart_tx
);
  localparam NRP = 6, NSR = 6, NU = NRP + NSR;   // RegFile pairs, SRAMs, units
  localparam RF_AW = 5, AW = 9;
  localparam NIB = 4, DW = 8;
  localparam LW = 16;
  localparam [LW-1:0] LFSR_TAPS = 16'hB400;
  localparam [LW-1:0] CRC_POLY = 16'h8408, CRC_INIT = 16'hFFFF;
  localparam [7:0] MAGIC = 8'hA5, TRAIL = 8'h5A, VERSION = 8'h01;
  localparam [7:0] CMD_W = 8'h57, CMD_R = 8'h52, R_KEY = 8'hAD;
  localparam NPAIR = NU / 2;       // first mux stage: one LUT4 per unit pair and bit

  // ---------------- reset sync
  reg [1:0] rs;
  reg rst;
  always @(posedge clk) begin
    rs <= {rs[0], rst_n};
    rst <= !rs[1];
  end

  // ---------------- baud tick
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_PRE = BAUD_DIV - 2;
  reg [BCW-1:0] bc;
  reg tick;
  always @(posedge clk) begin
    bc <= rst ? {BCW{1'b0}} : bc + 1'b1;
    tick <= !rst && bc == BC_PRE;
  end

  // ---------------- UART RX (16x oversampled like loopsw_ctrl)
  localparam RX_LAG = 3;
  localparam [BCW-1:0] RX_MID = BAUD_DIV / 2 - RX_LAG;
  localparam NBW = 4;
  localparam [NBW-1:0] NB_STOP = 9;
  reg [1:0] rxs;
  reg [BCW-1:0] rbc;
  reg rbusy, rsmp, rx_v, k_zero, k_stop, k_data;
  reg [NBW-1:0] rbn;
  reg [7:0] rsh;
  wire rxd = rxs[1];
  always @(posedge clk) begin
    rxs <= {rxs[0], rx};
    rbc <= rbusy ? rbc + 1'b1 : {BCW{1'b0}};
    rsmp <= rbusy && rbc == RX_MID;
    if (rst) rbusy <= 1'b0;
    else if (!rbusy) rbusy <= !rxd;
    else if (rsmp && ((k_zero && rxd) || k_stop)) rbusy <= 1'b0;
    k_zero <= rbn == 0;
    k_stop <= rbn == NB_STOP;
    k_data <= rbn != 0 && rbn != NB_STOP;
    rx_v <= !rst && rsmp && k_stop && rxd;
    if (!rbusy) rbn <= 0;
    else if (rsmp) rbn <= rbn + 1'b1;
    if (rsmp && k_data) rsh <= {rxd, rsh[7:1]};
  end

  // ---------------- command parser (registered compares: rsh is stable >= BAUD_DIV clk before rx_v)
  localparam [1:0] C_IDLE = 2'd0, C_SEED = 2'd1, C_WKEY = 2'd2, C_RKEY = 2'd3;
  reg [1:0] cst;
  reg [7:0] seed_n;
  reg k_cw, k_cr, k_wkey, k_rkey;
  reg go_w, go_r;
  always @(posedge clk) begin
    k_cw <= rsh == CMD_W;
    k_cr <= rsh == CMD_R;
    k_wkey <= rsh == ~seed_n;
    k_rkey <= rsh == R_KEY;
  end

  // ---------------- engine state
  localparam [1:0] OP_IDLE = 2'd0, OP_WR = 2'd1, OP_FR = 2'd2;
  localparam [2:0] PH_HDR = 3'd0, PH_DATA = 3'd1, PH_CRC0 = 3'd2, PH_CRC1 = 3'd3, PH_TRAIL = 3'd4, PH_END = 3'd5;
  localparam [2:0] S_PULSE = 3'd1, S_CAP = 3'd3, S_RDY = 3'd4, S_NEXT = 3'd7;
  localparam HW = 3;
  localparam [HW-1:0] H_LAST = 4;
  reg [1:0] op;
  reg [2:0] ph;
  reg [2:0] st;
  reg [NU-1:0] sel;                 // one-hot unit; 0 after the last unit
  reg [AW-1:0] a;
  reg [LW-1:0] lfsr;
  reg [7:0] seed, seq;
  reg [3:0] wcnt;
  reg after_wr;
  reg [HW-1:0] hidx;
  reg pw, pr;                       // write / SRAM read pulse (one clk)
  reg [LW-1:0] crc;
  reg rdy;                          // read byte ready (mux output stable until the take)
  reg k_rf, k_aend, k_ulast;        // registered decodes of sel / a (stable >= 2 clk before S_NEXT / the take)
  always @(posedge clk) begin
    k_rf <= |sel[NRP-1:0];
    k_aend <= k_rf ? &a[RF_AW-1:0] : &a;
    k_ulast <= sel[NU-1];
  end

  // ---------------- memories
  wire [DW-1:0] ud [0:NU-1];        // read data per unit: RegFile pair {AD odd, AD even}, SRAM Q
  wire [NSR-1:0] sr_gwen_n, sr_cen_n;
  genvar g;
  generate
    for (g = 0; g < NSR; g = g + 1) begin : g_srw
      assign sr_gwen_n[g] = !(sel[NRP + g] & pw & rst_n);
      assign sr_cen_n[g] = !(sel[NRP + g] & (pw | pr) & rst_n);
    end
  endgenerate

  // RegFile T of pair P, data nibble N (0 = lfsr[3:0], 1 = lfsr[7:4])
`define RF(T, P, N, BEL_NAME) \
  wire rf``T``_we = sel[P] & pw & rst_n; \
  (* keep, BEL = BEL_NAME *) RegFile_32x4 #(.AD_reg(1'b0), .BD_reg(1'b0)) rf``T ( \
    .D0(lfsr[NIB*N]), .D1(lfsr[NIB*N+1]), .D2(lfsr[NIB*N+2]), .D3(lfsr[NIB*N+3]), \
    .W_ADR0(a[0]), .W_ADR1(a[1]), .W_ADR2(a[2]), .W_ADR3(a[3]), .W_ADR4(a[4]), .W_en(rf``T``_we), \
    .AD0(ud[P][NIB*N]), .AD1(ud[P][NIB*N+1]), .AD2(ud[P][NIB*N+2]), .AD3(ud[P][NIB*N+3]), \
    .A_ADR0(a[0]), .A_ADR1(a[1]), .A_ADR2(a[2]), .A_ADR3(a[3]), .A_ADR4(a[4]), \
    .BD0(), .BD1(), .BD2(), .BD3(), \
    .B_ADR0(a[0]), .B_ADR1(a[1]), .B_ADR2(a[2]), .B_ADR3(a[3]), .B_ADR4(a[4]), .CLK(clk));
  `RF(0,  0, 0, "X4Y1/A")
  `RF(1,  0, 1, "X4Y2/A")
  `RF(2,  1, 0, "X4Y3/A")
  `RF(3,  1, 1, "X4Y4/A")
  `RF(4,  2, 0, "X4Y5/A")
  `RF(5,  2, 1, "X4Y6/A")
  `RF(6,  3, 0, "X4Y7/A")
  `RF(7,  3, 1, "X4Y8/A")
  `RF(8,  4, 0, "X4Y9/A")
  `RF(9,  4, 1, "X4Y10/A")
  `RF(10, 5, 0, "X4Y11/A")
  `RF(11, 5, 1, "X4Y12/A")
`undef RF

  localparam [7:0] WEN_ALL = 8'h00;  // per-bit write mask, active low: all bits
`define SR(J, BEL_NAME) \
  (* keep, BEL = BEL_NAME *) GF_SRAM_512x8 sr``J ( \
    .A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]), .A5(a[5]), .A6(a[6]), .A7(a[7]), .A8(a[8]), \
    .WEN0(WEN_ALL[0]), .WEN1(WEN_ALL[1]), .WEN2(WEN_ALL[2]), .WEN3(WEN_ALL[3]), .WEN4(WEN_ALL[4]), \
    .WEN5(WEN_ALL[5]), .WEN6(WEN_ALL[6]), .WEN7(WEN_ALL[7]), \
    .D0(lfsr[0]), .D1(lfsr[1]), .D2(lfsr[2]), .D3(lfsr[3]), .D4(lfsr[4]), .D5(lfsr[5]), .D6(lfsr[6]), .D7(lfsr[7]), \
    .GWEN(sr_gwen_n[J]), .CEN(sr_cen_n[J]), \
    .Q0(ud[NRP + J][0]), .Q1(ud[NRP + J][1]), .Q2(ud[NRP + J][2]), .Q3(ud[NRP + J][3]), \
    .Q4(ud[NRP + J][4]), .Q5(ud[NRP + J][5]), .Q6(ud[NRP + J][6]), .Q7(ud[NRP + J][7]));
  `SR(0, "X8Y2/A")
  `SR(1, "X8Y4/A")
  `SR(2, "X8Y6/A")
  `SR(3, "X8Y8/A")
  `SR(4, "X8Y10/A")
  `SR(5, "X8Y12/A")
`undef SR

  // ---------------- read mux: unit pairs registered every clk, then their OR (stable from S_RDY to the take)
  reg [DW-1:0] m1 [0:NPAIR-1];
  reg [DW-1:0] mux_or;
  integer q, r;
  always @(posedge clk)
    for (q = 0; q < NPAIR; q = q + 1)
      m1[q] <= ({DW{sel[2*q]}} & ud[2*q]) | ({DW{sel[2*q+1]}} & ud[2*q+1]);
  always @* begin
    mux_or = {DW{1'b0}};
    for (r = 0; r < NPAIR; r = r + 1) mux_or = mux_or | m1[r];
  end

  // ---------------- next frame byte
  reg [7:0] nbyte;
  always @* begin
    case (ph)
      PH_HDR:
        case (hidx)
          0: nbyte = MAGIC;
          1: nbyte = VERSION;
          2: nbyte = seq;
          3: nbyte = {wcnt, 3'b000, after_wr};
          default: nbyte = seed;
        endcase
      PH_DATA: nbyte = mux_or;
      PH_CRC0: nbyte = crc[7:0];
      PH_CRC1: nbyte = crc[15:8];
      default: nbyte = TRAIL;
    endcase
  end

  // ---------------- UART TX + bit-serial CRC
  localparam TXW = 10;
  localparam [NBW-1:0] NB_DONE = 10, NB_D0 = 1, NB_D7 = 8;
  reg [TXW-1:0] sh;
  reg [NBW-1:0] nb;
  reg busy, con, k_dbit;
  always @(posedge clk) k_dbit <= nb >= NB_D0 && nb <= NB_D7;
  wire take = op == OP_FR && !busy && ph != PH_END && (ph != PH_DATA || rdy);

  always @(posedge clk) begin
    pw <= 1'b0;
    pr <= 1'b0;
    go_w <= 1'b0;
    go_r <= 1'b0;
    if (rst) begin
      cst <= C_IDLE;
      op <= OP_IDLE;
      seq <= 0;
      wcnt <= 0;
      seed <= 0;
      after_wr <= 1'b0;
      sel <= 0;
      uart_tx <= 1'b1;
      busy <= 1'b0;
      rdy <= 1'b0;
    end else begin
      // commands
      if (rx_v) begin
        case (cst)
          C_IDLE: cst <= k_cw ? C_SEED : k_cr ? C_RKEY : C_IDLE;
          C_SEED: begin seed_n <= rsh; cst <= C_WKEY; end
          C_WKEY: begin go_w <= k_wkey && op == OP_IDLE; cst <= C_IDLE; end
          default: begin go_r <= k_rkey && op == OP_IDLE; cst <= C_IDLE; end
        endcase
      end
      if (go_w) begin
        op <= OP_WR;
        sel <= 1;
        a <= 0;
        st <= 0;
        lfsr <= {seed_n, ~seed_n};
        seed <= seed_n;
        wcnt <= wcnt + 1'b1;
      end

      // write: one word per slot
      if (op == OP_WR) begin
        st <= st + 1'b1;
        if (st == S_PULSE) pw <= 1'b1;
        if (st == S_NEXT) begin
          lfsr <= lfsr[0] ? (lfsr >> 1) ^ LFSR_TAPS : lfsr >> 1;
          if (k_aend) begin
            a <= 0;
            sel <= sel << 1;
          end else a <= a + 1'b1;
        end
      end

      // frame start (read command, or the end of a write)
      if (go_r || (op == OP_WR && st == S_NEXT && k_aend && k_ulast)) begin
        op <= OP_FR;
        ph <= PH_HDR;
        hidx <= 0;
        sel <= 1;
        a <= 0;
        st <= 0;
        rdy <= 1'b0;
        crc <= CRC_INIT;
        seq <= seq + 1'b1;
        after_wr <= !go_r;
      end

      // read fetch: slot steps until the byte is ready
      if (op == OP_FR && ph == PH_DATA && !rdy) begin
        st <= st + 1'b1;
        if (st == S_PULSE) pr <= 1'b1;
        if (st == S_RDY) rdy <= 1'b1;
      end

      // byte take: TX loads nbyte; the producer steps
      if (take) begin
        sh <= {1'b1, nbyte, 1'b0};
        nb <= 0;
        busy <= 1'b1;
        con <= ph == PH_HDR || ph == PH_DATA;
        case (ph)
          PH_HDR: begin
            hidx <= hidx + 1'b1;
            if (hidx == H_LAST) ph <= PH_DATA;
          end
          PH_DATA: begin
            rdy <= 1'b0;
            st <= 0;
            if (k_aend) begin
              a <= 0;
              sel <= sel << 1;
            end else a <= a + 1'b1;
            if (k_aend && k_ulast) ph <= PH_CRC0;
          end
          PH_CRC0: ph <= PH_CRC1;
          PH_CRC1: ph <= PH_TRAIL;
          default: ph <= PH_END;
        endcase
      end
      if (op == OP_FR && ph == PH_END && !busy) op <= OP_IDLE;

      // TX bits
      if (tick && busy) begin
        if (nb == NB_DONE) busy <= 1'b0;
        else begin
          uart_tx <= sh[0];
          sh <= {1'b1, sh[TXW-1:1]};
          nb <= nb + 1'b1;
          if (con && k_dbit) crc <= (crc >> 1) ^ ((crc[0] ^ sh[0]) ? CRC_POLY : {LW{1'b0}});
        end
      end
    end
  end
endmodule
