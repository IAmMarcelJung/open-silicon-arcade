// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// fb444h.sv — fb444 (framebuffer + VGA + palette + I2S) for a 50.35 MHz CPU clock: STORE-ONLY,
// half-rate core. Register map = fb444 / icache_fb (firmware unchanged except F_CPU and reads):
//   0x000000..0x007FFF  framebuffer, W only, 160 px/row, 1 byte/px, SRAM = ADDR[14:12], 5 blocks
//                       (blocks 5..7 dropped). RGB332 byte or, PAL_EN, a palette index.
//   0x400004            W: FRAME_MARK, any write toggles frame_o.
//   0x400008            W: [0] PAL_EN, [1] PMODVGA_SWAP (as fb444).
//   0x400018 / 0x40001C AUDIO data / ctrl (audio_i2s_core), irq = fabric_irq[1] (CPU irq 17).
//   0x400400 + 4 i      W: palette entry i = [11:8] R, [7:4] G, [3:0] B (PMODVGA only).
//   Any READ (any address) returns the status word: [0] ready = 1, [10:8] audio status. No fb
//   read-back (FB_READBACK must stay 0). Code window writes are ignored.
// Clocking: clk = CPU clock (50.35 MHz). ce (fr_ce toggle, every 2nd clock) = the core clock:
//   pixel = clk / 2 = 25.175 MHz exact, the audio core sees the same 25.175 MHz rate as on fb444
//   (Fs 12.29 kHz, MCLK 3.15 MHz). Core FFs advance on ce only: every core path has 2 clocks.
//   Full rate (fr_*, one-clock paths, pinned by fb444h_place.py next to CPU_IF / the SRAMs):
//   the ce toggle and its copies (ce_copy, in phase), GNT / RVALID, the a-channel capture (cap_*),
//   and per SRAM a MEN copy (MEN high in ce clocks only: the SRAMs latch on core edges).
// Bus: GNT is high in every ce clock (also without REQ), so a handshake is always a core edge E;
//   cap_* take the a-channel there (stable 2 clocks before the next core edge E+2, where the core
//   and the palette consume it; fb writes go through a write stage to the SRAMs at E+4); RVALID is
//   the clock after E. One transfer per 2 clocks (fb writes: per 4, the scan-out keeps every other
//   SRAM cycle), nothing outstanding inside the fabric. REQ is read by fr_gnt / fr_rvalid / cap_v only.
// Needs ../../../lib/fabric_lib.sv, ../audio_i2s/audio_i2s_core.sv and fb_vga (../icache_fb/icache_fb.sv).

`default_nettype none

module fb444h #(
    parameter bit PMODVGA      = 1,               // 1: RGB444 PmodVGA + palette SRAM; 0: TinyVGA RGB222
    parameter bit AUDIO        = 1,
    parameter int AUD_MCLK_BIT = 2,               // i2s MCLK = core clock / 2^(bit+1): 2 = 256 Fs
    parameter bit FB_MUX_LUT   = 1,
    parameter bit IRQ_FR       = 1                // 1: irq to the CPU via a full-rate FF next to CPU_IRQ
)(
    output wire [15:0] pmod_o,                    // PMODVGA: {J5 pins 10..7, 4..1, J3 ...}; TinyVGA: [7:0]
    output wire        frame_o,
    output wire [4:0]  aud_o                      // {adc mclk, sdin, lrck, sclk, mclk}
);
    // ── Bus ──
    localparam int DATA_BITS = 32;
    localparam int BYTE_BITS = 8;
    localparam int BE_BITS   = DATA_BITS / BYTE_BITS;
    localparam int WORD_LSB  = $clog2(BE_BITS);
    localparam int HALF_BITS = DATA_BITS / 2;
    localparam int CODE_BIT  = 23;
    localparam int CTRL_BIT  = 22;
    localparam int PAL_BIT   = 10;
    localparam int CTRL_WORD_BITS = 8;
    localparam logic [CTRL_WORD_BITS-1:0] CW_FRAME = 1, CW_PAL_EN = 2, CW_AUD_DATA = 6, CW_AUD_CTRL = 7;
    localparam int CTRL_PAL_EN = 0, CTRL_SWAP = 1;
    localparam int PMOD_BITS = 8;
    localparam int PMOD2_BITS = 2 * PMOD_BITS;
    localparam int AUD_STAT_BITS = 3, AUD_STAT_LSB = 8;
    localparam int AUD_WSEL_BITS = 3;
    localparam int AUD_WD_BITS   = 8;
    localparam bit ADC_MCLK_OFF  = 1'b0;
    localparam bit STAT_READY    = 1'b1;

    // ── SRAMs ──
    localparam int SRAM_ABITS  = 10;
    localparam int FB_SRAMS    = 5;
    localparam int FB_SEL_BITS = 3;
    localparam int FB_SEL_LSB  = WORD_LSB + SRAM_ABITS;
    localparam int FB_WORD_BITS = SRAM_ABITS + FB_SEL_BITS;
    localparam int SHOW_ROWS   = 120;
    localparam int PAL_BITS    = 8;
    localparam int RGB_BITS    = 12;
    localparam int AW          = FB_SEL_LSB + FB_SEL_BITS;
    localparam int COLOR_DITHER = 0, COLOR_PAL = 2;
    localparam int COLOR       = PMODVGA ? COLOR_PAL : COLOR_DITHER;
    localparam int DISP_PINS   = PMODVGA ? 14 : 8;
    localparam int N_SRAMS     = FB_SRAMS + PMODVGA;

    // ── Fabric primitives ──
    wire clk, rst;
    (* keep *) Global_Clock clk_inst (.CLK(clk));
    (* keep *) WARMBOOT warmboot_inst (.SLOT0(1'b0), .SLOT1(1'b0), .SLOT2(1'b0), .SLOT3(1'b0),
                                       .BOOT(1'b0), .RESET(rst));

    wire                 REQ, WE;
    wire [BE_BITS-1:0]   BE;
    wire [23:0]          ADDR;
    wire [DATA_BITS-1:0] WDATA;
    logic                fr_gnt;
    wire                 fr_rvalid;
    logic [DATA_BITS-1:0] RDATA;
    peripheral_wrapper pw (.REQ, .WE, .BE, .ADDR, .WDATA, .GNT(fr_gnt), .RVALID(fr_rvalid), .RDATA);

    // ── Core clock enable: master toggle + in-phase copies (one per region, pinned) ──
    // fr_ce = !rst && !fr_ce as LUT + FF (no SR: pinned in the handshake tile).
    localparam logic [15:0] LUT_NOR01 = 16'h1111;  // O = !I0 && !I1
    wire fr_ce, fr_ce_d;
    (* keep *) LUT4 #(.INIT(LUT_NOR01)) ce_lut (.O(fr_ce_d), .I0(fr_ce), .I1(rst), .I2(1'b0), .I3(1'b0));
    (* keep *) LUTFF ce_ff (.CLK(clk), .D(fr_ce_d), .O(fr_ce));
    wire ce_hs, ce_core, ce_wr, ce_rdc, ce_fbq, ce_fbq2, ce_frm, ce_far, ce_vga, ce_pin, ce_aud, ce_awr;
    ce_copy cc_hs   (.clk, .src(fr_ce), .q(ce_hs));      // handshake tile
    ce_copy cc_core (.clk, .src(fr_ce), .q(ce_core));    // control
    ce_copy cc_wr   (.clk, .src(fr_ce), .q(ce_wr));      // fb write stage (by the SRAMs)
    ce_copy cc_rdc  (.clk, .src(fr_ce), .q(ce_rdc));     // fb read control (mux select, rd_ok)
    ce_copy cc_fbq  (.clk, .src(fr_ce), .q(ce_fbq));     // fb read word [15:0]
    ce_copy cc_fbq2 (.clk, .src(fr_ce), .q(ce_fbq2));    // fb read word [31:16]
    ce_copy cc_far  (.clk, .src(fr_ce), .q(ce_far));     // source of the far-region relays (ce_relay: 1 in reset)
    ce_relay cr_frm (.clk, .rst, .src(ce_far), .q(ce_frm));  // FRAME_MARK pin FF (pinned by its pad)
    ce_relay cr_vga (.clk, .rst, .src(ce_far), .q(ce_vga));  // scan-out (fb_vga relays it per FF group)
    ce_relay cr_pin (.clk, .rst, .src(ce_far), .q(ce_pin));  // display pin register
    ce_relay cr_aud (.clk, .rst, .src(ce_far), .q(ce_aud));  // audio core (pinned by its pads)
    ce_relay cr_awr (.clk, .rst, .src(ce_far), .q(ce_awr));  // audio write / status stage

    // ── Handshake + a-channel capture (full rate) ──
    // fr_gnt = ce of the next clock (high in ce clocks); a handshake is REQ && fr_gnt at a core edge.
    // After an fb write handshake the next ce clock has no GNT: an fb write takes the SRAM port for
    // one core cycle, the scan-out gets at least every other one (fb444: 1 in 3+). Write path: handshake
    // edge E -> cap_*; core edge E+2 -> w_* (per-SRAM FFs); SRAM write at E+4 (cap_a / cap_wd / cap_be
    // hold until the next GNT, which is E+4 at the earliest).
    logic                 cap_v, cap_we, cap_fbw, cap_ctrl;   // cap_fbw: fb-region write
    logic [BE_BITS-1:0]   cap_be;
    logic [AW-1:WORD_LSB] cap_a;
    logic [DATA_BITS-1:0] cap_wd;
    // ce_hs = fr_ce in phase (high in ce clocks); fr_gnt = ce_hs unless the last take was an fb write.
    // cap_v / cap_fbw load in every ce clock (cap_v only with a handshake: clears in the gap after an fb
    // write); the other cap_* load with GNT (one EN net per tile: separate tiles).
    // fr_gnt / fr_rvalid have no SR (share a tile with ce_hs: one EN / SR net per tile); fr_rvalid =
    // REQ && fr_gnt && !rst as LUT + FF (yosys would put the reset on SR).
    localparam logic [15:0] LUT_RV = 16'h0808;    // O = I0 && I1 && !I2
    wire rv_d;
    (* keep *) LUT4 #(.INIT(LUT_RV)) rv_lut (.O(rv_d), .I0(REQ), .I1(fr_gnt), .I2(rst), .I3(1'b0));
    (* keep *) LUTFF rv_ff (.CLK(clk), .D(rv_d), .O(fr_rvalid));
    always_ff @(posedge clk) begin
        fr_gnt    <= !ce_hs && !(cap_v && cap_fbw);
        if (ce_hs) begin                          // no SR: one EN / SR net per tile (ce_hs toggles in reset)
            cap_v    <= !rst && REQ && fr_gnt;
            cap_fbw  <= WE && !ADDR[CODE_BIT] && !ADDR[CTRL_BIT];
        end
        if (fr_gnt) begin
            cap_we   <= WE;
            cap_ctrl <= !ADDR[CODE_BIT] && ADDR[CTRL_BIT];
            cap_be   <= BE;
            cap_a    <= ADDR[AW-1:WORD_LSB];
            cap_wd   <= WDATA;
        end
    end

    // ── Core decode (from cap_*, consumed at the core edge after the handshake) ──
    wire cpu_wr  = cap_v && cap_we;
    wire fb_wr   = cap_v && cap_fbw;             // at core edge E+2: load the write stage
    wire [CTRL_WORD_BITS-1:0] cap_cw = cap_a[WORD_LSB +: CTRL_WORD_BITS];
    wire ctrl_wr = cpu_wr && cap_ctrl && !cap_a[PAL_BIT];
    wire pal_wr  = cpu_wr && cap_ctrl && cap_a[PAL_BIT];
    wire [FB_SEL_BITS-1:0] cpu_sel = cap_a[FB_SEL_LSB +: FB_SEL_BITS];
    logic [DATA_BITS-1:0] cpu_bm;
    always_comb for (int k = 0; k < BE_BITS; k++) cpu_bm[k*BYTE_BITS +: BYTE_BITS] = {BYTE_BITS{cap_be[k]}};

    // ── SRAM MEN: one in-phase ce copy per SRAM (pinned next to it), 0 in reset (no latches) ──
    wire [N_SRAMS-1:0] fr_men;
    for (genvar i = 0; i < N_SRAMS; i++) begin : g_men
        wire d;
        (* keep *) LUT4 #(.INIT(LUT_NOR01)) lut (.O(d), .I0(fr_ce), .I1(rst), .I2(1'b0), .I3(1'b0));
        (* keep *) LUTFF ff (.CLK(clk), .D(d), .O(fr_men[i]));
    end

    // ── Framebuffer: CPU write in its core cycle, else the display read ──
    localparam int RD_LAT = 2;                    // core cycles rd_addr -> registered fb word
    wire                    rd_req;
    wire [FB_WORD_BITS-1:0] rd_addr;
    logic                   rd_ok, rd_ok_q;
    logic [FB_SEL_BITS-1:0] fb_sel_d;
    logic                   fb_z4;
    logic [DATA_BITS-1:0]   fb_q;
    wire  [FB_SEL_BITS-1:0] rd_sel  = rd_addr[SRAM_ABITS +: FB_SEL_BITS];
    // Write stage (core FFs, next to the SRAMs): w_fb = this core cycle's SRAM op is the CPU write.
    logic                w_fb;
    logic [FB_SRAMS-1:0] w_en;
    always_ff @(posedge clk) if (ce_wr) begin
        w_fb <= !rst && fb_wr;
        for (int i = 0; i < FB_SRAMS; i++) w_en[i] <= !rst && fb_wr && cpu_sel == i;
    end
    wire  [SRAM_ABITS-1:0]  fb_addr = w_fb ? cap_a[WORD_LSB +: SRAM_ABITS] : rd_addr[SRAM_ABITS-1:0];

    wire [DATA_BITS-1:0] fb_dout [FB_SRAMS];
    for (genvar i = 0; i < FB_SRAMS; i++) begin : g_fb
        sram_1024x32 fb_sram (
            .men (fr_men[i]), .wen (w_en[i]), .ren (!w_fb),
            .addr(fb_addr), .bm(cpu_bm), .din(cap_wd), .dout(fb_dout[i])
        );
    end
    localparam int MUX_LO = 4;
    localparam logic [15:0] MX_L1 = 16'hba98, MX_L2 = 16'hea62, MX_L3 = 16'h8d88;
    wire [DATA_BITS-1:0] fb_rd;
    if (FB_MUX_LUT) begin : g_rdlut
        for (genvar b = 0; b < DATA_BITS; b++) begin : g_rdmux
            wire l1, l2;
            LUT4 #(.INIT(MX_L1)) m1 (.O(l1), .I0(fb_sel_d[0]), .I1(fb_sel_d[1]), .I2(fb_dout[0][b]), .I3(fb_dout[1][b]));
            LUT4 #(.INIT(MX_L2)) m2 (.O(l2), .I0(l1), .I1(fb_sel_d[1]), .I2(fb_dout[2][b]), .I3(fb_dout[3][b]));
            LUT4 #(.INIT(MX_L3)) m3 (.O(fb_rd[b]), .I0(fb_z4), .I1(fb_dout[MUX_LO][b]), .I2(fb_sel_d[2]), .I3(l2));
        end
    end else begin : g_rdmux_sv
        assign fb_rd = fb_sel_d < FB_SRAMS ? fb_dout[fb_sel_d] : '0;
    end

    // ── Palette (PMODVGA): 256 x 12 in its own SRAM; CPU write in its core cycle, else scan-out ──
    wire [PAL_BITS-1:0]  pal_idx;
    wire [DATA_BITS-1:0] pal_dout;
    logic                pal_en, swap;
    if (PMODVGA) begin : g_pal
        sram_1024x32 pal_sram (
            .men (fr_men[FB_SRAMS]), .wen (pal_wr), .ren (!pal_wr),
            .addr(SRAM_ABITS'(pal_wr ? cap_cw : pal_idx)),
            .bm  ({DATA_BITS{1'b1}}), .din(cap_wd), .dout(pal_dout)
        );
    end else begin : g_nopal
        assign pal_dout = '0;
    end

    // ── Display (core clock) ──
    wire vga_line;
    wire [DISP_PINS-1:0] disp;
    fb_vga #(.SHOW_ROWS(SHOW_ROWS), .ADDR_BITS(FB_WORD_BITS), .RD_LAT(RD_LAT), .COLOR(COLOR), .CE_COPIES(1)) vga (
        .clk, .ce(ce_vga), .rst, .rd_req, .rd_addr, .rd_ok(rd_ok_q), .rd_word(fb_q), .pins(disp),
        .line_o(vga_line), .pal_en, .pal_idx, .pal_rgb(pal_dout[RGB_BITS-1:0]), .pal_rd(), .pal_ok(1'b0));
    logic [PMOD2_BITS-1:0] pmod_q;
    if (PMODVGA) begin : g_pmodvga
        // PmodVGA J1 = R0-3, B0-3; J2 = G0-3, HS, VS, NC, NC (as fb444).
        wire [PMOD_BITS-1:0] hdr_j1 = {disp[11:8], disp[3:0]};
        wire [PMOD_BITS-1:0] hdr_j2 = {2'b00, disp[13:12], disp[7:4]};
        always_ff @(posedge clk) if (ce_pin) pmod_q <= swap ? {hdr_j2, hdr_j1} : {hdr_j1, hdr_j2};
    end else begin : g_tinyvga
        always_ff @(posedge clk) if (ce_pin) pmod_q <= PMOD2_BITS'(disp);   // {vs, hs, b, g, r}
    end
    assign pmod_o = pmod_q;

    // ── Control (core clock) ──
    wire [AUD_STAT_BITS-1:0] aud_stat;
    wire [DATA_BITS-1:0] stat_word = DATA_BITS'(STAT_READY) | DATA_BITS'(aud_stat) << AUD_STAT_LSB;
    logic frame_q;
    assign frame_o = frame_q;
    always_ff @(posedge clk) if (ce_fbq) fb_q[HALF_BITS-1:0] <= fb_rd[HALF_BITS-1:0];
    always_ff @(posedge clk) if (ce_rdc) begin
        fb_sel_d <= rd_sel;                       // a write slot's data is dropped (rd_ok 0)
        fb_z4    <= rd_sel == FB_SEL_BITS'(MUX_LO);
        rd_ok    <= rd_req && !w_fb;
        rd_ok_q  <= rd_ok;
        if (rst) begin
            rd_ok   <= 1'b0;
            rd_ok_q <= 1'b0;
        end
    end
    always_ff @(posedge clk) if (ce_fbq2) fb_q[DATA_BITS-1:HALF_BITS] <= fb_rd[DATA_BITS-1:HALF_BITS];
    always_ff @(posedge clk) if (ce_frm) begin
        if (rst) frame_q <= 1'b0;
        else if (ctrl_wr && cap_cw == CW_FRAME) frame_q <= !frame_q;
    end
    always_ff @(posedge clk) if (ce_core) begin
        RDATA    <= stat_word;                    // read any time: stable 2 clocks
        if (ctrl_wr && cap_cw == CW_PAL_EN) begin
            pal_en <= cap_wd[CTRL_PAL_EN];
            swap   <= cap_wd[CTRL_SWAP];
        end
        if (rst) begin
            pal_en  <= 1'b0;
            swap    <= 1'b0;
        end
    end

    // ── Audio (core clock): ctrl words 6 / 7, irq -> fabric_irq[1] ──
    // The CPU samples its irq input every clock (one-clock path into ~400 CPU FFs, no synchronizer):
    // fr_irq, pinned under CPU_IRQ (X3Y14), splits the route from the core FF aud_irq into two short
    // one-clock hops (t5 s27 direct: -1.95 ns scaled). One clock more irq latency.
    logic fr_irq;
    generate if (AUDIO) begin : g_aud
        wire aud_irq;
        wire [AUD_STAT_BITS-1:0] aud_stat_c;
        logic                     aud_wr_q;
        logic [AUD_WSEL_BITS-1:0] aud_wsel_q;
        logic [AUD_WD_BITS-1:0]   aud_wd_q;
        logic [AUD_STAT_BITS-1:0] aud_stat_q;
        always_ff @(posedge clk) if (ce_awr) begin
            aud_wr_q   <= !rst && ctrl_wr;
            aud_wsel_q <= cap_cw[AUD_WSEL_BITS-1:0];
            aud_wd_q   <= cap_wd[AUD_WD_BITS-1:0];
            aud_stat_q <= aud_stat_c;
        end
        assign aud_stat = aud_stat_q;
        if (1) begin : g_i2s
            wire mclk, sclk, lrck, sdin;
            audio_i2s_core #(.SEL_DATA(CW_AUD_DATA), .SEL_CTRL(CW_AUD_CTRL), .DEC_BITS(AUD_WSEL_BITS),
                             .MCLK_BIT(AUD_MCLK_BIT)) aud (
                .clk, .ce(ce_aud), .rst, .wr(aud_wr_q), .wsel(CTRL_WORD_BITS'(aud_wsel_q)),
                .wdata(DATA_BITS'(aud_wd_q)), .status(aud_stat_c), .irq(aud_irq), .mclk, .sclk, .lrck, .sdin);
            assign aud_o = {ADC_MCLK_OFF, sdin, lrck, sclk, mclk};
        end
        wire cpu_irq;
        if (IRQ_FR) begin : g_irq_fr
            always_ff @(posedge clk) fr_irq <= aud_irq;
            assign cpu_irq = fr_irq;
        end else begin : g_irq_core
            assign fr_irq  = 1'b0;
            assign cpu_irq = aud_irq;
        end
        (* keep *) CPU_IRQ irq_inst (.IRQ0(1'b0), .IRQ1(cpu_irq), .IRQ2(1'b0), .IRQ3(1'b0));
    end else begin : g_noaud
        assign aud_stat = '0;
        assign aud_o    = '0;
        assign fr_irq   = 1'b0;
    end endgenerate
endmodule

// PmodVGA top (pin plan v4): PmodVGA J2 -> J3 (Bank0), J1 -> J5 (Bank1) (PMODVGA_SWAP 0), Pmod I2S2 in
// J13 (Bank3), FRAME_MARK J6.4 (Bank2, the other J6 pins inputs: PSRAM Pmod stays plugged).
module fb444h_d1 (output wire [7:0] j3, j5,
                  output wire frame_mark,
                  (* keep *) input wire [6:0] j6_in,
                  output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                  (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                  (* keep *) input wire adc_sdout);
    // IRQ_FR 0: keeps the packaged d1 s6 netlist (direct irq route +2.77 ns there).
    fb444h #(.PMODVGA(1), .IRQ_FR(0)) top (.pmod_o({j5, j3}), .frame_o(frame_mark),
                               .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
endmodule

// TinyVGA top (pin plan v4): TinyVGA in J5 (Bank1), I2S2 J13, FRAME_MARK J6.4, J6 inputs, J3 unused.
module fb444h_t5 (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                  output wire frame_mark,
                  (* keep *) input wire [6:0] j6_in,
                  output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                  (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                  (* keep *) input wire adc_sdout);
    wire [15:0] p;
    fb444h #(.PMODVGA(0), .IRQ_FR(1)) top (.pmod_o(p), .frame_o(frame_mark),
                               .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p[7:0];
endmodule
