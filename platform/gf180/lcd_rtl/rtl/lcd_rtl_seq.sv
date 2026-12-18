// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// lcd_rtl_seq: stands in for Doom's CPU + nb_seq in front of gf_periph (PAL = 1). Microcode: ILI9341 start-up with
// Doom's values (platform/gf180/doom/lcd.c), palette load, clear (raw bytes, as lcd_init), then the test picture
// (palette index per pixel, as Doom's frames) forever; the picture is the lcd_test one (expected.png) plus 8 boxes
// showing the frame number. Periph writes behave as nb_seq: start only while spi_busy = 0, strobe SEQ_LAT clk later.
// CRC-16 of the LCD bits ({D/C, SDO} at each SCK rise) per segment (start-up + clear, then each frame) goes out on
// a UART with the frame number: the Pico checks the fabric's bit stream without a camera.
// Fabric routing costs ~20 ns per LUT hop: every path is at most ~3 LUTs. Microcode decode, periph write selects,
// counter compares, pixel index stages and the UART byte are registered; pixel counters move 1 clk after a strobe
// (or a wait tick) and never twice in 4 clk, so their compare flags are always current.
`default_nettype none
module lcd_rtl_seq #(
  parameter WAIT_PRE  = 6,    // start-up wait = 1 picture of pixel steps x 2^WAIT_PRE clk (>= 120 ms up to 40 MHz), >= 2
  parameter BAUD_DIV  = 16,   // clk per UART bit, power of 2
  parameter SEQ_LAT   = 4     // nb_seq: periph write start -> pw_stb (4); >= 4 here (registered write selects)
) (
  input  wire       clk,
  input  wire       rst,
  input  wire       spi_busy,
  input  wire       lcd_sck,    // gf_periph outputs, for the CRC
  input  wire       lcd_sdo,
  input  wire       lcd_dc,
  output reg        pw_stb,
  output reg        pw_gpo,
  output reg        pw_spi,
  output reg        pw_pal,
  output reg  [7:0] pw_dat,
  output wire       uart_tx
);
  // ---------------- LCD and picture
  localparam W = 320, H = 240;
  localparam [7:0] CMD_SWRESET = 8'h01, CMD_SLPOUT = 8'h11, CMD_DISPON = 8'h29;
  localparam [7:0] CMD_CASET = 8'h2A, CMD_PASET = 8'h2B, CMD_RAMWR = 8'h2C;
  localparam [7:0] CMD_MADCTL = 8'h36, CMD_COLMOD = 8'h3A;
  localparam [7:0] MADCTL_LANDSCAPE_BGR = 8'h28, COLMOD_RGB565 = 8'h55;
  localparam [7:0] GPO_CMD = 8'h00, GPO_DATA = 8'h01;    // gpo {dbg_sel = 0 (LCD selected), D/C}
  localparam [15:0] LAST_COL = W - 1, LAST_ROW = H - 1;
  localparam [7:0] ZERO = 8'h00;

  // palette entry {R, G, B, level}: each enabled channel at level (5 bits; green level * 63 / 31): ramps, bars at full
  localparam [2:0] M_R = 3'b100, M_G = 3'b010, M_B = 3'b001, M_W = 3'b111;
  localparam [4:0] LVL_FULL = 5'd31;
  localparam [7:0] IDX_WHITE = {M_W, LVL_FULL}, IDX_GREEN = {M_G, LVL_FULL}, IDX_BLACK = 8'd0;
  // x = 10 xstep + xs10 (32 ramp steps, bar = xstep / 4); y = 20 yblk + ys20 (header 0-1, bars 2-7, ramps 8-11)
  localparam [3:0] XS_LAST = 4'd9;
  localparam [4:0] XSTEP_LAST = 5'd31, YS_LAST = 5'd19;
  localparam [3:0] YBLK_LAST = 4'd11, YBLK_BARS = 4'd2, YBLK_RAMPS = 4'd8;
  localparam [3:0] BORDER = 4'd2;                          // px, < 10
  localparam [4:0] BORDER_Y = 5'd2;
  localparam [3:0] BORDER_X_HI = 4'd10 - BORDER;           // xs10 >= this in the last xstep
  localparam [4:0] BORDER_Y_HI = 5'd20 - BORDER_Y;
  // text "TOP LEFT": 5x7 glyphs, 6 px advance, scale 3, top left at (8, 9)
  localparam [3:0] TEXT_X = 4'd8;                          // < 10: inside xstep 0
  localparam [4:0] TEXT_Y = 5'd9;                          // < 20: inside yblk 0
  localparam [1:0] SCALE_LAST = 2'd2;
  localparam [2:0] GLYPH_W = 3'd5, ADV_LAST = 3'd5, GLYPH_H_LAST = 3'd6, CHARS_LAST = 3'd7;
  // frame number boxes: bit 7..0 at xstep 16, 18, .. 30 (10 px wide), rows 12..27
  localparam [4:0] BOX_Y0 = 5'd12, BOX_Y1_NEXT = 5'd8;     // yblk 0 from ys20 12, yblk 1 below ys20 8

  function automatic below(input [4:0] v, input [4:0] c);   // v < c, as LUTs (no carry chain)
    integer i;
    reg done;
    begin
      below = 1'b0; done = 1'b0;
      for (i = 4; i >= 0; i--)
        if (!done && v[i] != c[i]) begin below = c[i]; done = 1'b1; end
    end
  endfunction

  // ---------------- microcode: CMD = D/C 0 + byte, ARG = D/C 1 + byte (gpo written only when D/C changes)
  localparam [2:0] OP_CMD = 3'd0, OP_ARG = 3'd1, OP_WAIT = 3'd2, OP_PAL = 3'd3, OP_FILL = 3'd4, OP_REPORT = 3'd5,
                   OP_JUMP = 3'd6;
  localparam PCW = 5;
  localparam [PCW-1:0] PC_FRAME = 5'd11;
  reg [PCW-1:0] pc;
  // ROM word = decoded op flags + arg, registered as is (with no output FF yosys merges pc into the ROM instead:
  // ROM(next pc) = long path)
  localparam N_FLAGS = 8, UCW = N_FLAGS + 8, N_UC = 1 << PCW;
  function automatic [UCW-1:0] uc(input integer a);
    reg [2:0] o;
    reg [7:0] v;
    begin
      v = ZERO;
      case (a)
        0:     o = OP_WAIT;                                   // LCD reset (= our reset) released
        1:     begin o = OP_CMD; v = CMD_SWRESET; end
        2:     o = OP_WAIT;
        3:     begin o = OP_CMD; v = CMD_SLPOUT; end
        4:     o = OP_WAIT;
        5:     begin o = OP_CMD; v = CMD_MADCTL; end
        6:     begin o = OP_ARG; v = MADCTL_LANDSCAPE_BGR; end
        7:     begin o = OP_CMD; v = CMD_COLMOD; end
        8:     begin o = OP_ARG; v = COLMOD_RGB565; end
        9:     begin o = OP_CMD; v = CMD_DISPON; end
        10:    o = OP_PAL;
        // PC_FRAME: window = full screen, RAMWR, data (Doom's lcd_pixels_begin)
        11:    begin o = OP_CMD; v = CMD_CASET; end
        12:    o = OP_ARG;
        13:    o = OP_ARG;
        14:    begin o = OP_ARG; v = LAST_COL[15:8]; end
        15:    begin o = OP_ARG; v = LAST_COL[7:0]; end
        16:    begin o = OP_CMD; v = CMD_PASET; end
        17:    o = OP_ARG;
        18:    o = OP_ARG;
        19:    begin o = OP_ARG; v = LAST_ROW[15:8]; end
        20:    begin o = OP_ARG; v = LAST_ROW[7:0]; end
        21:    begin o = OP_CMD; v = CMD_RAMWR; end
        22:    o = OP_FILL;                                   // first pass: clear (raw 0), then the picture
        23:    o = OP_REPORT;
        default: begin o = OP_JUMP; v = {{(8-PCW){1'b0}}, PC_FRAME}; end
      endcase
      uc = {o == OP_CMD, o == OP_CMD || o == OP_ARG, o == OP_WAIT, o == OP_PAL, o == OP_FILL, o == OP_REPORT,
            o == OP_JUMP, o == OP_CMD || o == OP_ARG || o == OP_PAL || o == OP_FILL, v};
    end
  endfunction
  function automatic [N_UC*UCW-1:0] uc_all(input integer unused);
    integer a;
    begin
      for (a = 0; a < N_UC; a++) uc_all[a*UCW +: UCW] = uc(a);
    end
  endfunction
  localparam [N_UC*UCW-1:0] UCODE = uc_all(0);
  wire [UCW-1:0] uw = UCODE[pc*UCW +: UCW];
  // registered: valid from the clk after s_fetch
  reg op_cmd, op_byte, op_wait, op_pal, op_fill, op_rep, op_jump, op_wr;
  reg [7:0] arg;
  always @(posedge clk) {op_cmd, op_byte, op_wait, op_pal, op_fill, op_rep, op_jump, op_wr, arg} <= uw;

  // ---------------- state (one-hot)
  localparam LATW = $clog2(SEQ_LAT);
  localparam [LATW-1:0] LAT_LAST = SEQ_LAT - 1, LAT_PRE = 1;
  localparam [1:0] PH_ADR = 2'd0, PH_HI = 2'd1, PH_LO = 2'd2;
  reg s_fetch, s_run, s_lat, s_wait, s_tx;
  reg [LATW-1:0] lat;
  reg [7:0] k;                 // palette entry
  reg [1:0] ph;                // palette: address, hi, lo; clear: byte of the pixel (bit 0)
  reg dcs;                     // D/C as written to gpo
  reg cleared;
  reg [7:0] fr;                // picture frame number

  // ---------------- pixel position: counters, registered compare flags
  reg [3:0] xs10, yblk;
  reg [4:0] xstep, ys20;
  reg tx_on, ty_on;            // inside the text columns / rows
  reg [1:0] tx3, ty3;
  reg [2:0] tgx, tch, tgy;
  reg adv, pic_end;            // counters move now (1 clk after a pixel strobe or a wait tick); from the last pixel
  reg xs_wrap, x_last, tx_start, tx3_wrap, tgx_wrap, tch_last;
  reg ys_wrap, yb_wrap, y_last, ty_start, ty3_wrap, tgy_last;
  always @(posedge clk) begin
    xs_wrap  <= xs10 == XS_LAST;
    x_last   <= xs10 == XS_LAST && xstep == XSTEP_LAST;
    tx_start <= xstep == 5'd0 && xs10 == TEXT_X - 1'b1;
    tx3_wrap <= tx3 == SCALE_LAST;
    tgx_wrap <= tgx == ADV_LAST;
    tch_last <= tch == CHARS_LAST;
    ys_wrap  <= ys20 == YS_LAST;
    yb_wrap  <= yblk == YBLK_LAST;
    y_last   <= ys20 == YS_LAST && yblk == YBLK_LAST;
    ty_start <= yblk == 4'd0 && ys20 == TEXT_Y - 1'b1;
    ty3_wrap <= ty3 == SCALE_LAST;
    tgy_last <= tgy == GLYPH_H_LAST;
  end
  always @(posedge clk)
    if (rst) begin
      {xs10, xstep, ys20, yblk} <= '0;
      {tx_on, ty_on, tx3, ty3, tgx, tch, tgy} <= '0;
    end else if (adv) begin
      xs10 <= xs_wrap ? 4'd0 : xs10 + 1'b1;
      if (xs_wrap) xstep <= xstep + 1'b1;
      if (tx_start) begin
        tx_on <= 1'b1; tx3 <= '0; tgx <= '0; tch <= '0;
      end else if (tx_on) begin
        tx3 <= tx3_wrap ? 2'd0 : tx3 + 1'b1;
        if (tx3_wrap) begin
          tgx <= tgx_wrap ? 3'd0 : tgx + 1'b1;
          if (tgx_wrap) begin
            tch <= tch + 1'b1;
            if (tch_last) tx_on <= 1'b0;
          end
        end
      end
      if (x_last) begin
        ys20 <= ys_wrap ? 5'd0 : ys20 + 1'b1;
        if (ys_wrap) yblk <= yb_wrap ? 4'd0 : yblk + 1'b1;
        if (ty_start) begin
          ty_on <= 1'b1; ty3 <= '0; tgy <= '0;
        end else if (ty_on) begin
          ty3 <= ty3_wrap ? 2'd0 : ty3 + 1'b1;
          if (ty3_wrap) begin
            tgy <= tgy + 1'b1;
            if (tgy_last) ty_on <= 1'b0;
          end
        end
      end
    end

  // ---------------- palette entry k: the byte of phase ph
  wire [4:0] lvl = k[4:0];
  wire [4:0] pr = lvl & {5{k[7]}};
  wire [5:0] pg = {lvl, &lvl} & {6{k[6]}};
  wire [4:0] pb = lvl & {5{k[5]}};
  reg [7:0] pal;
  reg k_last;
  always @(posedge clk) begin
    pal <= ph == PH_ADR ? k : ph == PH_HI ? {pr, pg[5:3]} : {pg[2:0], pb};
    k_last <= &k;
  end

  // ---------------- pixel index: 3 register stages (counters stay >= 30 clk during a picture)
  reg [4:0] glyph;
  always @* begin
    case ({tch, tgy})        // "TOP LEFT", rows top to bottom, MSB = left column
      6'o00, 6'o70: glyph = 5'h1F;  6'o01, 6'o02, 6'o03, 6'o04, 6'o05, 6'o06, 6'o71, 6'o72, 6'o73, 6'o74, 6'o75, 6'o76: glyph = 5'h04;  // T
      6'o10, 6'o16: glyph = 5'h0E;  6'o11, 6'o12, 6'o13, 6'o14, 6'o15: glyph = 5'h11;                                                  // O
      6'o20, 6'o23: glyph = 5'h1E;  6'o21, 6'o22: glyph = 5'h11;  6'o24, 6'o25, 6'o26: glyph = 5'h10;                                // P
      6'o40, 6'o41, 6'o42, 6'o43, 6'o44, 6'o45: glyph = 5'h10;  6'o46: glyph = 5'h1F;                                                 // L
      6'o50, 6'o56: glyph = 5'h1F;  6'o53: glyph = 5'h1E;  6'o51, 6'o52, 6'o54, 6'o55: glyph = 5'h10;                                // E
      6'o60: glyph = 5'h1F;  6'o63: glyph = 5'h1E;  6'o61, 6'o62, 6'o64, 6'o65, 6'o66: glyph = 5'h10;                                 // F
      default: glyph = 5'h00;                                                                                                         // space
    endcase
  end
  reg [GLYPH_W-1:0] glyph_l;   // index = column from the left
  reg [2:0] ramp;              // channels of this ramp row (red, green, blue, grey)
  reg text_on, xb, yb, hdr, bars, box_y, box_x, frbit;   // stage 1
  reg border, text, box;                                 // stage 2
  reg [7:0] pix;                                         // stage 3
  integer gb;
  always @(posedge clk) begin
    for (gb = 0; gb < GLYPH_W; gb++) glyph_l[gb] <= glyph[GLYPH_W - 1 - gb];
    case (yblk[1:0])
      2'd0: ramp <= M_R;
      2'd1: ramp <= M_G;
      2'd2: ramp <= M_B;
      default: ramp <= M_W;
    endcase
    text_on <= tx_on && ty_on && tgx != ADV_LAST;
    xb      <= (xstep == 5'd0 && below(xs10, BORDER)) || (xstep == XSTEP_LAST && !below(xs10, BORDER_X_HI));
    yb      <= (yblk == 4'd0 && below(ys20, BORDER_Y)) || (yblk == YBLK_LAST && !below(ys20, BORDER_Y_HI));
    hdr     <= below(yblk, YBLK_BARS);
    bars    <= below(yblk, YBLK_RAMPS);
    box_y   <= (yblk == 4'd0 && !below(ys20, BOX_Y0)) || (yblk == 4'd1 && below(ys20, BOX_Y1_NEXT));
    box_x   <= xstep[4] && !xstep[0];
    frbit   <= fr[~xstep[3:1]];
    border  <= xb || yb;
    text    <= text_on && glyph_l[tgx];
    box     <= box_y && box_x && frbit;
    // bar b (xstep / 4) = white, yellow, cyan, green, magenta, red, blue, black: R = ~b1, G = ~b2, B = ~b0
    pix     <= border ? IDX_WHITE : hdr ? (text ? IDX_WHITE : box ? IDX_GREEN : IDX_BLACK) :
               bars ? {~xstep[3], ~xstep[4], ~xstep[2], LVL_FULL} : {ramp, xstep};
  end

  // ---------------- periph write: selects registered while in s_lat, pw_* registered, pw_stb = last s_lat clk
  reg set_dc, src_gpo, inc_after, strobe_inc;
  always @(posedge clk) begin
    set_dc    <= op_cmd == dcs;                                  // CMD / ARG: D/C must change first
    src_gpo   <= (op_byte && set_dc) || (op_fill && !dcs);       // this write = gpo (D/C)
    inc_after <= (op_byte && !set_dc) || (op_pal && ph == PH_LO && k_last);
    pw_stb    <= s_lat && lat == LAT_PRE;
    strobe_inc <= s_lat && lat == LAT_PRE && inc_after;          // strobe now, then the next microcode word
    pw_gpo    <= src_gpo || op_pal;
    pw_spi    <= !src_gpo && (op_byte || (op_fill && !cleared) || (op_pal && ph == PH_ADR));
    pw_pal    <= op_pal || (!src_gpo && op_fill && cleared);
    pw_dat    <= src_gpo ? (dcs ? GPO_CMD : GPO_DATA) : op_pal ? pal : (op_fill && cleared) ? pix : arg;
  end
  wire strobe = pw_stb;

  // ---------------- CRC-16/CCITT (0x1021, init FFFF, MSB first) of {D/C, SDO} at each SCK rise
  localparam [15:0] CRC_POLY = 16'h1021, CRC_INIT = 16'hFFFF;
  function automatic [15:0] crc_bit(input [15:0] c, input b);
    crc_bit = {c[14:0], 1'b0} ^ ((c[15] ^ b) ? CRC_POLY : 16'h0000);
  endfunction
  reg [15:0] crc;
  reg sck_q, crc_clr;
  always @(posedge clk) begin
    sck_q <= lcd_sck;
    if (rst || crc_clr) crc <= CRC_INIT;
    else if (lcd_sck && !sck_q) crc <= crc_bit(crc_bit(crc, lcd_dc), lcd_sdo);
  end

  // ---------------- report over the UART (8N1): A4 + kind (0 start-up + clear, 1 frame), frame, crc lo, crc hi, 5A
  localparam [7:0] MAGIC = 8'hA4, TRAIL = 8'h5A;
  localparam [2:0] REP_LAST = 3'd4, RB_IDLE = 3'd7;        // RB_IDLE + 1 = first byte
  localparam BCW = $clog2(BAUD_DIV);
  localparam [BCW-1:0] BC_LAST = BAUD_DIV - 1;
  localparam [3:0] UBIT_LAST = 4'd9;                     // start, 8 data, stop
  localparam FRAME_BITS = 10;
  reg [BCW+3:0] ut;                                      // {bit, clk in bit}; wait prescaler outside reports
  reg [2:0] rb;                                          // byte on the line
  reg [7:0] rep_n;                                       // next byte
  reg [FRAME_BITS-1:0] ush;
  reg bit_end, byte_end, rb_last, tx_done;               // ut at the last clk of a bit / of the stop bit / report
  always @(posedge clk) begin
    case (rb + 1'b1)
      3'd0: rep_n <= MAGIC | {7'd0, cleared};
      3'd1: rep_n <= fr;
      3'd2: rep_n <= crc[7:0];
      3'd3: rep_n <= crc[15:8];
      default: rep_n <= TRAIL;
    endcase
    bit_end  <= ut[BCW-1:0] == BC_LAST - 1'b1;
    byte_end <= ut == {UBIT_LAST, BC_LAST} - 1'b1;
    rb_last  <= rb == REP_LAST;
    tx_done  <= s_tx && rb_last && ut == {UBIT_LAST, BC_LAST} - 1'b1;
  end
  assign uart_tx = ush[0];
  localparam [BCW+3:0] PRE_MASK = (1 << WAIT_PRE) - 1;   // WAIT_PRE <= BCW + 4
  wire wait_tick = s_wait && &(ut | ~PRE_MASK);

  // ---------------- sequencer
  wire pc_inc  = ((s_run || s_wait) && pic_end) || strobe_inc || tx_done;
  wire adv_d   = (strobe && op_fill && dcs && (cleared || ph[0])) || wait_tick;
  wire pc_jmp  = s_run && op_jump;
  wire leave   = pc_inc || pc_jmp;                       // -> s_fetch
  wire go_lat  = s_run && op_wr && !spi_busy;
  wire go_wait = s_run && op_wait;
  wire go_tx   = s_run && op_rep && !spi_busy;
  always @(posedge clk) begin
    crc_clr <= tx_done;
    adv <= adv_d;
    pic_end <= adv_d && x_last && y_last;
    if (rst) begin
      {s_fetch, s_run, s_lat, s_wait, s_tx} <= 5'b10000;
      pc <= '0; k <= '0; lat <= '0; ph <= PH_ADR; dcs <= 1'b0; cleared <= 1'b0; fr <= '0;
      ut <= '0; rb <= RB_IDLE; ush <= '1; adv <= 1'b0; pic_end <= 1'b0;
    end else begin
      s_fetch <= leave;
      s_run   <= !leave && (s_fetch || strobe || (s_run && !(go_lat || go_wait || go_tx)));
      s_lat   <= !leave && (go_lat || (s_lat && !strobe));
      s_wait  <= !leave && (go_wait || s_wait);
      s_tx    <= !leave && (go_tx || s_tx);
      if (pc_jmp) pc <= arg[PCW-1:0];
      else if (pc_inc) pc <= pc + 1'b1;
      if (go_lat) lat <= LAT_LAST;
      else if (s_lat) lat <= lat - 1'b1;
      if (strobe) begin
        if (src_gpo) dcs <= ~dcs;
        if (op_pal) begin
          ph <= ph == PH_LO ? PH_ADR : ph + 1'b1;
          if (ph == PH_LO) k <= k + 1'b1;
        end
        if (op_fill && dcs && !cleared) ph[0] <= ~ph[0];
      end
      // wait: ut = prescaler; report: ut = UART bit timer
      if (s_wait || s_tx) ut <= ut + 1'b1;
      if ((s_wait && pic_end) || (s_tx && byte_end)) ut <= '0;
      if (go_tx) begin ush <= {1'b1, rep_n, 1'b0}; rb <= rb + 1'b1; end
      else if (s_tx && byte_end) begin
        if (rb_last) rb <= RB_IDLE;
        else begin ush <= {1'b1, rep_n, 1'b0}; rb <= rb + 1'b1; end
      end else if (s_tx && bit_end) ush <= {1'b1, ush[FRAME_BITS-1:1]};
      if (tx_done) begin
        cleared <= 1'b1;
        if (cleared) fr <= fr + 1'b1;
      end
    end
  end
endmodule
