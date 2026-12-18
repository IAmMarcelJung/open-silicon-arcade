// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// qspi_mem.sv — minimal quad-SPI read engine for SPI flash and APS6404L-class PSRAM sharing
// one bus (CLK, D0-D3, chip select as a decoder code or direct CS# lines).
//
// Frame: [command] [24-bit address, quad] [RD_WAIT cycles: MODE_CYC driven with MODE_BYTE, rest
// hi-Z] [data, quad]. Command = 8 serial cycles (bit copied to all four lines) or 2 quad cycles
// (PSRAM with QPI = 1); none for a flash in continuous-read mode (CONT). Default frame
// (SPI-form EBh, mode 00 + 4 dummy) is the same for a flash and an APS6404L in SPI mode.
// Writes (WRITE = 1, PSRAM only): [command] [address] [data].
// Init (INIT = 1) after rst, per chip of CHIP_SEL: flash: FFh (8 cycles all-ones = continuous-
// read reset); PSRAM: 66h 99h in QPI form, 66h 99h in SPI form (reset from either mode), 35h
// with QPI. busy is high meanwhile.
// SCK idles low; the select pattern changes only at SCK fall edges or with SCK low (decoder
// glitches never see a rising edge). CS# rises at the last fall (tCHD = SCK high time), then
// stays high TCPH_CLK. Data lines change at SCK fall edges, the chip samples on SCK rise. Read
// data is sampled at the next SCK fall (one full SCK period for pads + tACLK), or with CAP_RISE at
// the SCK rise in the middle of the cycle: half a period for pads + tACLK, but no race with the
// chip's next nibble, which starts at the same clk edge as that fall (+ pads + tKOH).
// Pads are FFs: at each SCK rise the next cycle's nibble/OE is prepared (stage A), at the fall
// it is loaded (stage B: final high/low write-nibble select); a frame start loads the first
// nibble from frame fields registered while idle.
// tCEM: PSRAM frames longer than the CS# low limit are split (CS# high for TCPH_CLK, new
// command at req_addr + bytes done). A split burst must not cross a 2^OFF_BITS boundary (the
// add covers the low OFF_BITS only). Limit in clk = min(TCEM_CLK, TCEM_NS at CLK_MIN_KHZ):
// every PSRAM frame (command, address, waits, data; reads and writes, SPI or QPI form) keeps
// CS# low <= TCEM_NS at any clk >= CLK_MIN_KHZ. Init frames are short; flash frames are not split.
// ADDR_LSB / ADDR_W tie unused address bits to 0 (smaller
// address mux).
// WRAP (critical word first): init also sets the chips to 32 B wrapped bursts (PSRAM C0h after
// the reset/QPI steps, flash 77h with W6-4 = 100 after FFh); every burst (<= 32 B) then starts at
// req_addr and wraps inside its aligned 32 B block, writes too. With a tCEM split OFF_BITS = 5
// makes the continuation address wrap as well.
// Request: pulse req while !busy; hold req_* until busy falls (after the last rd_valid).
// Write data: byte 0 with req. wr_next pulses at the SCK rise of each byte's high-nibble cycle:
// hold that byte through the wr_next clock edge; the next byte is sampled 3*SCK_HALF clk later.
// GUARD (SCK_HALF 1): command/address/mode cycles, the first wait cycle (bus release), write data
// and the frame end get one extra clk in the SCK low phase; every pad change (D, OE, CS#) is made
// there, 1 clk after the SCK fall and 1 clk before the rise. Read waits + data stay clk/2.
// ALIGN_LOG > 0: split frames end at 2^ALIGN_LOG byte address boundaries (as late as the tCEM
// window allows; forced at the window end if it holds no boundary).
// RD_EVEN: a PSRAM read from an odd address goes out at the even address below; the first data
// byte is dropped (+2 SCK cycles). APS6404L silicon: QPI reads from an odd address return
// [a, a-1, ..] (wrap inside the 16-bit word); a tCEM split continuation can start odd too.
// qspi_mem_rt: the same engine with runtime cfg (CFG_*): guard, the tCEM limit at CLK_MIN2_KHZ,
// aligned splits, CS# high TCPH2_CLK; each only if its parameter enables it. Change cfg while idle.

`default_nettype none

module qspi_mem_rt #(
    parameter int SCK_HALF   = 1,          // clk cycles per SCK half period
    parameter int SEL_BITS   = 3,          // decoder code bits, or number of direct CS# lines
    parameter logic [SEL_BITS-1:0] SEL_IDLE = '1,   // select pattern with no chip selected
    parameter int N_CHIPS    = 1,
    parameter logic [N_CHIPS*SEL_BITS-1:0] CHIP_SEL = '0,  // select pattern per chip
    parameter logic [N_CHIPS-1:0] CHIP_FLASH = '0,         // 1 = flash, 0 = PSRAM
    parameter logic [7:0] RD_CMD = 8'hEB,
    parameter int RD_WAIT    = 6,          // cycles between address and data (mode + dummy)
    parameter int MODE_CYC   = 2,          // 0 or 2
    parameter logic [7:0] MODE_BYTE = 8'h00,   // flash M7-0; 8'hA0 with CONT
    parameter bit QPI        = 0,          // PSRAM commands in QPI form
    parameter bit CONT       = 0,          // flash continuous read
    parameter bit WRITE      = 0,          // PSRAM write path
    parameter logic [7:0] WR_CMD = 8'h38,
    parameter bit INIT       = 1,
    parameter int TCEM_CLK   = 200,        // CS# low cap in clk, 0 = no split (flash only)
    parameter int TCEM_NS    = 7500,       // PSRAM CS# low limit: APS6404L standard grade 8 us - margin
    parameter int CLK_MIN_KHZ = 15625,     // slowest clk of the build ("16 MHz" bench PWM = 15.625 MHz)
    parameter int TCPH_CLK   = 2,          // CS# high between frames (tCPH 18 ns, tRST 50 ns)
    parameter int LEN_BITS   = 8,          // req_len = bytes - 1
    parameter int OFF_BITS   = 8,          // address bits counted across split frames
    parameter int ADDR_LSB   = 0,          // req_addr bits below are 0 (aligned requests)
    parameter int ADDR_W     = 24,         // req_addr bits at and above are 0
    parameter bit IN_REG     = 0,          // sio_i registered in the IO tile (one clk late)
    parameter bit WRAP       = 0,          // 32 B wrapped bursts (see above)
    parameter bit CAP_RISE   = 0,          // sample read data at the SCK rise (see above)
    parameter bit GUARD_OPT  = 0,          // guard logic (cfg CFG_GUARD)
    parameter int ALIGN_LOG  = 0,          // aligned splits (cfg CFG_ALIGN), 0 = none
    parameter int CLK_MIN2_KHZ = 0,        // second tCEM limit (cfg CFG_LIM2), 0 = none
    parameter int TCPH2_CLK  = 0,          // second CS# high time (cfg CFG_TCPH2), 0 = none
    parameter bit RD_EVEN    = 0           // PSRAM reads start at even addresses (see above)
)(
    input  wire                 clk,
    input  wire                 rst,
    input  wire [3:0]           cfg,         // runtime options, see CFG_*
    input  wire                 req,
    input  wire                 req_we,
    input  wire [SEL_BITS-1:0]  req_sel,
    input  wire [23:0]          req_addr,
    input  wire [LEN_BITS-1:0]  req_len,
    output wire                 busy,
    output wire [7:0]           rd_data,     // valid while rd_valid (one clk per byte)
    output wire                 rd_valid,
    input  wire [7:0]           wr_data,     // byte 0 with req, next 3*SCK_HALF clk after wr_next
    output wire                 wr_next,
    output reg                  sck,
    output reg  [SEL_BITS-1:0]  sel,
    output logic [3:0]          sio_o,
    output logic                sio_oe,
    input  wire [3:0]           sio_i
);
    function automatic int imax(input int a, input int b);
        imax = a > b ? a : b;
    endfunction
    function automatic int imin(input int a, input int b);
        imin = a < b ? a : b;
    endfunction
    localparam int NIB        = 4;
    localparam int ADDR_BITS  = 24;
    localparam int US_KHZ     = 1000000;   // ns * kHz per clk
    localparam int TCEM_LIM   = TCEM_CLK > 0 ? imin(TCEM_CLK, TCEM_NS * CLK_MIN_KHZ / US_KHZ) : 0;
    localparam int TCEM_LIM2  = TCEM_CLK > 0 && CLK_MIN2_KHZ > 0 ?
                                imin(TCEM_CLK, TCEM_NS * CLK_MIN2_KHZ / US_KHZ) : TCEM_LIM;
    localparam int CFG_GUARD = 0, CFG_LIM2 = 1, CFG_ALIGN = 2, CFG_TCPH2 = 3;
    // Frame cycle numbers (cyc): command 0..7 (QPI form 6..7), address 8..13, then wait/data.
    localparam int A_CYC      = 8;
    localparam int W_CYC      = A_CYC + 6;
    localparam int D_CYC      = W_CYC + RD_WAIT;
    localparam int QPI_START  = A_CYC - 2;
    localparam int PS_START   = QPI ? QPI_START : 0;
    // Last cycle of a split frame (odd = byte end) so that CS# low < limit: plain 2 clk per cycle
    // (SCK_HALF 1); guard reads + N_SLOW_RD + 1 clk; guard writes 3 clk per cycle.
    localparam int N_SLOW_RD  = W_CYC + MODE_CYC - PS_START;
    function automatic int odd_last(input int ncyc);
        odd_last = (PS_START + ncyc - 1) % 2 ? PS_START + ncyc - 1 : PS_START + ncyc - 2;
    endfunction
    function automatic int last_plain(input int lim);
        last_plain = lim > 0 ? odd_last((lim / SCK_HALF - 1) / 2) : 0;
    endfunction
    function automatic int last_grd_rd(input int lim);
        last_grd_rd = lim > 0 ? odd_last((lim - 1 - (N_SLOW_RD + 1)) / 2) : 0;
    endfunction
    function automatic int last_grd_wr(input int lim);
        last_grd_wr = lim > 0 ? odd_last((lim - 1) / 3) : 0;
    endfunction
    localparam int LAST_CYC   = last_plain(TCEM_LIM);
    localparam int LAST_CYC2  = last_plain(TCEM_LIM2);
    localparam int LAST_GR    = GUARD_OPT ? last_grd_rd(TCEM_LIM)  : LAST_CYC;
    localparam int LAST_GR2   = GUARD_OPT ? last_grd_rd(TCEM_LIM2) : LAST_CYC2;
    localparam int LAST_GW    = GUARD_OPT ? last_grd_wr(TCEM_LIM)  : LAST_CYC;
    localparam int LAST_GW2   = GUARD_OPT ? last_grd_wr(TCEM_LIM2) : LAST_CYC2;
    // smallest data window (bytes) of any mode: reads from D_CYC (RD_EVEN: minus the dropped
    // byte), writes from W_CYC
    localparam int WIN_BYTES  = TCEM_LIM > 0 ? imin((LAST_CYC + 1 - D_CYC) / 2 - int'(RD_EVEN),
                                imin((LAST_GR + 1 - D_CYC) / 2 - int'(RD_EVEN), (LAST_GW + 1 - W_CYC) / 2)) : 1;
    localparam bit SPLIT      = TCEM_LIM > 0 && (CHIP_FLASH != '1) && (1 << LEN_BITS) > WIN_BYTES;
    localparam int TCPH_T     = (TCPH_CLK + SCK_HALF - 1) / SCK_HALF;
    localparam int TCPH2_T    = TCPH2_CLK > 0 ? (TCPH2_CLK + SCK_HALF - 1) / SCK_HALF : TCPH_T;
    localparam int ALIGN_B    = ALIGN_LOG > 0 ? 1 << ALIGN_LOG : 0;
    localparam int CW         = $clog2(imax(imax(D_CYC, imax(TCPH_T, TCPH2_T)),
                                            SPLIT ? imax(LAST_CYC2, LAST_CYC) + 2 * ALIGN_B : 1) + 1);
    localparam int ICW        = N_CHIPS > 1 ? $clog2(N_CHIPS) : 1;
    // Init: PSRAM steps {qpi form, command}; a flash gets SPI-form FFh (+ 77h with WRAP).
    localparam int PS_STEPS   = 4 + QPI + WRAP;
    localparam int FL_STEPS   = 1 + WRAP;
    localparam logic [7:0] CMD_RSTEN = 8'h66, CMD_RST = 8'h99, CMD_QPI_ON = 8'h35,
                           CMD_CRM_RESET = 8'hFF, CMD_WRAP_TGL = 8'hC0, CMD_SET_WRAP = 8'h77;
    localparam int WRAP_LOG   = 5;                 // 32 B wrap
    localparam logic [7:0] WRAP_W = 8'h40;         // flash W6-4 = 100: wrap on, 32 B

    typedef enum logic [1:0] {S_IDLE, S_RUN, S_DATA} state_t;
    state_t st;

`ifndef SYNTHESIS
    initial begin
        if (WIN_BYTES < 1) $error("qspi_mem: tCEM limit too small for one byte");
        if (TCEM_NS * CLK_MIN_KHZ / US_KHZ < 1 && TCEM_CLK > 0) $error("qspi_mem: TCEM_NS / CLK_MIN_KHZ");
        if (MODE_CYC != 0 && MODE_CYC != 2) $error("qspi_mem: MODE_CYC must be 0 or 2");
        if (RD_WAIT < MODE_CYC + 1 || RD_WAIT % 2) $error("qspi_mem: RD_WAIT even, > MODE_CYC");
        // frame fields are registered: a start must come >= 2 clk after a frame end
        if (TCPH_T * SCK_HALF < 2) $error("qspi_mem: TCPH_CLK must give >= 2 clk CS# high");
        // the start nibble (continuous read) must not depend on the registered split address
        if (SPLIT && OFF_BITS > ADDR_BITS - NIB) $error("qspi_mem: OFF_BITS > 20 with tCEM split");
        if (WRAP && LEN_BITS > WRAP_LOG) $error("qspi_mem: WRAP needs bursts <= 32 B (LEN_BITS <= 5)");
        if (WRAP && SPLIT && OFF_BITS != WRAP_LOG) $error("qspi_mem: WRAP with split needs OFF_BITS = 5");
        if (WRAP && CHIP_FLASH != '0 && MODE_CYC != 2) $error("qspi_mem: WRAP flash needs MODE_CYC = 2");
        if (GUARD_OPT && SCK_HALF != 1) $error("qspi_mem: GUARD needs SCK_HALF = 1");
        if (TCPH2_CLK > 0 && TCPH2_T < 2) $error("qspi_mem: TCPH2_CLK must give >= 2 clk CS# high");
        if (ALIGN_LOG > OFF_BITS) $error("qspi_mem: ALIGN_LOG > OFF_BITS");
    end
`endif

    reg [CW-1:0]       cyc;        // SCK cycle in frame / CS# high ticks
    reg                gap_q;      // CS# high long enough (cyc == TCPH_T - 1)
    reg                pend;       // frame to start (request, split, init)
    reg [LEN_BITS-1:0] nb;         // bytes done in this request
    reg                init_on;
    reg [ICW-1:0]      ic;
    reg [2:0]          is;
    reg                cont_ok;    // flash is in continuous-read mode
    reg                mid_q;      // GUARD: mid-low clk, pads load now
    reg                midn_q;     // GUARD: the coming SCK fall is followed by a mid-low clk
    reg                drop_q;     // RD_EVEN: the current data byte is the dropped one

    wire g_on  = GUARD_OPT && cfg[CFG_GUARD];
    wire l2_on = CLK_MIN2_KHZ > 0 && cfg[CFG_LIM2];
    wire al_on = ALIGN_LOG > 0 && cfg[CFG_ALIGN];
    wire t2_on = TCPH2_CLK > 0 && cfg[CFG_TCPH2];

    // ── Clock enable: one tick per SCK half period ──
    wire tick;
    generate if (SCK_HALF > 1) begin : g_pre
        reg [$clog2(SCK_HALF)-1:0] pre;
        always_ff @(posedge clk)
            if (rst || pre == 0) pre <= SCK_HALF - 1;
            else                 pre <= pre - 1'b1;
        assign tick = pre == 0;
    end else begin : g_nopre
        assign tick = !mid_q;   // GUARD: no SCK step in the mid-low clk
    end endgenerate

    // ── Current frame (client request or init step) ──
    function automatic logic sel_is_flash(input logic [SEL_BITS-1:0] s);
        sel_is_flash = 1'b0;
        for (int i = 0; i < N_CHIPS; i++)
            if (CHIP_FLASH[i] && s == CHIP_SEL[i*SEL_BITS +: SEL_BITS]) sel_is_flash = 1'b1;
    endfunction

    logic [7:0] i_cmd;
    logic       i_qpi;
    always_comb begin
        if (CHIP_FLASH[ic]) begin
            i_cmd = WRAP && is != 0 ? CMD_SET_WRAP : CMD_CRM_RESET;  i_qpi = 1'b0;
        end else begin
            case (is)
                3'd0:    begin i_cmd = CMD_RSTEN;  i_qpi = 1'b1; end
                3'd1:    begin i_cmd = CMD_RST;    i_qpi = 1'b1; end
                3'd2:    begin i_cmd = CMD_RSTEN;  i_qpi = 1'b0; end
                3'd3:    begin i_cmd = CMD_RST;    i_qpi = 1'b0; end
                default: if (WRAP && is == 3'(PS_STEPS - 1)) begin i_cmd = CMD_WRAP_TGL; i_qpi = QPI; end
                         else begin i_cmd = CMD_QPI_ON; i_qpi = 1'b0; end
            endcase
        end
    end
    wire i_last = CHIP_FLASH[ic] ? FL_STEPS == 1 || is == 3'(FL_STEPS - 1) : is == 3'(PS_STEPS - 1);
    wire i_long = WRAP && CHIP_FLASH[ic] && is != 0;   // 77h: command + 6 dummy + 2 W cycles

    wire                f_init  = INIT && init_on;
    wire [SEL_BITS-1:0] f_sel   = f_init ? CHIP_SEL[ic*SEL_BITS +: SEL_BITS] : req_sel;
    wire                f_flash = sel_is_flash(req_sel);
    wire                f_we    = WRITE && !f_init && req_we;
    wire                f_qpi   = f_init ? i_qpi : QPI && !f_flash;
    wire [7:0]          f_cmd   = f_init ? i_cmd : f_we ? WR_CMD : RD_CMD;
    wire                f_skip  = CONT && !f_init && f_flash && cont_ok;
    wire                f_long  = f_init && i_long;

    // Registered copies (init/request decode off the pad paths): f_* change only with req or at
    // a frame end, at least one clk edge before the next start.
    reg [7:0]          fq_cmd;
    reg                fq_we, fq_qpi, fq_skip, fq_long;
    always_ff @(posedge clk) begin
        fq_cmd   <= f_cmd;
        fq_we    <= f_we;
        fq_qpi   <= f_qpi;
        fq_skip  <= f_skip;
        fq_long  <= f_long;
    end

    // ── Address: req_addr (+ bytes done after a split, registered: nb settles at a frame end) ──
    localparam logic [ADDR_BITS:0] A_MASK = ((ADDR_BITS + 1)'(1) << ADDR_W) - ((ADDR_BITS + 1)'(1) << ADDR_LSB);
    wire [ADDR_BITS-1:0] a_req = req_addr & A_MASK[ADDR_BITS-1:0];
    wire [ADDR_BITS-1:0] a24;
    wire                 byte_done;
    generate if (SPLIT) begin : g_off
        reg [OFF_BITS-1:0] lo_q;
        always_ff @(posedge clk) lo_q <= a_req[OFF_BITS-1:0] + OFF_BITS'(nb);
        if (OFF_BITS < ADDR_BITS) begin : g_hi
            assign a24 = {a_req[ADDR_BITS-1:OFF_BITS], lo_q};
        end else begin : g_all
            assign a24 = lo_q;
        end
    end else begin : g_nooff
        assign a24 = a_req;
    end endgenerate

    always_ff @(posedge clk)
        if (!busy)          nb <= '0;
        else if (byte_done) nb <= nb + 1'b1;

    // ── Frame sequencer: state changes at ticks, cycle boundaries at SCK fall ticks ──
    // CS# rises at the last SCK fall (tCHD = SCK high time) and stays high TCPH_T ticks.
    // Frame decisions are registered at the SCK rise tick (cyc, nb are stable since the last
    // fall) and used at the next fall: keeps compares off the state-update path.
    localparam bit GAP0 = TCPH_T == 1;   // CS# high time met at the first idle tick
    wire [CW-1:0] c1 = cyc + 1'b1;   // next cycle (counter and stage A)
    wire fall      = tick && sck;
    wire rise      = tick && !sck && st != S_IDLE;
    wire start     = tick && st == S_IDLE && gap_q && pend;
    wire last_byte = nb == req_len;
    wire [CW-1:0] last_c = g_on ? (fq_we ? (l2_on ? CW'(LAST_GW2) : CW'(LAST_GW))
                                         : (l2_on ? CW'(LAST_GR2) : CW'(LAST_GR)))
                                : (l2_on ? CW'(LAST_CYC2) : CW'(LAST_CYC));
    // aligned split: this byte ends a 2^ALIGN_LOG block and the next block no longer fits
    wire al_split;
    generate if (ALIGN_LOG > 0) begin : g_al
        wire [ALIGN_LOG-1:0] a_lo = a_req[ALIGN_LOG-1:0] + nb[ALIGN_LOG-1:0];
        assign al_split = al_on && &a_lo && {1'b0, cyc} + (CW + 1)'(2 * ALIGN_B) > {1'b0, last_c};
    end else begin : g_noal
        assign al_split = 1'b0;
    end endgenerate
    wire split_now = SPLIT && !f_flash && (cyc == last_c || al_split);
    wire frame_end = st == S_DATA ? cyc[0] && !drop_q && (last_byte || split_now)
                                  : f_init && cyc == (fq_long ? CW'(W_CYC + MODE_CYC - 1) : CW'(A_CYC - 1));
    wire to_data   = cyc == (fq_we ? CW'(W_CYC - 1) : CW'(D_CYC - 1));
    assign byte_done = fall && st == S_DATA && cyc[0] && !drop_q;
    reg end_q, more_q, data_q;
    reg wn_q;   // write frame, even data cycle, SCK low: wr_next at the coming rise tick

    always_ff @(posedge clk) begin
        if (rst) begin
            st      <= S_IDLE;
            cyc     <= '0;
            gap_q   <= GAP0;
            sck     <= 1'b0;
            mid_q   <= 1'b0;
            wn_q    <= 1'b0;
            sel     <= SEL_IDLE;
            pend    <= INIT;
            init_on <= INIT;
            ic      <= '0;
            is      <= '0;
            cont_ok <= 1'b0;
        end else begin
            if (!busy && req) pend <= 1'b1;
            mid_q <= GUARD_OPT && fall && midn_q;
            if (mid_q && st == S_IDLE) sel <= SEL_IDLE;   // GUARD: deferred frame end
            if (tick) begin
                if (st == S_IDLE) begin
                    if (!gap_q) begin
                        cyc   <= c1;
                        gap_q <= cyc == (t2_on ? CW'(TCPH2_T - 2) : CW'(TCPH_T - 2));
                    end else if (pend) begin
                        pend <= 1'b0;
                        sel  <= f_sel;
                        st   <= S_RUN;
                        cyc  <= fq_skip ? CW'(A_CYC) : fq_qpi ? CW'(QPI_START) : '0;
                    end
                end else begin
                    sck <= !sck;
                    // state after this fall (st, cyc, sck hold until the rise): registered wr_next
                    wn_q <= sck && fq_we && !end_q && !c1[0] && (st == S_DATA || st == S_RUN && data_q);
                    if (!sck) begin
                        end_q  <= frame_end;
                        more_q <= !last_byte;
                        data_q <= to_data;
                    end else begin
                        cyc <= c1;
                        if (end_q) begin
                            st    <= S_IDLE;
                            if (!midn_q) sel <= SEL_IDLE;
                            cyc   <= '0;
                            gap_q <= GAP0 && !t2_on;
                            if (f_init) begin
                                if (i_last) begin
                                    is <= '0;
                                    if (ic == ICW'(N_CHIPS - 1)) init_on <= 1'b0;
                                    else                         ic <= ic + 1'b1;
                                end else is <= is + 1'b1;
                                pend <= !(i_last && ic == ICW'(N_CHIPS - 1));
                            end else begin
                                pend <= more_q;
                                if (CONT && f_flash && !fq_we) cont_ok <= 1'b1;
                            end
                        end else if (st == S_RUN && data_q) st <= S_DATA;
                    end
                end
            end
        end
    end

    // RD_EVEN: set at the start of a PSRAM read frame from an odd address, cleared after one byte
    always_ff @(posedge clk)
        if (rst)
            drop_q <= 1'b0;
        else if (start)
            drop_q <= RD_EVEN && !fq_we && !f_init && !f_flash && a24[0];
        else if (fall && st == S_DATA && cyc[0])
            drop_q <= 1'b0;

    wire rd_pend;   // last byte strobe still to come
    assign busy = st != S_IDLE || pend || rd_pend;

    // ── Pads, stage A: at the SCK rise of cycle cyc, prepare cycle c1 = cyc + 1 ──
    // Frame end: released. Data: write byte (low nibble latched here, high nibble taken from
    // wr_data at the fall; wr_next goes out with this rise). Else command / address / mode.
    wire [2:0] n         = c1[2:0];
    wire       next_data = st == S_DATA || to_data;
    wire       in_cmd1   = c1 < CW'(A_CYC);
    wire       in_addr1  = c1 < CW'(W_CYC);
    wire       mode1     = MODE_CYC > 0 && c1 < CW'(W_CYC + MODE_CYC);
    // the QPI form's high nibble goes out at the frame start
    wire [3:0] cmd_nib1  = fq_qpi ? fq_cmd[3:0] : {NIB{fq_cmd[~n]}};
    wire [7:0] mode_b    = fq_long ? WRAP_W : MODE_BYTE;
    wire [3:0] mode_nib1 = n[0] ? mode_b[3:0] : mode_b[7:4];
    logic [3:0] addr_nib1;
    always_comb begin
        case (n)
            3'd0:    addr_nib1 = a24[23:20];
            3'd1:    addr_nib1 = a24[19:16];
            3'd2:    addr_nib1 = a24[15:12];
            3'd3:    addr_nib1 = a24[11:8];
            3'd4:    addr_nib1 = a24[7:4];
            default: addr_nib1 = {a24[3:1], a24[0] && !drop_q};
        endcase
    end
    wire      wr_lo = WRITE && next_data;
    reg [3:0] nx_q;   // next nibble, or the write byte's low nibble
    reg       wh_q;   // next cycle sends wr_data[7:4]
    reg       oe_q;
    // GUARD: the next cycle's pads change (command/address/mode, bus release, write data) or the
    // frame ends: load them in a mid-low clk after the coming fall
    wire mid_next = g_on && (frame_end || fq_we || c1 <= CW'(W_CYC + MODE_CYC));
    always_ff @(posedge clk)
        if (rise) begin
            midn_q <= mid_next;
            nx_q <= wr_lo ? wr_data[3:0] : in_cmd1 ? cmd_nib1 : in_addr1 ? addr_nib1 : mode_nib1;
            wh_q <= wr_lo && cyc[0];
            oe_q <= !frame_end && (next_data ? fq_we : in_addr1 || mode1);
        end

    // ── Pads, stage B: load at the SCK fall (GUARD: in the mid-low clk after it); a frame start
    // loads the first nibble ──
    wire load = fall && !midn_q || mid_q;
    always_ff @(posedge clk)
        if (start)     sio_o <= fq_skip ? a24[ADDR_BITS-1 -: NIB] : fq_qpi ? fq_cmd[7:4] : {NIB{fq_cmd[7]}};
        else if (load) sio_o <= wh_q ? wr_data[7:4] : nx_q;
    always_ff @(posedge clk)
        if (rst)        sio_oe <= 1'b0;
        else if (start) sio_oe <= 1'b1;
        else if (load)  sio_oe <= oe_q;

    assign wr_next = wn_q && tick;

    // ── Read capture: nibble of the current cycle at its SCK rise (CAP_RISE) or ending fall ──
    wire cap = (CAP_RISE ? rise : fall) && st == S_DATA && !fq_we && !drop_q;
    reg [3:0] hi_q;
    generate if (IN_REG) begin : g_inreg
        reg cap_d, nib_d;
        always_ff @(posedge clk) begin
            cap_d <= cap && !rst;
            nib_d <= cyc[0];
            if (cap_d && !nib_d) hi_q <= sio_i;
        end
        assign rd_data  = {hi_q, sio_i};
        assign rd_valid = cap_d && nib_d;
        assign rd_pend  = cap_d;
    end else begin : g_incomb
        reg [3:0] lo_q;
        reg       v_q;
        always_ff @(posedge clk) begin
            v_q <= cap && cyc[0] && !rst;
            if (cap && !cyc[0]) hi_q <= sio_i;
            if (cap && cyc[0])  lo_q <= sio_i;
        end
        assign rd_data  = {hi_q, lo_q};
        assign rd_valid = v_q;
        assign rd_pend  = v_q;
    end endgenerate

`ifndef SYNTHESIS
    always @(posedge clk) if (!rst && st == S_IDLE && req && SPLIT && !WRAP &&
                              {1'b0, req_addr[OFF_BITS-1:0]} + req_len >= (1 << OFF_BITS))
        $display("ERR qspi_mem: burst %h+%0d crosses a 2^%0d boundary", req_addr, req_len, OFF_BITS);
`endif
endmodule

// Static configuration (no runtime cfg): GUARD / ALIGN_LOG fixed by parameter.
module qspi_mem #(
    parameter int SCK_HALF   = 1,
    parameter int SEL_BITS   = 3,
    parameter logic [SEL_BITS-1:0] SEL_IDLE = '1,
    parameter int N_CHIPS    = 1,
    parameter logic [N_CHIPS*SEL_BITS-1:0] CHIP_SEL = '0,
    parameter logic [N_CHIPS-1:0] CHIP_FLASH = '0,
    parameter logic [7:0] RD_CMD = 8'hEB,
    parameter int RD_WAIT    = 6,
    parameter int MODE_CYC   = 2,
    parameter logic [7:0] MODE_BYTE = 8'h00,
    parameter bit QPI        = 0,
    parameter bit CONT       = 0,
    parameter bit WRITE      = 0,
    parameter logic [7:0] WR_CMD = 8'h38,
    parameter bit INIT       = 1,
    parameter int TCEM_CLK   = 200,
    parameter int TCEM_NS    = 7500,
    parameter int CLK_MIN_KHZ = 15625,
    parameter int TCPH_CLK   = 2,
    parameter int LEN_BITS   = 8,
    parameter int OFF_BITS   = 8,
    parameter int ADDR_LSB   = 0,
    parameter int ADDR_W     = 24,
    parameter bit IN_REG     = 0,
    parameter bit WRAP       = 0,
    parameter bit CAP_RISE   = 0,
    parameter bit GUARD      = 0,          // pad changes mid SCK-low (see above)
    parameter int ALIGN_LOG  = 0,          // split frames end at 2^ALIGN_LOG byte boundaries
    parameter bit RD_EVEN    = 0           // PSRAM reads start at even addresses
)(
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 req,
    input  wire                 req_we,
    input  wire [SEL_BITS-1:0]  req_sel,
    input  wire [23:0]          req_addr,
    input  wire [LEN_BITS-1:0]  req_len,
    output wire                 busy,
    output wire [7:0]           rd_data,
    output wire                 rd_valid,
    input  wire [7:0]           wr_data,
    output wire                 wr_next,
    output wire                 sck,
    output wire [SEL_BITS-1:0]  sel,
    output wire [3:0]           sio_o,
    output wire                 sio_oe,
    input  wire [3:0]           sio_i
);
    localparam logic [3:0] CFG = {1'b0, ALIGN_LOG > 0, 1'b0, GUARD};   // CFG_TCPH2 CFG_ALIGN CFG_LIM2 CFG_GUARD
    qspi_mem_rt #(
        .SCK_HALF(SCK_HALF), .SEL_BITS(SEL_BITS), .SEL_IDLE(SEL_IDLE), .N_CHIPS(N_CHIPS),
        .CHIP_SEL(CHIP_SEL), .CHIP_FLASH(CHIP_FLASH), .RD_CMD(RD_CMD), .RD_WAIT(RD_WAIT),
        .MODE_CYC(MODE_CYC), .MODE_BYTE(MODE_BYTE), .QPI(QPI), .CONT(CONT), .WRITE(WRITE),
        .WR_CMD(WR_CMD), .INIT(INIT), .TCEM_CLK(TCEM_CLK), .TCEM_NS(TCEM_NS),
        .CLK_MIN_KHZ(CLK_MIN_KHZ), .TCPH_CLK(TCPH_CLK), .LEN_BITS(LEN_BITS), .OFF_BITS(OFF_BITS),
        .ADDR_LSB(ADDR_LSB), .ADDR_W(ADDR_W), .IN_REG(IN_REG), .WRAP(WRAP), .CAP_RISE(CAP_RISE),
        .GUARD_OPT(GUARD), .ALIGN_LOG(ALIGN_LOG), .RD_EVEN(RD_EVEN)
    ) core (
        .clk, .rst, .cfg(CFG), .req, .req_we, .req_sel, .req_addr, .req_len, .busy, .rd_data,
        .rd_valid, .wr_data, .wr_next, .sck, .sel, .sio_o, .sio_oe, .sio_i
    );
endmodule
