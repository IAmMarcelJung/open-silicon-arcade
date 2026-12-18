// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// audio_i2s_core.sv — 8-bit mono audio to a CS4344 I2S DAC (Digilent Pmod I2S2), drop-in for
// audio_pwm_core next to icache_fb (same write port, status, irq, NXT buffer; see README.md).
// Clocks: one free-running counter, cnt = 2^(SCLK_LOG2 + SLOT_LOG2 + 1) clocks per frame:
//   MCLK = cnt[MCLK_BIT], SCLK = cnt[SCLK_LOG2] (64 Fs), LRCK = cnt MSB (left = low).
//   Defaults at 25.175 MHz: 2048 clocks = Fs 12.29 kHz, MCLK clk/8 = 3.15 MHz (256 Fs, single
//   speed), SCLK clk/32. CS4344 single speed accepts 256x / 384x / 1024x at 2-50 kHz (512x only
//   42-67 kHz). Clock and LRCK pins are counter FFs, SDIN a FF: no glitches.
// Data: sample (unsigned) -> signed at load (MSB inverted), MSB first in both 32-bit channel slots,
//   zeros after (MSB-justified 24-bit word). sh rotates once per sent bit in SCLK periods 0..W-1 of
//   a slot: after W bits it holds the sample again (right channel, underrun hold). SDIN = that bit
//   one SCLK later (sd1 -> sdin): MSB in the 2nd SCLK period after the LRCK edge (I2S).
// Buffer: nxt as audio_pwm_core (written only when empty, else dropped); the frame tick (last SCLK
//   period of the right slot) moves the next sample into sh; tick with nxt empty = underrun: sh
//   holds, sticky flag. Tick = the frame's last clock (counter carry).
// Disable: counter held at 0 (all four pins static low = DAC power-down; restart: ~250 ms VQ ramp +
//   ~2000 frames before sound, so the firmware enables once and keeps it on), sh = 0 (silence).
// Write port (wr one clock, wsel = byte offset [9:2], low DEC_BITS decoded):
//   SEL_DATA W: [NXT*W-1:0] nxt (first-played in the low bits)
//   SEL_CTRL W: [0] enable [1] irq enable [2] clear underrun
// irq: level, registered: irq enable && nxt empty. status: [0] irq [1] underrun [2] nxt empty.
// ce: every FF advances only on ce clocks (half-rate fabric: ce every 2nd clock); 1 = full rate.

`default_nettype none

module audio_i2s_core #(
    parameter int NXT       = 1,          // samples per CPU write: 1 or 2
    parameter int W         = 8,          // sample bits (<= 2^SLOT_LOG2)
    parameter int MCLK_BIT  = 2,          // MCLK = clk / 2^(MCLK_BIT+1): 2 = 256 Fs, 0 = 1024 Fs
    parameter int SCLK_LOG2 = 4,          // SCLK = clk / 2^(SCLK_LOG2+1)
    parameter int SLOT_LOG2 = 5,          // SCLK periods per channel slot (32 -> SCLK = 64 Fs)
    parameter int DEC_BITS  = 3,          // wsel bits decoded (sparse host ctrl block: aliases)
    parameter logic [7:0] SEL_DATA = 6,
    parameter logic [7:0] SEL_CTRL = 7
) (
    input  logic        clk,
    input  logic        ce,
    input  logic        rst,
    input  logic        wr,
    input  logic [7:0]  wsel,
    input  logic [31:0] wdata,
    output logic [2:0]  status,
    output logic        irq,
    output logic        mclk,
    output logic        sclk,
    output logic        lrck,
    output logic        sdin
);
    localparam int NXT_BITS = NXT * W;
    localparam int CNT_BITS = SCLK_LOG2 + 1 + SLOT_LOG2 + 1;   // SCLK phase, slot bit, channel
    localparam int SLOT_LSB = SCLK_LOG2 + 1;
    localparam int CH_BIT   = CNT_BITS - 1;
    localparam int ACT_LOG2 = $clog2(W);                        // slot bits 0..2^ACT_LOG2-1 sent
    localparam logic [NXT-1:0] LVL_FULL = '1;
    localparam CTRL_EN = 0, CTRL_IRQ = 1, CTRL_CLR = 2;
    initial if (W != 1 << ACT_LOG2 || ACT_LOG2 > SLOT_LOG2 || MCLK_BIT >= SCLK_LOG2)
        $error("audio_i2s_core: W must be a power of 2 <= slot, MCLK faster than SCLK");

    logic [CNT_BITS-1:0] cnt;
    logic [NXT_BITS-1:0] nxt;
    logic [NXT-1:0]      lvl;             // samples in nxt (thermometer)
    logic [W-1:0]        sh;              // playing sample, signed, rotating
    logic                en, irq_en, urun;

    wire empty = !lvl[0];
    wire wctl  = wr && wsel[DEC_BITS-1:0] == SEL_CTRL[DEC_BITS-1:0];
    wire wdat  = wr && wsel[DEC_BITS-1:0] == SEL_DATA[DEC_BITS-1:0];
    wire [SLOT_LOG2-1:0] slot = cnt[SLOT_LSB +: SLOT_LOG2];
    // Counter in two adders: their carries mark an SCLK period's and the frame's last clock.
    wire [SLOT_LSB:0]          lo_inc = {1'b0, cnt[SLOT_LSB-1:0]} + 1'b1;
    wire [CNT_BITS-SLOT_LSB:0] hi_inc = {1'b0, cnt[CNT_BITS-1:SLOT_LSB]} + lo_inc[SLOT_LSB];
    wire sclk_last = lo_inc[SLOT_LSB];                          // SCLK falls at the next edge
    wire active    = slot[SLOT_LOG2-1:ACT_LOG2] == '0;          // slot bit < W
    wire shift     = sclk_last && active;
    wire tick      = hi_inc[CNT_BITS-SLOT_LSB];                 // last clock of the frame
    wire [W-1:0] smp_in = {~nxt[W-1], nxt[W-2:0]};              // unsigned -> signed

    // Pin side without rst: en is reset, !en clears cnt, sh and sdin: all four pins low 2 clocks
    // into the reset.
    always_ff @(posedge clk) if (ce) begin
        cnt <= en ? {hi_inc[CNT_BITS-SLOT_LSB-1:0], lo_inc[SLOT_LSB-1:0]} : '0;
        if (!en)
            sdin <= 1'b0;
        else if (sclk_last)
            sdin <= active && sh[W-1];
        if (!en)
            sh <= '0;
        else if (tick && !empty)
            sh <= smp_in;
        else if (shift)
            sh <= {sh[W-2:0], sh[W-1]};
        if (wdat && empty)
            nxt <= wdata[NXT_BITS-1:0];
        else if (NXT > 1 && tick && !empty)
            nxt <= nxt >> W;
    end

    always_ff @(posedge clk) if (ce) begin
        if (rst) begin
            en <= 1'b0; irq_en <= 1'b0; urun <= 1'b0; lvl <= '0; irq <= 1'b0;
        end else begin
            if (wctl) begin
                en     <= wdata[CTRL_EN];
                irq_en <= wdata[CTRL_IRQ];
            end
            if (wdat && empty)
                lvl <= LVL_FULL;
            else if (tick && !empty)
                lvl <= lvl >> 1;
            if (tick && empty)
                urun <= 1'b1;
            else if (wctl && wdata[CTRL_CLR])
                urun <= 1'b0;
            irq <= irq_en && empty;
        end
    end
    assign mclk   = cnt[MCLK_BIT];
    assign sclk   = cnt[SCLK_LOG2];
    assign lrck   = cnt[CH_BIT];
    assign status = {empty, urun, irq};
endmodule
