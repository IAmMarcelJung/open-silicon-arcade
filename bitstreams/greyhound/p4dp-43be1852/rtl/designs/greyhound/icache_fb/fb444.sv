// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// fb444.sv — framebuffer + RGB444 VGA (Digilent PmodVGA) + palette, no cache (RGB444 design 1).
// Register map = icache_fb's (firmware for icache_fb images runs unchanged, palette off):
//   0x000000..0x007FFF  framebuffer, R/W, 160 px/row, 1 byte/px, SRAM = ADDR[14:12], 5 blocks
//                       = 160x120 (blocks 5..7 read 0). Byte = RGB332 ([7] r lsb, [6] g lsb,
//                       [5:4] r, [3:2] g, [1:0] b) or, PAL_EN, a palette index.
//   0x400000            R (any ctrl word): status, [0] ready = 1 (no cache), [10:8] audio status.
//                       W word 0: ignored (cache invalidate on icache_fb).
//   0x400004            W: FRAME_MARK, any write toggles frame_o.
//   0x400008            W: [0] PAL_EN (reset 0 = RGB332 shown with bits replicated),
//                       [1] PMODVGA_SWAP (reset 0: PmodVGA header J2 (G, HS, VS) in J3 = Bank0, J1 (R, B)
//                       in J5 = Bank1, as the board is built; 1: the other way round). Write both bits.
//   0x400018 / 0x40001C AUDIO (audio_i2s_core, Pmod I2S2): data (word 6) / ctrl (word 7),
//                       irq = fabric_irq[1] (CPU irq 17), as icache_fb AUDIO_OUT 1.
//   0x400400 + 4 i      W: palette entry i (0..255) = [11:8] R, [7:4] G, [3:0] B. Write-only, not
//                       initialised: write all 256 before PAL_EN. A write steals one scan-out read
//                       (one pixel may show the wrong colour for a clock).
//   0x800000..          reads give the status word, writes are ignored (no code window).
// Bus timing as icache_fb: REQ taken with GNT, RVALID 3 clocks later, 4 on an fb read. CPU_IF
// inputs only feed capture FFs (CE = GNT); SRAMs are accessed from those in S_ADDR.
// Needs ../../../lib/fabric_lib.sv, ../audio_i2s/audio_i2s_core.sv and fb_vga (icache_fb.sv).

`default_nettype none

module fb444 #(
    parameter bit AUDIO        = 1,               // audio_i2s_core on aud_o
    parameter int AUD_MCLK_BIT = 2,               // i2s MCLK = clk / 2^(bit+1): 2 = 256 Fs
    parameter bit FB_MUX_LUT   = 1                // fb read mux hand-mapped in LUT4 cells
)(
    output wire [15:0] pmod_o,                    // {J5 pins 10..7, 4..1, J3 pins 10..7, 4..1}
    output wire        frame_o,                   // FRAME_MARK toggle
    output wire [4:0]  aud_o                      // {adc mclk, sdin, lrck, sclk, mclk}
);
    // ── Bus ──
    localparam int DATA_BITS = 32;
    localparam int BYTE_BITS = 8;
    localparam int BE_BITS   = DATA_BITS / BYTE_BITS;
    localparam int WORD_LSB  = $clog2(BE_BITS);
    localparam int CODE_BIT  = 23;                // ADDR[23]: code window (absent here)
    localparam int CTRL_BIT  = 22;                // ADDR[22]: registers
    localparam int PAL_BIT   = 10;                // ADDR[10] in the ctrl region: palette
    localparam int CTRL_WORD_BITS = 8;            // ctrl word index ADDR[9:2]
    localparam logic [CTRL_WORD_BITS-1:0] CW_FRAME = 1, CW_PAL_EN = 2, CW_AUD_DATA = 6, CW_AUD_CTRL = 7;
    localparam int CTRL_PAL_EN = 0, CTRL_SWAP = 1;
    localparam int PMOD_BITS = 8;                 // signal pins per Pmod socket
    localparam int AUD_STAT_BITS = 3, AUD_STAT_LSB = 8;
    localparam int AUD_WSEL_BITS = 3;
    localparam int AUD_WD_BITS   = 8;
    localparam bit ADC_MCLK_OFF  = 1'b0;          // Pmod I2S2 ADC never clocked
    localparam bit STAT_READY    = 1'b1;

    // ── SRAMs ──
    localparam int SRAM_ABITS  = 10;
    localparam int FB_SRAMS    = 5;               // 160x120
    localparam int FB_SEL_BITS = 3;
    localparam int FB_SEL_LSB  = WORD_LSB + SRAM_ABITS;
    localparam int FB_WORD_BITS = SRAM_ABITS + FB_SEL_BITS;
    localparam int SHOW_ROWS   = 120;
    localparam int PAL_BITS    = 8;               // 256 entries
    localparam int RGB_BITS    = 12;
    localparam int AW          = FB_SEL_LSB + FB_SEL_BITS;   // captured address bits [AW-1:2]
    localparam int COLOR_PAL   = 2;

    // ── Fabric primitives ──
    wire clk, rst;
    (* keep *) Global_Clock clk_inst (.CLK(clk));
    (* keep *) WARMBOOT warmboot_inst (.SLOT0(1'b0), .SLOT1(1'b0), .SLOT2(1'b0), .SLOT3(1'b0),
                                       .BOOT(1'b0), .RESET(rst));

    wire                 REQ, WE;
    wire [BE_BITS-1:0]   BE;
    wire [23:0]          ADDR;
    wire [DATA_BITS-1:0] WDATA;
    logic                GNT, RVALID;
    logic [DATA_BITS-1:0] RDATA;
    peripheral_wrapper pw (.REQ, .WE, .BE, .ADDR, .WDATA, .GNT, .RVALID, .RDATA);

    // ── Request capture ──
    typedef enum logic [1:0] {S_IDLE, S_ADDR, S_LOOK, S_FBRD} state_t;
    state_t st;
    wire a_fb   = !ADDR[CODE_BIT] && !ADDR[CTRL_BIT];
    wire a_ctrl = !ADDR[CODE_BIT] && ADDR[CTRL_BIT];
    wire take   = REQ && GNT;

    logic                 q_we, q_fb, q_ctrl;
    logic [BE_BITS-1:0]   q_be;
    logic [AW-1:WORD_LSB] q_a;                    // word address
    logic [DATA_BITS-1:0] wd;
    wire cpu_acc = st == S_ADDR;
    wire cpu_fb  = cpu_acc && q_fb;
    wire [CTRL_WORD_BITS-1:0] q_cw = q_a[WORD_LSB +: CTRL_WORD_BITS];
    wire ctrl_wr = cpu_acc && q_ctrl && q_we && !q_a[PAL_BIT];
    wire pal_wr  = cpu_acc && q_ctrl && q_we && q_a[PAL_BIT];

    // ── Framebuffer SRAMs: CPU fb access in S_ADDR, else the display read ──
    localparam int RD_LAT = 2;                    // rd_addr -> registered fb word
    wire                    rd_req;
    wire [FB_WORD_BITS-1:0] rd_addr;
    logic                   rd_ok, rd_ok_q;
    logic [FB_SEL_BITS-1:0] fb_sel_d;
    logic                   fb_z4;                // fb_sel_d == 4
    logic [DATA_BITS-1:0]   fb_q;
    wire  [FB_SEL_BITS-1:0] cpu_sel = q_a[FB_SEL_LSB +: FB_SEL_BITS];
    wire  [FB_SEL_BITS-1:0] rd_sel  = rd_addr[SRAM_ABITS +: FB_SEL_BITS];
    wire  [SRAM_ABITS-1:0]  fb_addr = cpu_fb ? q_a[WORD_LSB +: SRAM_ABITS] : rd_addr[SRAM_ABITS-1:0];
    wire                    fb_wr   = cpu_fb && q_we;
    logic [DATA_BITS-1:0]   cpu_bm;
    always_comb for (int k = 0; k < BE_BITS; k++) cpu_bm[k*BYTE_BITS +: BYTE_BITS] = {BYTE_BITS{q_be[k]}};

    wire [DATA_BITS-1:0] fb_dout [FB_SRAMS];
    for (genvar i = 0; i < FB_SRAMS; i++) begin : g_fb
        wire wen = fb_wr && cpu_sel == i;
        sram_1024x32 fb_sram (
            .men (1'b1), .wen (wen), .ren (!fb_wr),
            .addr(fb_addr), .bm(cpu_bm), .din(wd), .dout(fb_dout[i])
        );
    end
    localparam int MUX_LO = 4;                    // blocks 0..3 in two LUT4 per bit (as icache_fb)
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

    // ── Palette: 256 x 12 in its own SRAM; CPU write in S_ADDR, else the scan-out read ──
    wire [PAL_BITS-1:0]  pal_idx;
    wire [DATA_BITS-1:0] pal_dout;
    logic                pal_en, swap;
    sram_1024x32 pal_sram (
        .men (1'b1), .wen (pal_wr), .ren (!pal_wr),
        .addr(SRAM_ABITS'(pal_wr ? q_cw : pal_idx)),
        .bm  ({DATA_BITS{1'b1}}), .din(wd), .dout(pal_dout)
    );

    // ── Display ──
    wire vga_line;
    wire [13:0] disp;                             // {vs, hs, b[3:0], g[3:0], r[3:0]}
    fb_vga #(.SHOW_ROWS(SHOW_ROWS), .ADDR_BITS(FB_WORD_BITS), .RD_LAT(RD_LAT), .COLOR(COLOR_PAL)) vga (
        .clk, .rst, .rd_req, .rd_addr, .rd_ok(rd_ok_q), .rd_word(fb_q), .pins(disp),
        .line_o(vga_line), .pal_en, .pal_idx, .pal_rgb(pal_dout[RGB_BITS-1:0]), .pal_rd(), .pal_ok(1'b0));
    // PmodVGA headers (pins 1-4, 7-10): J1 = R0-3, B0-3; J2 = G0-3, HS, VS, NC, NC. One registered
    // 2:1 stage by the pads places them in either socket (colour and sync both one clock later).
    wire [PMOD_BITS-1:0] hdr_j1 = {disp[11:8], disp[3:0]};
    wire [PMOD_BITS-1:0] hdr_j2 = {2'b00, disp[13:12], disp[7:4]};
    logic [2*PMOD_BITS-1:0] pmod_q;
    always_ff @(posedge clk) pmod_q <= swap ? {hdr_j2, hdr_j1} : {hdr_j1, hdr_j2};   // {J5, J3}
    assign pmod_o = pmod_q;

    // ── Control ──
    wire [AUD_STAT_BITS-1:0] aud_stat;
    wire [DATA_BITS-1:0] stat_word = DATA_BITS'(STAT_READY) | DATA_BITS'(aud_stat) << AUD_STAT_LSB;
    logic frame_q;
    assign frame_o = frame_q;

    always_ff @(posedge clk) begin
        RVALID   <= 1'b0;
        fb_sel_d <= cpu_fb ? cpu_sel : rd_sel;
        fb_z4    <= (cpu_fb ? cpu_sel : rd_sel) == FB_SEL_BITS'(MUX_LO);
        fb_q     <= fb_rd;
        rd_ok    <= rd_req && !cpu_fb;
        rd_ok_q  <= rd_ok;
        if (GNT) begin
            q_we   <= WE;
            q_fb   <= a_fb;
            q_ctrl <= a_ctrl;
            q_be   <= BE;
            q_a    <= ADDR[AW-1:WORD_LSB];
            wd     <= WDATA;
        end
        if (st == S_LOOK) RDATA <= stat_word;
        if (st == S_FBRD) RDATA <= fb_q;
        if (ctrl_wr && q_cw == CW_FRAME) frame_q <= !frame_q;
        if (ctrl_wr && q_cw == CW_PAL_EN) begin
            pal_en <= wd[CTRL_PAL_EN];
            swap   <= wd[CTRL_SWAP];
        end
        case (st)
            S_IDLE: if (take) begin st <= S_ADDR; GNT <= 1'b0; end
            S_ADDR: st <= S_LOOK;
            S_LOOK: if (q_fb && !q_we) st <= S_FBRD;
                    else begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
            S_FBRD: begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
            default: st <= S_IDLE;
        endcase
        if (rst) begin
            st      <= S_IDLE;
            GNT     <= 1'b0;
            RVALID  <= 1'b0;
            rd_ok   <= 1'b0;
            rd_ok_q <= 1'b0;
            frame_q <= 1'b0;
            pal_en  <= 1'b0;
            swap    <= 1'b0;
        end else if (st == S_IDLE && !take) GNT <= 1'b1;
    end

    // ── Audio: ctrl words 6 / 7, irq -> fabric_irq[1]; write port + status registered (core by its pins) ──
    generate if (AUDIO) begin : g_aud
        wire aud_irq;
        wire [AUD_STAT_BITS-1:0] aud_stat_c;
        logic                     aud_wr_q;
        logic [AUD_WSEL_BITS-1:0] aud_wsel_q;
        logic [AUD_WD_BITS-1:0]   aud_wd_q;
        logic [AUD_STAT_BITS-1:0] aud_stat_q;
        always_ff @(posedge clk) begin
            aud_wr_q   <= !rst && ctrl_wr;
            aud_wsel_q <= q_cw[AUD_WSEL_BITS-1:0];
            aud_wd_q   <= wd[AUD_WD_BITS-1:0];
            aud_stat_q <= aud_stat_c;
        end
        assign aud_stat = aud_stat_q;
        if (1) begin : g_i2s                        // name as icache_fb (place script)
            wire mclk, sclk, lrck, sdin;
            audio_i2s_core #(.SEL_DATA(CW_AUD_DATA), .SEL_CTRL(CW_AUD_CTRL), .DEC_BITS(AUD_WSEL_BITS),
                             .MCLK_BIT(AUD_MCLK_BIT)) aud (
                .clk, .rst, .wr(aud_wr_q), .wsel(CTRL_WORD_BITS'(aud_wsel_q)), .wdata(DATA_BITS'(aud_wd_q)),
                .status(aud_stat_c), .irq(aud_irq), .mclk, .sclk, .lrck, .sdin);
            assign aud_o = {ADC_MCLK_OFF, sdin, lrck, sclk, mclk};
        end
        (* keep *) CPU_IRQ irq_inst (.IRQ0(1'b0), .IRQ1(aud_irq), .IRQ2(1'b0), .IRQ3(1'b0));
    end else begin : g_noaud
        assign aud_stat = '0;
        assign aud_o    = '0;
    end endgenerate
endmodule

// Design 1 top (TOP=fb444_d1, pcf fb444_d1.pcf): PmodVGA in J3 + J5 (Bank0 + Bank1, either orientation:
// PMODVGA_SWAP), Pmod I2S2 in J13 (Bank3; DAC row, ADC row unused: MCLK low, rest inputs), FRAME_MARK J6.4
// (Bank2; the other J6 pins are inputs: the PSRAM Pmod may stay plugged, its CS# pull-up deselects it).
// j3[k] / j5[k] = socket pin 1-4 (k 0-3), 7-10 (k 4-7).
module fb444_d1 (output wire [7:0] j3, j5,
                 output wire frame_mark,
                 (* keep *) input wire [6:0] j6_in,  // PSRAM Pmod stays plugged: J6 pins except .4 high-Z
                 output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                 (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                 (* keep *) input wire adc_sdout);
    fb444 top (.pmod_o({j5, j3}), .frame_o(frame_mark), .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
endmodule
