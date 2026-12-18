// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// icache_fb.sv — Doom framebuffer + instruction cache for code in a Pmod QSPI flash/PSRAM.
//
// Firmware sets REG_XIF_OR_PERIPH = 1. CPU map (byte offsets from FABRIC_BASE):
//   0x000000..0x007FFF  framebuffer, R/W, vga_framebuffer_periph map: 160 px/row, 1 byte/px
//                       ([7] r lsb, [6] g lsb, [5:4] r, [3:2] g, [1:0] b), SRAM = ADDR[14:12];
//                       FB_SRAMS blocks exist (others read 0): 5 = 160x120; 4 = letterbox,
//                       rows 0..99 shown centred (Doom needs VIDEO_Y0 = 0 for it).
//                       TAG_IN_FB: the last fb SRAM's tail (above row 119) holds the tags
//                       ({valid, tag}, 0 = invalid).
//   0x400000            R (any word): [0] ready (tags cleared, engine idle), [1] engine busy
//                       W: [0] = 1 invalidates all lines (CPU polls ready); tags in their own SRAM
//                       only. TAG_IN_FB: software invalidate, the CPU writes 0 to every tag word
//                       (fb tail, live), then [0] = 1 here = tags valid (until then every access
//                       misses and ready stays low): after configuration and after writing code.
//   0x400004            W: FRAME_MARK, any write toggles frame_o (logic-analyzer frame timing).
// COLOR 3 (PmodVGA RGB444, TAG_IN_FB, 256 lines): the fb byte is a palette index; palette entry i =
//                       bits [27:16] ({R, G, B} 4 bits each) of tag-tail word i of the last fb SRAM
//                       (fb byte offset FB_LAST * 4 KB + 0xC00 + 4 i + 2: halfword store). Software tag
//                       invalidates must then write lanes 0-1 only (sh / sb), not whole words.
// COLOR 2 (PmodVGA RGB444, palette in its own SRAM, register map as fb444 / RGB444 design 1):
//   0x400008            W: [0] PAL_EN (reset 0 = RGB332 shown with bits replicated; 1 = fb byte = palette index).
//   0x400400 + 4 i      W: palette entry i (0..255) = [11:8] R, [7:4] G, [3:0] B. Write-only, not initialised:
//                       write all 256 before PAL_EN. A write steals one scan-out read (one pixel may show the
//                       wrong colour for a clock).
//   0x400018 / 0x40001C AUDIO: audio core data (word 6) / ctrl (word 7); its status {nxt empty,
//                       underrun, irq} reads as status [10:8]; irq = fabric_irq[1] (CPU irq 17).
//                       AUDIO_OUT 0: audio_pwm_core (../audio_pwm), sample clock = 3 VGA lines
//                       (10.49 kHz); 1: audio_i2s_core (../audio_i2s, Pmod I2S2), Fs = clk/2048.
//   0x800000..          code window, 2^CODE_BITS bytes = store CODE_BASE + offset. R: cached.
//                       W (CODE_STORE PSRAM, 32-bit stores only): written to the PSRAM, not to
//                       the cache: invalidate after copying code.
//   0xC00000..          DCACHE_KB: data window, 2^DWIN_BITS bytes = PSRAM DATA_BASE + offset.
//                       R: data cache (direct mapped, own SRAM, tags beside the code tags).
//                       W (any byte enables): write-through, a cached line is updated, a miss does
//                       not allocate. POST_WR: one posted write (the CPU goes on, a second write or
//                       any line fill waits until it is in the PSRAM), else the CPU waits for it.
//                       Invalidate = both caches. Status [2] = no posted write pending.
// Cache: direct mapped, CACHE_KB data (CACHE_KB/4 SRAMs), tags in their own SRAM or (TAG_IN_FB)
// in the last fb SRAM; LINE_B-byte lines filled by qspi_mem (../psram_qspi). Transfers: REQ
// taken with GNT, RVALID 3 clocks later (4-clock transfer) on a hit, fb write or register access,
// 4 later on an fb read. CPU_IF inputs only feed capture FFs (CE = GNT); the SRAMs are read from
// those in the next clock (S_ADDR), SRAM data is registered before RDATA. Miss: line fill, then
// the request replays from S_ADDR.
// Display back-end (DISPLAY): reads fb words through rd_req/rd_addr; the word arrives registered
// RD_LAT = 2 clocks after rd_addr with rd_ok = that read happened (CPU fb and tag accesses take
// the port).
// Design rule: Pmod select and SRAM WEN come from FFs reset by the WARMBOOT RESET.
// Needs ../../../lib/fabric_lib.sv, ../psram_qspi/qspi_mem.sv (AUDIO: ../audio_pwm/audio_pwm_core.sv,
// ../audio_i2s/audio_i2s_core.sv).

`default_nettype none

module icache_fb #(
    parameter int CACHE_KB   = 8,                 // 4, 8 or 16
    parameter int LINE_B     = 32,                // 16, 32 or 64
    parameter int CODE_STORE = 0,                 // 0 = Pmod flash (read only), 1 = Pmod PSRAM
    parameter int FB_SRAMS   = 5,                 // 5 = 160x120, 4 = 160x100
    parameter bit TAG_IN_FB  = 1,                 // tags in the last fb SRAM (fullscreen only)
    parameter int DISPLAY    = 0,                 // 0 = VGA (fb_vga)
    parameter int CODE_BITS  = 20,                // code window size, log2 bytes
    parameter int DCACHE_KB  = 0,                 // 0 = no data window, else = CACHE_KB (PSRAM store)
    parameter bit POST_WR    = 0,                 // DCACHE_KB: one posted write
    parameter bit EARLY      = 0,                 // early restart: answer once the word is in
    parameter bit EARLY_WRAP = 1,                 // EARLY: critical word first (wrapped burst)
    parameter bit FB_MUX_LUT = 1,                 // fb read mux hand-mapped in LUT4 cells (fewer LC)
    parameter bit HIT_REG    = 0,                 // cache hit registered (S_CHK): +1 clk, no SRAM -> GNT
    parameter int DWIN_BITS  = 21,                // data window size, log2 bytes
    parameter logic [23:0] DATA_BASE = 24'h0,     // PSRAM address of data window offset 0
    parameter logic [23:0] CODE_BASE = DCACHE_KB ? 24'h1 << DWIN_BITS : 24'h0,  // store address of code offset 0
    parameter bit IN_REG     = 1,                 // Pmod D0-D3 through the IO-tile register
    parameter bit CS_DIRECT  = 0,                 // PSRAM store only, no '138: A0 = RAM0 CS#
    parameter bit AUDIO      = 0,                 // L's audio core, pins on aud_o
    parameter int AUDIO_OUT  = 0,                 // AUDIO: 0 = pwm (VGA only), 1 = i2s
    parameter int AUD_MCLK_BIT = 2,               // i2s MCLK = clk / 2^(bit+1): 2 = 256 Fs, 0 = 1024 Fs
    parameter int COLOR      = 0,                 // fb_vga: 0 TinyVGA RGB222 dither, 1 PmodVGA RGB332 replicated,
                                                  // 2 PmodVGA palette in its own SRAM, 3 palette in the tag tail
    parameter int CLK_MIN_KHZ = 15625,            // slowest clk: >= ~20.5 MHz a 32 B PSRAM fill fits tCEM (no split)
    parameter int DISP_PINS  = COLOR ? 14 : 8,
    parameter int AUD_PINS   = AUDIO_OUT ? 5 : 3
)(
    output wire [DISP_PINS-1:0] disp_o,           // VGA: {vs, hs, b, g, r} (2 bits each; COLOR 3: 4)
    output wire                 pmod_clk,
    output wire [2:0]           pmod_a,
    inout  wire [3:0]           pmod_d,
    output wire                 frame_o,          // FRAME_MARK toggle
    output wire [AUD_PINS-1:0]  aud_o             // AUDIO pwm: {amp gain, amp ~shutdown, audio};
                                                  // i2s: {adc mclk, sdin, lrck, sclk, mclk}
);
    localparam int STORE_FLASH = 0, STORE_PSRAM = 1;
    localparam bit PSRAM = CODE_STORE == STORE_PSRAM;
    localparam int DISP_VGA = 0;
    localparam int COL_OWN_PAL = 2, COL_TAIL_PAL = 3;
    localparam bit TPAL = COLOR == COL_TAIL_PAL;   // palette in the tag tail, read by the scan-out
    localparam bit OPAL = COLOR == COL_OWN_PAL;    // palette in its own SRAM (PAL_EN, written via ctrl)
    localparam int PAL_LSB = 16, PAL_BITS = 12;    // palette entry bits in a tail word (lanes 2-3)

    // ── Bus ──
    localparam int DATA_BITS = 32;
    localparam int BYTE_BITS = 8;
    localparam int BE_BITS   = DATA_BITS / BYTE_BITS;
    localparam int WORD_LSB  = $clog2(BE_BITS);
    localparam int CODE_BIT  = 23;                // ADDR[23]: code window
    localparam int CTRL_BIT  = 22;                // ADDR[22]: registers (with ADDR[23]: data window)
    localparam bit DC        = DCACHE_KB != 0;
    localparam bit PW        = DC && POST_WR;
    localparam bit HW_SWEEP  = !TAG_IN_FB;        // tag SRAM: hardware invalidate sweep
    localparam bit ER        = EARLY && PW;       // needs the engine address register (ea)
    localparam bit ERW       = ER && EARLY_WRAP;  // else the line streams from word 0
    localparam int CTRL_INVAL = 0;
    localparam int CTRL_WORD_BITS = 8;            // ctrl word index ADDR[9:2]
    localparam logic [CTRL_WORD_BITS-1:0] CW_CACHE = 0, CW_FRAME = 1, CW_PAL_EN = 2, CW_AUD_DATA = 6, CW_AUD_CTRL = 7;
    localparam int CTRL_PAL_EN = 0;               // OPAL: ctrl word 2 bit
    localparam int PAL_ADDR_BIT = 10;             // OPAL: ADDR[10] in the ctrl region = palette entries
    localparam int AUD_STAT_BITS = 3, AUD_STAT_LSB = 8;   // audio status in the status word
    localparam int AUD_WSEL_BITS = 3;             // ctrl word bits the audio core decodes
    localparam int AUD_WD_BITS   = 8;             // audio write data in use (one sample / ctrl bits)
    localparam bit AMP_GAIN_6DB  = 1'b1;          // Pmod AMP2 GAIN: 1 = 6 dB
    localparam int AUD_PWM = 0, AUD_I2S = 1;      // AUDIO_OUT
    localparam int AUD_PWM_PINS = 3, AUD_I2S_PINS = 5;
    localparam bit ADC_MCLK_OFF = 1'b0;           // i2s: Pmod I2S2 ADC never clocked

    // ── SRAMs ──
    localparam int NUM_SRAM    = 7;
    localparam int SRAM_ABITS  = 10;
    localparam int SRAM_WORDS  = 1 << SRAM_ABITS;
    localparam int SRAM_BYTES  = SRAM_WORDS * BE_BITS;
    localparam int FB_SEL_BITS = 3;
    localparam int FB_SEL_LSB  = WORD_LSB + SRAM_ABITS;
    localparam int FB_WORD_BITS = SRAM_ABITS + FB_SEL_BITS;
    localparam int FB_LAST     = FB_SRAMS - 1;
    localparam int FB_W        = 160;
    localparam int FULL_ROWS   = 120;
    localparam int LBOX_ROWS   = 100;
    localparam int SHOW_ROWS   = FB_SRAMS * SRAM_BYTES >= FULL_ROWS * FB_W ? FULL_ROWS : LBOX_ROWS;
    localparam int FB_USED_LAST = SHOW_ROWS * FB_W / BE_BITS - FB_LAST * SRAM_WORDS;

    // ── Cache geometry ──
    localparam int CACHE_B    = CACHE_KB * 1024;
    localparam int DATA_SRAMS = CACHE_B / SRAM_BYTES;
    localparam int OFF_BITS   = $clog2(LINE_B);   // byte in line
    localparam int CIDX_BITS  = $clog2(CACHE_B);  // byte in cache
    localparam int LIDX_BITS  = CIDX_BITS - OFF_BITS;
    localparam int WIDX_BITS  = CIDX_BITS - WORD_LSB;
    localparam int BANK_BITS  = DATA_SRAMS > 1 ? $clog2(DATA_SRAMS) : 1;
    localparam int BANKS      = DATA_SRAMS + DC;  // DC: the D$ SRAM is the last bank
    localparam int AW         = DC && DWIN_BITS > CODE_BITS ? DWIN_BITS : CODE_BITS;  // captured offset
    localparam int TAG_BITS   = AW - CIDX_BITS;
    localparam int TAG_W      = TAG_BITS + 1;     // {valid, tag}
    localparam int LINES      = 1 << LIDX_BITS;
    localparam int TIDX_BITS  = LIDX_BITS + DC;   // tag index: DC {!data, line}
    localparam int TAIL_BITS  = SRAM_ABITS - TIDX_BITS;   // TAG_IN_FB: tags at {1..1, index}
    localparam int ST_WORD_BYTES = BE_BITS;

`ifndef SYNTHESIS
    initial begin
        if (FB_SRAMS + DATA_SRAMS + (TAG_IN_FB ? 0 : 1) + OPAL > NUM_SRAM) $error("icache_fb: too many SRAMs");
        if (OPAL && DISPLAY != DISP_VGA) $error("icache_fb: COLOR 2 needs VGA");
        if (DATA_SRAMS < 1 || (1 << $clog2(DATA_SRAMS)) != DATA_SRAMS) $error("icache_fb: CACHE_KB");
        if (LIDX_BITS > SRAM_ABITS || TAG_BITS < 1) $error("icache_fb: geometry");
        if (TAG_IN_FB && SRAM_WORDS - (LINES << DC) < FB_USED_LAST) $error("icache_fb: no fb tail for the tags");
        if (TAG_W > 2 * BYTE_BITS) $error("icache_fb: tag wider than two byte lanes");
        if (DC && (DCACHE_KB != CACHE_KB || DATA_SRAMS != 1 || !PSRAM || !TAG_IN_FB))
            $error("icache_fb: D$ needs CACHE_KB = DCACHE_KB = 4, PSRAM store, tags in the fb");
        if (EARLY && !PW) $error("icache_fb: EARLY needs DCACHE_KB + POST_WR");
        if (AUDIO && AUDIO_OUT == AUD_PWM && DISPLAY != DISP_VGA) $error("icache_fb: AUDIO pwm needs the VGA line strobe");
        if (AUDIO && AUD_PINS != (AUDIO_OUT == AUD_I2S ? AUD_I2S_PINS : AUD_PWM_PINS)) $error("icache_fb: AUD_PINS");
        if (TPAL && (!TAG_IN_FB || DC || LINES != 256 || TAG_W > PAL_LSB || DISPLAY != DISP_VGA))
            $error("icache_fb: COLOR 3 needs 256 tag words in the fb tail (no D$), tags below bit 16, VGA");
        if (DC && (CODE_BASE[CODE_BITS-1:0] != 0 || DATA_BASE[DWIN_BITS-1:0] != 0))
            $error("icache_fb: store bases must be window aligned");
    end
`endif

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

    // ── Line fill / store engine ──
    localparam int  SEL_BITS = 3;
    localparam logic [SEL_BITS-1:0] SEL_FLASH = 3'd0, SEL_RAM0 = 3'd1;
    localparam logic [SEL_BITS-1:0] SEL_RAM0_DIRECT = 3'b110;   // A0 low, A1/A2 high
    localparam logic [SEL_BITS-1:0] SEL_CHIP = CS_DIRECT ? SEL_RAM0_DIRECT : PSRAM ? SEL_RAM0 : SEL_FLASH;
    localparam logic [7:0] FLASH_RD = 8'hEB, PSRAM_RD = 8'h0B, PSRAM_WR = 8'h38;
    localparam logic [7:0] MODE_CONT = 8'hA0;
    localparam int  FLASH_WAIT = 6, FLASH_MODE_CYC = 2, PSRAM_WAIT = 4;
    localparam int  TCEM_CLK = 200;               // cap; qspi_mem also limits to its TCEM_NS at CLK_MIN_KHZ
    localparam logic [OFF_BITS-1:0] LEN_LINE = OFF_BITS'(LINE_B - 1);
    localparam logic [OFF_BITS-1:0] LEN_WORD = OFF_BITS'(ST_WORD_BYTES - 1);
    // store address bits in use (engine ADDR_W)
    localparam int  ST_CODE_W = CODE_BASE == 0 ? CODE_BITS : $clog2(CODE_BASE + (24'h1 << CODE_BITS));
    localparam int  ST_DATA_W = $clog2(DATA_BASE + (24'h1 << DWIN_BITS));
    localparam int  ST_ADDR_W = DC && ST_DATA_W > ST_CODE_W ? ST_DATA_W : ST_CODE_W;

    logic                eng_req;
    wire                 eng_we;
    wire  [23:0]         eng_addr;
    wire  [OFF_BITS-1:0] eng_len;
    wire                 eng_busy, eng_rd_valid, eng_wr_next;
    wire  [7:0]          eng_rd_data, eng_wr_data;
    wire                 sck, sio_oe;
    wire  [SEL_BITS-1:0] sel;
    wire  [3:0]          sio_o, sio_i;

    qspi_mem #(
        .SCK_HALF(1), .SEL_BITS(SEL_BITS), .SEL_IDLE('1), .N_CHIPS(1),
        .CHIP_SEL(SEL_CHIP), .CHIP_FLASH(!PSRAM),
        .RD_CMD(PSRAM ? PSRAM_RD : FLASH_RD), .RD_WAIT(PSRAM ? PSRAM_WAIT : FLASH_WAIT),
        .MODE_CYC(PSRAM ? 0 : FLASH_MODE_CYC), .MODE_BYTE(MODE_CONT), .QPI(PSRAM), .CONT(!PSRAM),
        .WRITE(PSRAM), .WR_CMD(PSRAM_WR), .INIT(1), .TCEM_CLK(PSRAM ? TCEM_CLK : 0), .CLK_MIN_KHZ(CLK_MIN_KHZ),
        .LEN_BITS(OFF_BITS), .OFF_BITS(OFF_BITS), .ADDR_LSB(DC ? 0 : PSRAM ? WORD_LSB : OFF_BITS),
        .ADDR_W(ST_ADDR_W), .IN_REG(IN_REG), .WRAP(ERW),
        .RD_EVEN(PSRAM)                           // odd-start reads (tCEM continuations) go out even
    ) eng (
        .clk, .rst, .req(eng_req), .req_we(eng_we), .req_sel(SEL_CHIP),
        .req_addr(eng_addr), .req_len(eng_len), .busy(eng_busy),
        .rd_data(eng_rd_data), .rd_valid(eng_rd_valid), .wr_data(eng_wr_data), .wr_next(eng_wr_next),
        .sck, .sel, .sio_o, .sio_oe, .sio_i
    );

    assign pmod_clk = sck;
    assign pmod_a   = sel;
    generate if (IN_REG) begin : g_iotile
        for (genvar i = 0; i < 4; i++) begin : g_d
            IO_1_bidirectional_frame_config_pass io (
                .PAD(pmod_d[i]), .I(sio_o[i]), .T(!sio_oe), .O(), .Q(sio_i[i]));
        end
    end else begin : g_iobuf
        assign pmod_d = sio_oe ? sio_o : 4'bz;
        assign sio_i  = pmod_d;
    end endgenerate

    // ── Request capture: CPU_IF -> FFs only (CE = GNT); the access runs in S_ADDR ──
    typedef enum logic [2:0] {S_IDLE, S_ADDR, S_LOOK, S_FBRD, S_MISS, S_FILL, S_WR, S_CHK} state_t;
    state_t st;

    wire a_data = DC && ADDR[CODE_BIT] && ADDR[CTRL_BIT];
    wire a_code = ADDR[CODE_BIT] && !a_data;
    wire a_fb   = !ADDR[CODE_BIT] && !ADDR[CTRL_BIT];
    wire take   = REQ && GNT;

    logic                        q_we, q_code, q_data, q_fb, q_fetch, q_tagok;
    logic                        q_wtag;           // write into the tagged fb block (tail: tags)
    logic [SRAM_ABITS-1:0]       cpu_a_q;          // TAG_IN_FB: tagged-block address of the request
    logic                        look_ok, need_hit;   // S_LOOK: respond / respond on a tag match
    logic [BE_BITS-1:0]          q_be;
    logic [AW-1:WORD_LSB]        q_a;              // word address
    logic [DATA_BITS-1:0]        wd;               // captured WDATA (PSRAM: shifted out)
    wire  q_cache = q_code || q_data;              // code or data window
    wire  q_ctrl  = !q_cache && !q_fb;
    wire  cpu_acc = st == S_ADDR;
    wire  cpu_fb  = cpu_acc && q_fb;
    logic                        sweep_r, sweep_ph;   // HW_SWEEP: clearing all tags
    wire                         sweep = HW_SWEEP && sweep_r;
    logic                        tags_set;         // !HW_SWEEP: software cleared the tags
    wire                         tags_ok = HW_SWEEP || tags_set;
    logic [TIDX_BITS-1:0]        scnt;
    logic                        tag_wr;           // first fill clock: tag write
    logic [OFF_BITS-1:0]         fcnt;             // fill byte; DC writes: byte being written
    logic                        wr_go;            // S_WR: write issued
    logic                        dhit_q;           // S_WR: data write hits a cached line
    logic                        wp, w_iss;        // PW: posted write pending / issued to the engine
    logic                        posted;           // PW, S_WR: this request is posted (line update)
    logic [DATA_BITS-1:0]        wd2;              // PW: posted write data, shifted out
    logic [23:0]                 ea;               // PW: engine address (fill or posted write)
    logic [OFF_BITS-1:0]         elen;             // PW: posted write length
    // ER: the line streams in from the missed word (wrapping) while the CPU goes on
    localparam int LW_BITS = OFF_BITS - WORD_LSB;  // word in line
    logic                        filling;          // ER: fill stream running (line, first word: ea)
    logic                        retry_q;          // ER: S_ADDR read lost or word not in yet
    logic                        hit_q;            // HIT_REG: S_LOOK tag match, decided in S_CHK
    logic                        rty_q;            // HIT_REG: retry_q of that lookup
    logic                        inval_q;          // ctrl invalidate, one clock after the write

    wire [LIDX_BITS-1:0] q_lidx = q_a[CIDX_BITS-1:OFF_BITS];
    wire [TAG_BITS-1:0]  q_tag  = q_a[AW-1:CIDX_BITS];
    // tag index of the request: DC {code window, line}
    wire [TIDX_BITS-1:0] q_tidx = TIDX_BITS'({!q_data, q_lidx});

    // Engine handshake: req held until busy is seen; done = neither.
    wire eng_done = !eng_req && !eng_busy;

    // ── Tags: {valid, tag} per line ──
    // Tag writes (sweep, fill) are decided here and done from FFs one clock later (tw_*).
    // TAG_IN_FB: sweep writes every other clock (display reads); a CPU fb access waits in S_ADDR.
    wire                 sweep_wr = sweep && (!TAG_IN_FB || sweep_ph);
    wire                 tag_wen  = sweep_wr || tag_wr;
    wire [TIDX_BITS-1:0] tag_idx  = sweep ? scnt : q_tidx;
    logic                tw_en_q, tw_sweep_q;
    logic [TIDX_BITS-1:0] tw_idx_q;
    wire  [TIDX_BITS-1:0] tw_idx  = HW_SWEEP ? tw_idx_q : q_tidx;   // q_a holds during the fill
    wire [TAG_W-1:0]     tw_din   = tw_sweep_q ? '0 : {1'b1, q_tag};
    wire                 tag_acc  = tw_en_q || (cpu_acc && q_cache);
    wire [DATA_BITS-1:0] tag_dout;
    // Compare in 2-bit slices (named nets, pinned next to the tag SRAM).
    localparam int EQ_W = TAG_W + (TAG_W % 2);
    localparam int EQ_SLICES = EQ_W / 2;
    wire [EQ_W-1:0] eq_ram = EQ_W'(tag_dout[TAG_W-1:0]);
    wire [EQ_W-1:0] eq_req = EQ_W'({1'b1, q_tag});
    (* keep *) wire [EQ_SLICES-1:0] tag_eq_part;
    for (genvar k = 0; k < EQ_SLICES; k++) begin : g_eq
        assign tag_eq_part[k] = eq_ram[2*k +: 2] == eq_req[2*k +: 2];
    end
    (* keep *) wire tag_eq = &tag_eq_part;          // pinned beside the slices (hit -> GNT path)

    generate if (!TAG_IN_FB) begin : g_tag_sram
        sram_1024x32 tag_sram (
            .men (1'b1), .wen (tw_en_q), .ren (!tw_en_q),
            .addr(SRAM_ABITS'(tw_en_q ? tw_idx_q : q_tidx)),
            .bm  ({DATA_BITS{1'b1}}),
            .din (DATA_BITS'(tw_din)),
            .dout(tag_dout)
        );
    end endgenerate

    // ── Data SRAMs ──
    // Fill: a byte per rd_valid at fcnt. DC write hit: the byte the engine takes (wr_next) at fcnt.
    // ER: fill bytes go to the registered line while the CPU goes on; a write-hit byte (S_WR, no
    // stream then) stays in the CPU's own word = q_a.
    // ER: the stream's line / first word / cache = the engine address register (held by the fill)
    wire [LIDX_BITS-1:0] f_lidx  = ea[CIDX_BITS-1:OFF_BITS];
    wire [LW_BITS-1:0]   f_start = ERW ? ea[OFF_BITS-1:WORD_LSB] : '0;
    wire                 f_data  = ea[23:DWIN_BITS] == DATA_BASE[23:DWIN_BITS];
    wire [WIDX_BITS-1:0] fill_w = {ER ? f_lidx : q_lidx, fcnt[OFF_BITS-1:WORD_LSB]};
    wire fill_we = (ER ? filling : st == S_FILL) && eng_rd_valid;
    wire byte_st = ER ? fill_we : st == S_FILL || (DC && st == S_WR);
    wire [WIDX_BITS-1:0] code_w = byte_st ? fill_w : q_a[CIDX_BITS-1:WORD_LSB];
    wire fill_data = ER ? f_data : q_data;
    // ER, S_ADDR: the read is lost (fill byte write) or the word of the filling line is not in yet
    wire [LW_BITS-1:0] q_word = q_a[OFF_BITS-1:WORD_LSB];
    wire [LW_BITS-1:0] f_done = fcnt[OFF_BITS-1:WORD_LSB] - f_start;    // words complete
    wire f_line  = filling && q_lidx == f_lidx && (!DC || q_data == f_data);
    wire retry_d = ER && q_cache && (fill_we || (f_line && LW_BITS'(q_word - f_start) >= f_done));
    wire dwr_we  = DC && st == S_WR && dhit_q && (PW ? posted : eng_wr_next);
    wire [BYTE_BITS-1:0] st_byte = DC && st == S_WR ? wd[BYTE_BITS-1:0] : eng_rd_data;
    logic [BE_BITS-1:0] lane;
    always_comb for (int k = 0; k < BE_BITS; k++) lane[k] = fcnt[WORD_LSB-1:0] == k;
    logic [DATA_BITS-1:0] lane_bm;
    always_comb for (int k = 0; k < BE_BITS; k++) lane_bm[k*BYTE_BITS +: BYTE_BITS] = {BYTE_BITS{lane[k]}};

    wire [DATA_BITS-1:0] code_dout [BANKS];
    for (genvar i = 0; i < BANKS; i++) begin : g_data
        wire is_d     = DC && i == BANKS - 1;
        wire bank_hit = DC ? fill_data == is_d : DATA_SRAMS == 1 || code_w[WIDX_BITS-1 -: BANK_BITS] == i;
        wire wen = (fill_we && bank_hit) || (is_d && dwr_we);
        sram_1024x32 data_sram (
            .men (1'b1), .wen (wen), .ren (!wen),
            .addr(code_w[SRAM_ABITS-1:0]),
            .bm  (lane_bm),
            .din ({BE_BITS{st_byte}}),
            .dout(code_dout[i])
        );
    end
    wire [BANK_BITS-1:0] q_bank = DC ? BANK_BITS'(q_data) : DATA_SRAMS > 1 ? q_a[CIDX_BITS-1 -: BANK_BITS] : '0;
    wire [DATA_BITS-1:0] code_rd = code_dout[BANKS > 1 ? q_bank : 0];

    // ── Framebuffer SRAMs: CPU in S_ADDR, else the display read ──
    localparam int RD_LAT = 2;                     // rd_addr -> registered fb word
    wire                    rd_req;
    wire [FB_WORD_BITS-1:0] rd_addr;
    logic                   rd_ok, rd_ok_q;
    logic [FB_SEL_BITS-1:0] fb_sel_d;              // block read last clock
    logic                   fb_z4;                 // fb_sel_d == 4
    logic [DATA_BITS-1:0]   fb_q;                  // fb word read last clock, registered
    wire                    pal_rd;                // TPAL: scan-out palette read slot (tagged SRAM)
    wire  [BYTE_BITS-1:0]   pal_idx;
    logic                   pal_ok;                // TPAL: the palette read of last clock happened
    wire  [FB_SEL_BITS-1:0] cpu_sel = q_a[FB_SEL_LSB +: FB_SEL_BITS];
    wire  [FB_SEL_BITS-1:0] rd_sel  = rd_addr[SRAM_ABITS +: FB_SEL_BITS];
    wire  [SRAM_ABITS-1:0]  fb_addr = cpu_acc ? q_a[WORD_LSB +: SRAM_ABITS] : rd_addr[SRAM_ABITS-1:0];
    wire                    fb_wr   = cpu_fb && q_we;
    logic [DATA_BITS-1:0]   cpu_bm;
    always_comb for (int k = 0; k < BE_BITS; k++) cpu_bm[k*BYTE_BITS +: BYTE_BITS] = {BYTE_BITS{q_be[k]}};

    wire [DATA_BITS-1:0] fb_dout [FB_SRAMS];
    for (genvar i = 0; i < FB_SRAMS; i++) begin : g_fb
        if (TAG_IN_FB && i == FB_LAST) begin : g_tagged
            // Tag port first; CPU writes into the tag tail dropped.
            localparam int TAG_LANES = (TAG_W + BYTE_BITS - 1) / BYTE_BITS;
            wire cpu_wen = cpu_acc && q_wtag;
            wire wen     = tw_en_q || cpu_wen;
            // TPAL: scan-out palette reads in their slots (after tag writes and the CPU)
            wire [SRAM_ABITS-1:0] a = tw_en_q ? {{TAIL_BITS{1'b1}}, tw_idx} : cpu_acc ? cpu_a_q :
                                      TPAL && pal_rd ? {{TAIL_BITS{1'b1}}, TIDX_BITS'(pal_idx)} :
                                                rd_addr[SRAM_ABITS-1:0];
            wire [DATA_BITS-1:0]  d = {wd[DATA_BITS-1:TAG_W], tw_en_q ? tw_din : wd[TAG_W-1:0]};
            wire [DATA_BITS-1:0]  m = tw_en_q ? {{(DATA_BITS - TAG_LANES * BYTE_BITS){1'b0}},
                                                 {(TAG_LANES * BYTE_BITS){1'b1}}} : cpu_bm;
            sram_1024x32 fb_sram (
                .men (1'b1), .wen (wen), .ren (!wen),
                .addr(a), .bm(m), .din(d), .dout(fb_dout[i])
            );
        end else begin : g_plain
            wire wen = fb_wr && cpu_sel == i;
            sram_1024x32 fb_sram (
                .men (1'b1), .wen (wen), .ren (!fb_wr),
                .addr(fb_addr), .bm(cpu_bm), .din(wd), .dout(fb_dout[i])
            );
        end
    end
    localparam int MUX_LO = 4;                     // blocks 0..3 in two LUT4 per bit
    localparam logic [15:0] MX_L1 = 16'hba98, MX_L2 = 16'hea62, MX_L3 = 16'h8d88;
    wire [DATA_BITS-1:0] fb_rd;
    if (FB_MUX_LUT) begin : g_rdlut
        for (genvar b = 0; b < DATA_BITS; b++) begin : g_rdmux
            wire l1, l2;
            wire d4 = FB_SRAMS > MUX_LO ? fb_dout[FB_SRAMS > MUX_LO ? MUX_LO : 0][b] : 1'b0;
            LUT4 #(.INIT(MX_L1)) m1 (.O(l1), .I0(fb_sel_d[0]), .I1(fb_sel_d[1]), .I2(fb_dout[0][b]), .I3(fb_dout[1][b]));
            LUT4 #(.INIT(MX_L2)) m2 (.O(l2), .I0(l1), .I1(fb_sel_d[1]), .I2(fb_dout[2][b]), .I3(fb_dout[3][b]));
            LUT4 #(.INIT(MX_L3)) m3 (.O(fb_rd[b]), .I0(fb_z4), .I1(d4), .I2(fb_sel_d[2]), .I3(l2));
        end
    end else begin : g_rdmux_sv
        assign fb_rd = fb_sel_d < FB_SRAMS ? fb_dout[fb_sel_d] : '0;
    end
    generate if (TAG_IN_FB) begin : g_tag_fb
        assign tag_dout = fb_dout[FB_LAST];
    end endgenerate
    wire rd_taken = cpu_acc || (TAG_IN_FB && (tag_acc || (TPAL && pal_rd)) && rd_sel == FB_LAST);

    // ── Control ──
    wire ready = !sweep && tags_ok && eng_done && !(PW && wp);
    wire [AUD_STAT_BITS-1:0] aud_stat;
    wire [DATA_BITS-1:0] stat_word = DATA_BITS'({PW && !wp, eng_busy, ready}) |
                                     DATA_BITS'(aud_stat) << AUD_STAT_LSB;
    wire [CTRL_WORD_BITS-1:0] q_cw = q_a[WORD_LSB +: CTRL_WORD_BITS];
    wire pal_wr  = OPAL && cpu_acc && q_ctrl && q_we && q_a[PAL_ADDR_BIT];
    wire ctrl_wr = cpu_acc && q_ctrl && q_we && !(OPAL && q_a[PAL_ADDR_BIT]);
    wire inval   = ctrl_wr && q_cw == CW_CACHE && wd[CTRL_INVAL];
    logic frame_q;
    assign frame_o = frame_q;

    // PSRAM write: store data shifted out a byte per wr_next. DC: byte enables (contiguous) ->
    // first byte (wd pre-shifted to it in S_WR) + length.
    logic [WORD_LSB-1:0] be_first;
    logic [WORD_LSB-1:0] be_last;
    always_comb begin
        be_first = '0;
        be_last  = '0;
        for (int k = BE_BITS - 1; k >= 0; k--) if (q_be[k]) be_first = WORD_LSB'(k);
        for (int k = 0; k < BE_BITS; k++) if (q_be[k]) be_last = WORD_LSB'(k);
    end
    wire [WORD_LSB-1:0] wr_first = DC ? be_first : '0;
    wire [WORD_LSB-1:0] wr_lastb = DC ? be_last : WORD_LSB'(BE_BITS - 1);
    wire wr_aligned = !DC || fcnt[WORD_LSB-1:0] == wr_first;   // S_WR: wd[7:0] = first byte
    wire wr_pre     = DC && st == S_WR && !wr_go && !eng_req && !posted && !wr_aligned;   // pre-shift wd
    wire w_post     = PW && st == S_WR && !posted && !wp && wr_aligned;   // into the slot
    wire st_wr      = PSRAM && st == S_WR;
    wire [OFF_BITS-1:0] wr_len = OFF_BITS'(wr_lastb - wr_first);
    assign eng_wr_data = PW ? wd2[BYTE_BITS-1:0] : wd[BYTE_BITS-1:0];
    assign eng_we   = PW ? wp : st_wr;
    assign eng_len  = PW ? (wp ? elen : LEN_LINE) : eng_we ? wr_len : LEN_LINE;
    // store offset: window bits of the request; base OR'd in (window aligned)
    wire [23:0] st_base = DC && q_data ? DATA_BASE : CODE_BASE;
    wire [23:0] st_mask = DC && q_data ? (24'h1 << DWIN_BITS) - 1 : (24'h1 << CODE_BITS) - 1;
    wire [23:0] st_line = 24'({q_a[AW-1:OFF_BITS], OFF_BITS'(0)}) & st_mask;
    wire [23:0] st_addr = st_base | st_line |
                          (st_wr ? 24'({q_a[OFF_BITS-1:WORD_LSB], wr_first}) :
                           ERW   ? 24'({q_a[OFF_BITS-1:WORD_LSB], WORD_LSB'(0)}) : 24'h0);
    assign eng_addr = PW ? ea : st_addr;

    // ── Sequencer ──
    always_ff @(posedge clk) begin
        RVALID   <= 1'b0;
        tag_wr   <= 1'b0;
        fb_sel_d <= cpu_acc ? cpu_sel : rd_sel;
        fb_z4    <= FB_SRAMS > MUX_LO && (cpu_acc ? cpu_sel : rd_sel) == FB_SEL_BITS'(MUX_LO);
        fb_q     <= fb_rd;
        rd_ok    <= rd_req && !rd_taken;
        pal_ok   <= TPAL && pal_rd && !tw_en_q && !cpu_acc;
        rd_ok_q  <= rd_ok;
        sweep_ph <= !sweep_ph;
        if (GNT) begin
            q_we    <= WE;
            q_code  <= a_code;
            q_data  <= a_data;
            q_fb    <= a_fb;
            q_fetch <= (a_code || a_data) && !WE;      // cached read
            q_wtag  <= TAG_IN_FB && WE && a_fb && ADDR[FB_SEL_LSB +: FB_SEL_BITS] == FB_SEL_BITS'(FB_LAST);
            cpu_a_q <= a_code || a_data ? {{TAIL_BITS{1'b1}}, TIDX_BITS'({!a_data, ADDR[CIDX_BITS-1:OFF_BITS]})}
                                        : ADDR[WORD_LSB +: SRAM_ABITS];
            q_tagok <= !sweep && tags_ok;
            q_be    <= BE;
            q_a     <= ADDR[AW-1:WORD_LSB];
            wd      <= WDATA;
        end else if (PSRAM && ((PW ? dwr_we : eng_wr_next) || wr_pre)) wd <= wd >> BYTE_BITS;
        if (PW) begin
            if (w_post) begin
                wd2  <= wd;
                ea   <= st_addr;
                elen <= wr_len;
                wp   <= 1'b1;
            end else if (eng_wr_next) wd2 <= wd2 >> BYTE_BITS;
            if (wp && !w_iss && eng_done) begin eng_req <= 1'b1; w_iss <= 1'b1; end
            if (w_iss && eng_done) begin wp <= 1'b0; w_iss <= 1'b0; end
            if (st != S_WR) posted <= 1'b0;
            else if (w_post) posted <= 1'b1;
        end
        tw_en_q    <= tag_wen;
        tw_sweep_q <= sweep_wr;
        tw_idx_q   <= tag_idx;
        look_ok  <= !q_fetch && !(PSRAM && q_cache && q_we) && !(q_fb && !q_we);
        need_hit <= q_fetch && q_tagok;
        if (st == S_LOOK) RDATA <= q_cache ? code_rd : stat_word;
        if (st == S_FBRD) RDATA <= fb_q;
        if (eng_busy) eng_req <= 1'b0;
        if (fill_we || (DC && st == S_WR && ((PW ? dwr_we : eng_wr_next) || wr_pre)))
            fcnt <= fcnt + 1'b1;
        retry_q <= cpu_acc && retry_d;
        if (filling && eng_done) filling <= 1'b0;
        if (st != S_WR) wr_go <= 1'b0;
        else if (eng_req) wr_go <= 1'b1;
        if (sweep_wr) begin
            scnt <= scnt + 1'b1;
            if (&scnt) sweep_r <= 1'b0;
        end
        inval_q <= inval;
        if (inval_q) tags_set <= 1'b1;
        if (inval_q && HW_SWEEP) begin
            sweep_r <= 1'b1;
            scnt  <= '0;
        end
        if (ctrl_wr && q_cw == CW_FRAME) frame_q <= !frame_q;

        case (st)
            S_IDLE: if (take) begin st <= S_ADDR; GNT <= 1'b0; end
            S_ADDR: if (!(TAG_IN_FB && q_fb && tw_en_q)) st <= S_LOOK;
            S_LOOK:
                if (look_ok) begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
                else if (HIT_REG) begin
                    // register the tag match; S_CHK decides from FFs
                    if (q_cache) begin
                        st     <= S_CHK;
                        hit_q  <= need_hit && tag_eq;
                        rty_q  <= retry_q;
                        dhit_q <= DC && q_data && q_tagok && tag_eq;
                    end else st <= S_FBRD;
                end
                else if (need_hit && tag_eq && !retry_q) begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
                // ER: read again (lost read, word not in yet); writes wait for the stream's end
                else if (ER && ((need_hit && tag_eq) || (q_cache && q_we && filling))) st <= S_ADDR;
                else if (q_fetch) st <= S_MISS;
                else if (PSRAM && q_cache && q_we) begin
                    st     <= S_WR;
                    dhit_q <= DC && q_data && q_tagok && tag_eq;
                    if (DC) fcnt <= {q_a[OFF_BITS-1:WORD_LSB], WORD_LSB'(0)};
                end else st <= S_FBRD;
            S_CHK:      // HIT_REG: same decisions as S_LOOK, from the registered match
                if (hit_q && !rty_q) begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
                else if (ER && (hit_q || (q_we && filling))) st <= S_ADDR;
                else if (q_fetch) st <= S_MISS;
                else begin
                    st <= S_WR;
                    if (DC) fcnt <= {q_a[OFF_BITS-1:WORD_LSB], WORD_LSB'(0)};
                end
            S_FBRD: begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
            S_MISS:
                if (!sweep && eng_done && !(PW && wp)) begin
                    st      <= S_FILL;
                    eng_req <= 1'b1;
                    tag_wr  <= 1'b1;
                    fcnt    <= ERW ? {q_word, WORD_LSB'(0)} : '0;
                    if (PW) ea <= st_addr;
                    if (ER) filling <= 1'b1;
                end
            // ER: replay once the missed word is in (the stream goes on)
            S_FILL: if (eng_done || (ER && LW_BITS'(q_word - f_start) < f_done)) begin
                    st <= S_ADDR; q_tagok <= 1'b1;
                end
            S_WR:
                if (PW) begin
                    // posted: respond at once (miss) or after the line bytes (hit)
                    if ((w_post && !dhit_q) || (dwr_we && fcnt[WORD_LSB-1:0] == wr_lastb)) begin
                        st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1;
                    end
                end else if (eng_done) begin
                    if (wr_go) begin st <= S_IDLE; GNT <= 1'b1; RVALID <= 1'b1; end
                    else if (wr_aligned) eng_req <= 1'b1;
                end
            default: st <= S_IDLE;
        endcase

        if (rst) begin
            st      <= S_IDLE;
            GNT     <= 1'b0;
            RVALID  <= 1'b0;
            eng_req <= 1'b0;
            tag_wr  <= 1'b0;
            tw_en_q <= 1'b0;
            wr_go   <= 1'b0;
            wp      <= 1'b0;
            w_iss   <= 1'b0;
            filling <= 1'b0;
            posted  <= 1'b0;
            sweep_r <= 1'b1;
            tags_set <= 1'b0;
            inval_q <= 1'b0;
            sweep_ph <= 1'b0;
            scnt    <= '0;
            rd_ok   <= 1'b0;
            rd_ok_q <= 1'b0;
            pal_ok  <= 1'b0;
            frame_q <= 1'b0;
        end else if (st == S_IDLE && !take) GNT <= 1'b1;
    end

    // ── OPAL: palette in its own SRAM; CPU write in S_ADDR, else the scan-out read (as fb444) ──
    wire               pal_en;
    wire [PAL_BITS-1:0] opal_rgb;
    generate if (OPAL) begin : g_opal
        wire [DATA_BITS-1:0] pal_dout;
        logic                pal_en_q;
        sram_1024x32 pal_sram (
            .men (1'b1), .wen (pal_wr), .ren (!pal_wr),
            .addr(SRAM_ABITS'(pal_wr ? q_cw : pal_idx)),
            .bm  ({DATA_BITS{1'b1}}), .din(wd), .dout(pal_dout)
        );
        always_ff @(posedge clk)
            if (rst) pal_en_q <= 1'b0;
            else if (ctrl_wr && q_cw == CW_PAL_EN) pal_en_q <= wd[CTRL_PAL_EN];
        assign pal_en   = pal_en_q;
        assign opal_rgb = pal_dout[PAL_BITS-1:0];
    end else begin : g_nopal
        assign pal_en   = 1'b1;
        assign opal_rgb = '0;
    end endgenerate

    // ── Display back-end ──
    wire vga_line;                                // one clock per VGA line
    generate if (DISPLAY == DISP_VGA) begin : g_vga
        fb_vga #(.SHOW_ROWS(SHOW_ROWS), .ADDR_BITS(FB_WORD_BITS), .RD_LAT(RD_LAT), .COLOR(COLOR)) vga (
            .clk, .ce(1'b1), .rst, .rd_req, .rd_addr, .rd_ok(rd_ok_q), .rd_word(fb_q), .pins(disp_o),
            .line_o(vga_line), .pal_en, .pal_idx,
            .pal_rgb(OPAL ? opal_rgb : fb_dout[FB_LAST][PAL_LSB +: PAL_BITS]),
            .pal_rd, .pal_ok);
    end else begin : g_novga
        assign vga_line = 1'b0;
        assign pal_rd   = 1'b0;
        assign pal_idx  = '0;
    end endgenerate

    // ── Audio: ctrl words 6 / 7 (same write port as lcd_fifo_core), irq -> fabric_irq[1] ──
    // Write port and status registered here: the core sits by its pins (J13 / J3), far from the
    // request FFs.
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
        if (AUDIO_OUT == AUD_I2S) begin : g_i2s
            wire mclk, sclk, lrck, sdin;
            audio_i2s_core #(.SEL_DATA(CW_AUD_DATA), .SEL_CTRL(CW_AUD_CTRL), .DEC_BITS(AUD_WSEL_BITS),
                             .MCLK_BIT(AUD_MCLK_BIT)) aud (
                .clk, .ce(1'b1), .rst, .wr(aud_wr_q), .wsel(CTRL_WORD_BITS'(aud_wsel_q)), .wdata(DATA_BITS'(aud_wd_q)),
                .status(aud_stat_c), .irq(aud_irq), .mclk, .sclk, .lrck, .sdin);
            assign aud_o = {ADC_MCLK_OFF, sdin, lrck, sclk, mclk};
        end else begin : g_pwm
            wire aud_pin, aud_sd_n;
            audio_pwm_core #(.SEL_DATA(CW_AUD_DATA), .SEL_CTRL(CW_AUD_CTRL), .DEC_BITS(AUD_WSEL_BITS)) aud (
                .clk, .rst, .line(vga_line), .wr(aud_wr_q), .wsel(CTRL_WORD_BITS'(aud_wsel_q)),
                .wdata(DATA_BITS'(aud_wd_q)), .status(aud_stat_c), .irq(aud_irq), .pin(aud_pin), .amp_sd_n(aud_sd_n));
            assign aud_o = {AMP_GAIN_6DB, aud_sd_n, aud_pin};
        end
        (* keep *) CPU_IRQ irq_inst (.IRQ0(1'b0), .IRQ1(aud_irq), .IRQ2(1'b0), .IRQ3(1'b0));
    end else begin : g_noaud
        assign aud_stat = '0;
        assign aud_o    = '0;
    end endgenerate
endmodule

// fb_vga — VGA 640x480@60 scan-out of the 160-wide fb, 4x4 VGA pixels per fb pixel, rows
// 0..SHOW_ROWS-1 centred. fb byte = RGB332 ([7] r lsb, [6] g lsb, [5:4] r, [3:2] g, [1:0] b).
// COLOR 0: TinyVGA RGB222, checkerboard dither of channels whose lsb is clear (frame parity),
//   pins = {vs, hs, b[1:0], g[1:0], r[1:0]}.
// COLOR 1: RGB444 (PmodVGA), RGB332 bits replicated, pins = {vs, hs, b[3:0], g[3:0], r[3:0]}.
// COLOR 2: as 1, or (pal_en) the byte indexes a palette outside: pal_idx = shown byte (FFs),
//   pal_rgb = {r, g, b} one clock later (synchronous SRAM read); one extra pipeline stage.
// COLOR 3: RGB444 palette on a shared SRAM port: pal_rd asks for pal_idx in two fixed clocks of each
//   pixel's four (the port owner may refuse one: pal_ok = last clock's read happened, data on pal_rgb);
//   the latest good entry is shown from the next pixel period on (+4 clocks pipeline).
// Reads the fb word of every clock's pixel; each fb pixel keeps its latest read that happened
// (rd_ok) and is shown in the next 4 clocks: exact as long as one of its 4 reads happens.
// The h counter is the read position: it runs LOOK clocks ahead of the shown pixel
// (x = counter_h - LOOK), so sync/blank/dither are decoded from the counters and registered once
// (no delay lines).
module fb_vga #(
    parameter int SHOW_ROWS = 120,
    parameter int ADDR_BITS = 13,
    parameter int RD_LAT    = 1,                   // rd_addr -> rd_word/rd_ok clocks
    parameter int COLOR     = 0,                   // 0 RGB222 dither, 1 RGB444 direct, 2 RGB444 + palette
    parameter int PINS      = COLOR ? 14 : 8,
    parameter bit CE_COPIES = 0                    // 1: one in-phase ce copy per FF group (toggling ce only!)
)(
    input  wire                 clk,
    input  wire                 ce,                // half-rate fabric: advance on ce clocks only
    input  wire                 rst,
    output wire                 rd_req,
    output logic [ADDR_BITS-1:0] rd_addr,          // fb word, read in the next clock
    input  wire                 rd_ok,             // the read RD_LAT clocks ago happened
    input  wire  [31:0]         rd_word,
    output wire  [PINS-1:0]     pins,
    output logic                line_o,            // registered line strobe (one clock per line)
    input  wire                 pal_en,            // COLOR 2: palette (else RGB332)
    output wire  [7:0]          pal_idx,           // COLOR 2: palette read address
    input  wire  [11:0]         pal_rgb,           // COLOR 2/3: entry of last clock's pal_idx
    output logic                pal_rd,            // COLOR 3: palette read slot
    input  wire                 pal_ok             // COLOR 3: last clock's palette read happened
);
    localparam int WIDTH = 640, HEIGHT = 480;
    localparam int HFRONT = 16, HSYNC = 96, HBACK = 48;
    localparam int VFRONT = 10, VSYNC = 2, VBACK = 33;
    localparam int HTOTAL = WIDTH + HFRONT + HSYNC + HBACK;
    localparam int VTOTAL = HEIGHT + VFRONT + VSYNC + VBACK;
    localparam int SCALE_LOG2 = 2;                 // 4x4 VGA pixels per fb pixel
    localparam int PIXEL_CLK = 1 << SCALE_LOG2;
    localparam int BYTE_BITS = 8, LANE_BITS = 2;
    localparam int FB_W = 160;
    localparam int ROW_WORDS = FB_W >> LANE_BITS;
    localparam int COL_LSB = SCALE_LOG2 + LANE_BITS;   // counter_h bit of the word column
    localparam int COL_BITS = $clog2(ROW_WORDS);
    localparam int V_TOP = (HEIGHT - (SHOW_ROWS << SCALE_LOG2)) / 2;
    // Pixel read last at counter T: rd_addr T+1, word T+1+RD_LAT, nxt +1, cur +1, pins +1.
    localparam int COL_DITHER = 0, COL_444 = 1, COL_PAL = 2, COL_SHARED = 3;
    localparam int PAL_LAT = COLOR == COL_PAL ? 1 : COLOR == COL_SHARED ? 1 << SCALE_LOG2 : 0;
    localparam int PIPE = (PIXEL_CLK - 1) + RD_LAT + 4 + PAL_LAT;   // read position -> pins
    localparam int LOOK = PIPE - 1;                // counter_h - shown x (one output register)
    localparam int R_LSB = 7, G_LSB = 6, R_SH = 4, G_SH = 2, B_SH = 0;

    assign rd_req = 1'b1;

    // ce per FF group: short one-clock enable nets on a half-rate fabric. The relays need a toggling ce
    // that is 1 in reset (a ce_copy of the master toggle).
    localparam int CE_H = 0, CE_V = 1, CE_RB = 2, CE_RD = 3, CE_NX = 4, CE_CU = 5, CE_CD = 6, CE_RGB = 7;
    localparam int CE_N = 8;
    wire [CE_N-1:0] ce_g;
    if (CE_COPIES) begin : g_cec
        for (genvar i = 0; i < CE_N; i++) begin : g_c
            ce_relay cc (.clk, .rst, .src(ce), .q(ce_g[i]));
        end
    end else begin : g_ce1
        assign ce_g = {CE_N{ce}};
    end

    // Timing as vga_timing (signed counters: blanking < 0, h shifted by LOOK), but carry chains kept
    // short and inside one tile (design rule: tile-crossing chains are unreliable on this fabric): each
    // counter = {hi, lo} with separate increments; range flags are registered from equality compares
    // one count ahead (no wide comparators).
    localparam int HW = $clog2(HTOTAL) + 1, VW = $clog2(VTOTAL) + 1;    // signed counter widths
    localparam int SPLIT = 5;                       // low part bits (hi = 6 bits: chains <= 7 LCs)
    localparam int H_RES = WIDTH + LOOK;
    localparam int H_START = -(HFRONT + HSYNC + HBACK - LOOK), V_START = -(VFRONT + VSYNC + VBACK);
    localparam int H_SYNC_LO = -(HSYNC + HBACK - LOOK), H_SYNC_HI = -(HBACK - LOOK);   // [lo, hi)
    localparam int V_SYNC_LO = -(VSYNC + VBACK), V_SYNC_HI = -VBACK;
    localparam int V_SHOW_END = V_TOP + (SHOW_ROWS << SCALE_LOG2);
    function automatic logic [HW-1:0] hv(input int v); hv = HW'(v); endfunction
    function automatic logic [VW-1:0] vv(input int v); vv = VW'(v); endfunction

    logic [SPLIT-1:0]    h_lo, v_lo;
    logic [HW-SPLIT-1:0] h_hi;
    logic [VW-SPLIT-1:0] v_hi;
    wire signed [HW-1:0] counter_h = {h_hi, h_lo};   // signed as vga_timing (tb reads them)
    wire signed [VW-1:0] counter_v = {v_hi, v_lo};
    // Line / frame end registered one count ahead: no wide compare in front of the line-rate updates
    // (counter_h -> act_v / rb_c were the VGA-class worst paths on plan v4).
    logic next_line_q, last_line_q;                // counter_h == H_RES - 1; counter_v == HEIGHT - 1
    wire next_line  = next_line_q;
    wire next_frame = next_line && last_line_q;
    logic h_sync_in, v_sync_in, act_h, act_v;      // counter inside the sync / shown range
    always_ff @(posedge clk) begin
        if (ce_g[CE_H]) next_line_q <= !rst && counter_h == hv(H_RES - 2);
        if (ce_g[CE_V]) begin
            if (rst) last_line_q <= 1'b0;
            else if (next_line) last_line_q <= counter_v == vv(HEIGHT - 2);
        end
        if (ce_g[CE_H]) begin
            if (rst || next_line) {h_hi, h_lo} <= hv(H_START);
            else begin
                h_lo <= h_lo + 1'b1;
                if (&h_lo) h_hi <= h_hi + 1'b1;
            end
        end
        if (ce_g[CE_V]) begin
            if (rst || next_frame) {v_hi, v_lo} <= vv(V_START);
            else if (next_line) begin
                v_lo <= v_lo + 1'b1;
                if (&v_lo) v_hi <= v_hi + 1'b1;
            end
        end
        if (ce_g[CE_H]) begin
            if (rst || counter_h == hv(H_SYNC_HI - 1)) h_sync_in <= 1'b0;
            else if (counter_h == hv(H_SYNC_LO - 1)) h_sync_in <= 1'b1;
            if (rst || next_line) act_h <= 1'b0;
            else if (counter_h == hv(LOOK - 1)) act_h <= 1'b1;
        end
        if (ce_g[CE_V]) begin
            if (rst || (next_line && counter_v == vv(V_SYNC_HI - 1))) v_sync_in <= 1'b0;
            else if (next_line && counter_v == vv(V_SYNC_LO - 1)) v_sync_in <= 1'b1;
            if (rst || (next_line && counter_v == vv(V_SHOW_END - 1))) act_v <= 1'b0;
            else if (next_line && counter_v == vv(V_TOP - 1)) act_v <= 1'b1;
        end
    end
    wire hsync = !h_sync_in, vsync = !v_sync_in;   // active low

    always_ff @(posedge clk) if (ce_g[CE_V]) line_o <= !rst && next_line;

    // Row base = ((v - V_TOP) / 4) * ROW_WORDS, stepped at line ends (counter_v = line ending).
    // ROW_WORDS = RB_STEP << RB_SH: the low RB_SH bits stay 0; rb = row_base >> RB_SH in two halves,
    // the high half stepped one clock later from a carry FF (short chains; first shown read is
    // >100 clocks after the line end).
    localparam int RB_SH   = $clog2(ROW_WORDS & -ROW_WORDS);
    localparam int RB_STEP = ROW_WORDS >> RB_SH;
    localparam int RB_BITS = ADDR_BITS - RB_SH;
    localparam int RB_LO = RB_BITS / 2, RB_HI = RB_BITS - RB_LO;
    logic [RB_LO-1:0] rb_lo;
    logic [RB_HI-1:0] rb_hi;
    logic rb_c;
    wire  [RB_LO:0] rb_lo_sum = {1'b0, rb_lo} + (RB_LO + 1)'(RB_STEP);
    logic frame_odd;
    always_ff @(posedge clk) if (ce_g[CE_RB]) begin
        rb_c <= 1'b0;
        if (rst) frame_odd <= 1'b0;
        else if (next_frame) frame_odd <= !frame_odd;
        if (next_line && counter_v == vv(V_TOP - 1)) begin
            rb_lo <= '0;
            rb_hi <= '0;
        end else begin
            if (next_line && counter_v[SCALE_LOG2-1:0] == '1) begin
                rb_lo <= rb_lo_sum[RB_LO-1:0];
                rb_c  <= rb_lo_sum[RB_LO];
            end
            if (rb_c) rb_hi <= rb_hi + 1'b1;
        end
    end

    // Shown pixel x = counter_h - LOOK: active x >= 0 (counter_h tops out at WIDTH + LOOK - 1).
    wire act  = act_h && act_v;
    wire dith = counter_h[0] ^ LOOK[0] ^ counter_v[0] ^ frame_odd;
    // Byte lane of the word arriving next clock (read RD_LAT clocks before that); cur takes nxt
    // in the clock after the pixel's last word arrived (counter_h = 4 P + PIPE - 2 ... - 1 = ...3).
    localparam logic [SCALE_LOG2-1:0] CUR_PH = SCALE_LOG2'(PIXEL_CLK - 1 + RD_LAT + 2);
    wire [COL_LSB-1:0] lane_pos = counter_h[COL_LSB-1:0] - COL_LSB'(RD_LAT);
    logic [LANE_BITS-1:0] sub_q;
    localparam int RGB_BITS = PINS - 2;
    logic [BYTE_BITS-1:0] nxt, cur;
    logic [RGB_BITS-1:0] rgb;
    logic hs_q, vs_q;
    // rd_addr = row_base + col = {rb + col[COL_BITS-1:RB_SH], col[RB_SH-1:0]}: two short adds
    wire [COL_BITS-1:0] col   = counter_h[COL_LSB +: COL_BITS];
    wire [RB_LO:0]      rd_lo = {1'b0, rb_lo} + (RB_LO + 1)'(col[COL_BITS-1:RB_SH]);
    wire [RB_HI-1:0]    rd_hi = rb_hi + RB_HI'(rd_lo[RB_LO]);
    wire  [BYTE_BITS-1:0] byte_r = rd_word[sub_q * BYTE_BITS +: BYTE_BITS];
    always_ff @(posedge clk) begin
        if (ce_g[CE_RD]) begin
            rd_addr <= {rd_hi, rd_lo[RB_LO-1:0], col[RB_SH-1:0]};
            sub_q   <= lane_pos[SCALE_LOG2 +: LANE_BITS];
        end
        if (ce_g[CE_NX] && rd_ok) nxt <= byte_r;
        if (ce_g[CE_CU]) begin
            if (counter_h[SCALE_LOG2-1:0] == CUR_PH) cur <= nxt;
            hs_q    <= hsync;
            vs_q    <= vsync;
        end
    end

    // Channel one step darker on dither pixels when its lsb is clear (black stays black).
    function automatic [1:0] ch(input [1:0] c, input lsb, input d);
        ch = (!lsb && d && c != 0) ? c - 1'b1 : c;
    endfunction
    // RGB332 -> 4 bits per channel: msbs first, then repeated (r = {[5:4], [7]}, g = {[3:2], [6]})
    function automatic [11:0] rep444(input [BYTE_BITS-1:0] c);
        rep444 = {c[B_SH +: 2], c[B_SH +: 2],
                  c[G_SH +: 2], c[G_LSB], c[G_SH + 1],
                  c[R_SH +: 2], c[R_LSB], c[R_SH + 1]};
    endfunction
    assign pal_idx = cur;
    if (COLOR != COL_SHARED) begin : g_nord
        assign pal_rd = 1'b0;
    end
    generate if (COLOR == COL_DITHER) begin : g_dither
        always_ff @(posedge clk) if (ce_g[CE_RGB])
            rgb <= act ? {cur[B_SH +: 2], ch(cur[G_SH +: 2], cur[G_LSB], dith),
                          ch(cur[R_SH +: 2], cur[R_LSB], dith)} : '0;
    end else if (COLOR == COL_444) begin : g_444
        always_ff @(posedge clk) if (ce_g[CE_RGB]) rgb <= act ? RGB_BITS'(rep444(cur)) : '0;
    end else if (COLOR == COL_SHARED) begin : g_tpal
        // cur = pixel P from phase CUR_PH + 1; reads in phases CUR_PH + 2 / + 3 (data one clock later
        // into pal_q); rgb takes pal_q at phase CUR_PH + 1 of P + 1's period (P's first shown clock).
        localparam logic [SCALE_LOG2-1:0] RD_PH0 = CUR_PH + 2'd2, RD_PH1 = CUR_PH + 2'd3, SHOW_PH = CUR_PH + 2'd1;
        logic [11:0] pal_q;
        wire [SCALE_LOG2-1:0] ph = counter_h[SCALE_LOG2-1:0];
        always_ff @(posedge clk) if (ce_g[CE_RGB]) begin
            pal_rd <= !rst && (ph == RD_PH0 - 1'b1 || ph == RD_PH1 - 1'b1);
            if (pal_ok) pal_q <= pal_rgb;
            if (ph == SHOW_PH) rgb <= act ? RGB_BITS'({pal_q[3:0], pal_q[7:4], pal_q[11:8]}) : '0;
        end
    end else begin : g_pal
        // pal_rgb = {r, g, b}; pins want {b, g, r}
        logic [BYTE_BITS-1:0] cur_d;               // cur of the palette read clock
        always_ff @(posedge clk) begin
            if (ce_g[CE_CD]) cur_d <= cur;
            if (ce_g[CE_RGB]) rgb <= !act ? '0 : pal_en ? RGB_BITS'({pal_rgb[3:0], pal_rgb[7:4], pal_rgb[11:8]})
                                                          : RGB_BITS'(rep444(cur_d));
        end
    end endgenerate
    assign pins = {vs_q, hs_q, rgb};
endmodule

// Variants (TOP=...): f = flash store, p = PSRAM store; 8 = 8 KB cache, tags in the fb tail, 160x120
// fb (target, default); 4 = 4 KB cache + tag SRAM beside the 160x120 fb; 8lb = 8 KB + tag SRAM
// beside the 160x100 letterbox fb (fallbacks); d = direct RAM0 CS# on A0 (no '138); dc = + 4 KB data
// cache (data window, PSRAM 0.., code at PSRAM 2 MB..), blocking writes; dcw = one posted write;
// dcwe = + early restart (critical word first); dcwo = early restart, line in order; h = hit
// registered (+1 clk per cache access, shorter hit path); s = + audio (p8ds: Pmod J13.7 audio,
// J13.8 amp gain, J13.10 amp ~shutdown, for a Pmod AMP2 in J13.7-12).
// VGA on TinyVGA (J5).
`define ICF_VGA_TOP(name, kb, store, fbs, tif, dir, dkb, pw, er, erw, hr) \
module name (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs, \
             output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d, \
             output wire frame_mark); \
    wire [7:0] p; \
    icache_fb #(.CACHE_KB(kb), .CODE_STORE(store), .FB_SRAMS(fbs), .TAG_IN_FB(tif), .CS_DIRECT(dir), \
                .DCACHE_KB(dkb), .POST_WR(pw), .EARLY(er), .EARLY_WRAP(erw), .HIT_REG(hr)) top ( \
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark)); \
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p; \
endmodule
`ICF_VGA_TOP(icache_fb_f4, 4, 0, 5, 0, 0, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_f8, 8, 0, 5, 1, 0, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_f8lb, 8, 0, 4, 0, 0, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p4, 4, 1, 5, 0, 0, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p8, 8, 1, 5, 1, 0, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p8d, 8, 1, 5, 1, 1, 0, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p4dc, 4, 1, 5, 1, 1, 4, 0, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p4dcw, 4, 1, 5, 1, 1, 4, 1, 0, 1, 0)
`ICF_VGA_TOP(icache_fb_p4dcwe, 4, 1, 5, 1, 1, 4, 1, 1, 1, 0)
`ICF_VGA_TOP(icache_fb_p4dcwo, 4, 1, 5, 1, 1, 4, 1, 1, 0, 0)
`ICF_VGA_TOP(icache_fb_p4dch, 4, 1, 5, 1, 1, 4, 0, 0, 1, 1)
`ICF_VGA_TOP(icache_fb_p4dcwh, 4, 1, 5, 1, 1, 4, 1, 0, 1, 1)
`ICF_VGA_TOP(icache_fb_p4dcwoh, 4, 1, 5, 1, 1, 4, 1, 1, 0, 1)
module icache_fb_p8ds (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                       output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                       output wire frame_mark, output wire audio, amp_gain, amp_sd_n);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark), .aud_o({amp_gain, amp_sd_n, audio}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
// p8di: p8dn + audio_i2s_core on a Pmod I2S2 in J3 (DAC row; ADC row unused: MCLK low, rest inputs).
module icache_fb_p8di (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                       output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                       output wire frame_mark, output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                       (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                       (* keep *) input wire adc_sdout);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1),
                .AUDIO_OUT(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark),
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
// p8dim: p8di with MCLK = clk/2 (1024 Fs, CS4344 single speed) instead of clk/8: audio debug (2026-11-18).
module icache_fb_p8dim (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                        output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                        output wire frame_mark, output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                        (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                        (* keep *) input wire adc_sdout);
    localparam int MCLK_1024FS = 0;
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1),
                .AUDIO_OUT(1), .AUD_MCLK_BIT(MCLK_1024FS)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark),
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
// Pin plan v2 (user 2026-11-17, pcf icache_fb_v2.pcf): FRAME_MARK on J3.3, J3.1 / J3.2 push buttons
// (inputs, not used yet), J13 = audio Pmod. p8dn2 = p8dn; p8di2 = p8di with the Pmod I2S2 in J13
// (icache_fb_i2s_j13.pcf).
localparam int ICF_BTNS = 2;
module icache_fb_p8dn2 (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                        output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                        output wire frame_mark, (* keep *) input wire [ICF_BTNS-1:0] btn);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
module icache_fb_p8di2 (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                        output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                        output wire frame_mark, (* keep *) input wire [ICF_BTNS-1:0] btn,
                        output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                        (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                        (* keep *) input wire adc_sdout);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1),
                .AUDIO_OUT(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark),
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
// Pin plan v3 (user 2026-11-19, icache_fb_v3.pcf): FRAME_MARK J13.1, buttons J13.2/3 (inputs, not used yet), Pmod I2S2
// in J3 (icache_fb_i2s.pcf, as p8di). p8dn3 = p8dn; p8di3 = p8di (v2 = I2S2 in J13 cost the VGA counters their slack).
module icache_fb_p8dn3 (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                        output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                        output wire frame_mark, (* keep *) input wire [ICF_BTNS-1:0] btn);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
module icache_fb_p8di3 (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs,
                        output wire pmod_clk, output wire [2:0] pmod_a, inout wire [3:0] pmod_d,
                        output wire frame_mark, (* keep *) input wire [ICF_BTNS-1:0] btn,
                        output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk,
                        (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk,
                        (* keep *) input wire adc_sdout);
    wire [7:0] p;
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1),
                .AUDIO_OUT(1)) top (
        .disp_o(p), .pmod_clk, .pmod_a, .pmod_d, .frame_o(frame_mark),
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk}));
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p;
endmodule
// Common pin plan (user 2026-11-22, TinyVGA and PmodVGA lines share it; only the VGA board changes): I2S2 in J13
// (Bank3, icache_fb_i2s_j13.pcf), PSRAM Pmod in J6 (Bank2) with FRAME_MARK on J6.4 = Pmod A1 (unused with direct
// CS: '138 not fitted; LA on its empty footprint pad 2), no buttons (icache_fb_v4.pcf). TinyVGA in J3 (Bank0):
// p8di4 (icache_fb_tvga_j3.pcf) or in J5 (Bank1, today's pads): p8di4f (icache_fb_tvga_j5.pcf).
// Trims as p8dp (untrimmed 746 LC: VGA class median -2.1 / -0.6 ns over 12 seeds each): 256 KB code window
// (CODE_BITS 18), no tCEM split (CLK_MIN_KHZ 21000: PSRAM never below ~21 MHz).
localparam int ICF_V4_CODE_BITS = 18, ICF_V4_CLK_MIN_KHZ = 21000;
`define ICF_P8DI4(name) \
module name (output wire [1:0] tinyvga_r, tinyvga_g, tinyvga_b, output wire tinyvga_hs, tinyvga_vs, \
             output wire pmod_clk, output wire pmod_a0, pmod_a2, inout wire [3:0] pmod_d, \
             output wire frame_mark, \
             output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk, \
             (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk, \
             (* keep *) input wire adc_sdout); \
    wire [7:0] p; \
    wire [2:0] a; \
    icache_fb #(.CACHE_KB(8), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1), \
                .AUDIO_OUT(1), .CODE_BITS(ICF_V4_CODE_BITS), .CLK_MIN_KHZ(ICF_V4_CLK_MIN_KHZ)) top ( \
        .disp_o(p), .pmod_clk, .pmod_a(a), .pmod_d, .frame_o(frame_mark), \
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk})); \
    assign {pmod_a2, pmod_a0} = {a[2], a[0]};      /* A1 pad = FRAME_MARK */ \
    assign {tinyvga_vs, tinyvga_hs, tinyvga_b, tinyvga_g, tinyvga_r} = p; \
endmodule
`ICF_P8DI4(icache_fb_p8di4)
`ICF_P8DI4(icache_fb_p8di4f)
// p8dp (RGB444 design 2): p8di4 with a Digilent PmodVGA across J3 + J5 instead of the TinyVGA, fixed orientation
// (board: header J2 = G0-3 / HS / VS in J3 = Bank0, J1 = R0-3 / B0-3 in J5 = Bank1; icache_fb_pvga.pcf), palette
// in the tag tail (COLOR 3); trims: 256 KB code window (CODE_BITS 18), no tCEM split (CLK_MIN_KHZ 21000:
// PSRAM never below ~21 MHz). p8dpn (user 2026-11-22): the same without palette (COLOR 1, RGB332 bits
// replicated to RGB444; the tag-tail palette mux did not close at 751 LC). p4dp (user 2026-11-22, D2(c)):
// palette in its own SRAM (COLOR 2, PAL_EN + palette writes as fb444), I$ 4 KB (frees the SRAM).
localparam int ICF_PAL_COLOR = 3, ICF_RGB332_COLOR = 1, ICF_OWN_PAL_COLOR = 2;
`define ICF_P8DPC(name, color, kb) \
module name (output wire [3:0] vga_r, vga_g, vga_b, output wire vga_hs, vga_vs, \
             output wire pmod_clk, output wire pmod_a0, pmod_a2, inout wire [3:0] pmod_d, \
             output wire frame_mark, \
             output wire dac_mclk, dac_sclk, dac_lrck, dac_sdin, adc_mclk, \
             (* keep *) input wire adc_lrck, (* keep *) input wire adc_sclk, \
             (* keep *) input wire adc_sdout); \
    wire [13:0] p; \
    wire [2:0] a; \
    icache_fb #(.CACHE_KB(kb), .CODE_STORE(1), .FB_SRAMS(5), .TAG_IN_FB(1), .CS_DIRECT(1), .AUDIO(1), \
                .AUDIO_OUT(1), .COLOR(color), .CODE_BITS(ICF_V4_CODE_BITS), \
                .CLK_MIN_KHZ(ICF_V4_CLK_MIN_KHZ)) top ( \
        .disp_o(p), .pmod_clk, .pmod_a(a), .pmod_d, .frame_o(frame_mark), \
        .aud_o({adc_mclk, dac_sdin, dac_lrck, dac_sclk, dac_mclk})); \
    assign {pmod_a2, pmod_a0} = {a[2], a[0]};      /* A1 pad = FRAME_MARK */ \
    assign {vga_vs, vga_hs, vga_b, vga_g, vga_r} = p; \
endmodule
`define ICF_P8DP(name) `ICF_P8DPC(name, ICF_PAL_COLOR, 8)
`define ICF_P8DPN(name) `ICF_P8DPC(name, ICF_RGB332_COLOR, 8)
`define ICF_P4DP(name) `ICF_P8DPC(name, ICF_OWN_PAL_COLOR, 4)
`ICF_P8DP(icache_fb_p8dp)
`ICF_P8DPN(icache_fb_p8dpn)
`ICF_P4DP(icache_fb_p4dp)
