// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0

// audio_pwm_core.sv — 8-bit audio on one pin, lean enough to sit next to icache_fb (see README.md).
// Sample clock: one sample every LINES_PER_SAMPLE pulses of `line` (the host's VGA line start,
// 25.175 MHz / 800 = 31.47 kHz: 3 lines = 10.49 kHz; the firmware resamples 11025 Hz).
// Modulator: MOD_PWM = 0: first-order sigma-delta at the clock rate (8-bit accumulator, carry =
// pin; noise far above audio, one RC filters it); 1: PWM, 2^8-clock carrier (98.3 kHz at 25 MHz).
// Buffer: smp (playing) + nxt (NXT samples, written in one go, first-played in the low byte). The
// CPU writes nxt only when it is empty (a write to a non-empty nxt is dropped); a tick moves the
// next sample into smp; a tick with nxt empty = underrun: smp holds (no click), sticky flag.
// Reset: smp = mid level (enable starts at 50 % duty, no step).
// Same write port as lcd_fifo_core (wr one clock, wsel = byte offset [9:2], low DEC_BITS decoded):
//   SEL_DATA W: [NXT*8-1:0] nxt
//   SEL_CTRL W: [0] enable (pin, amp_sd_n) [1] irq enable [2] clear underrun
// irq: level, registered: irq enable && nxt empty (cleared by writing nxt).
// status: [0] irq [1] underrun [2] nxt empty.

`default_nettype none

module audio_pwm_core #(
    parameter int NXT              = 1,   // samples per CPU write: 1 (IRQ per sample) or 2
    parameter int LINES_PER_SAMPLE = 3,
    parameter bit MOD_PWM          = 0,
    parameter int DEC_BITS         = 3,   // wsel bits decoded (sparse host ctrl block: aliases)
    parameter logic [7:0] SEL_DATA = 6,
    parameter logic [7:0] SEL_CTRL = 7
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        line,             // one-clock strobe per VGA line
    input  logic        wr,
    input  logic [7:0]  wsel,
    input  logic [31:0] wdata,
    output logic [2:0]  status,
    output logic        irq,
    output logic        pin,
    output logic        amp_sd_n
);
    localparam int W        = 8;          // sample bits
    localparam int NXT_BITS = NXT * W;
    // Counters as shift registers (no carry chains): lvl = thermometer of samples in nxt, ln =
    // one-hot line phase.
    localparam logic [NXT-1:0]              LVL_FULL = '1;
    localparam logic [LINES_PER_SAMPLE-1:0] LN_FIRST = 1;
    localparam logic [W-1:0]        SMP_MID  = 1 << (W - 1);   // 50 % duty = silence
    localparam CTRL_EN = 0, CTRL_IRQ = 1, CTRL_CLR = 2;

    logic [NXT_BITS-1:0] nxt;
    logic [NXT-1:0]      lvl;             // samples in nxt (thermometer)
    logic [W-1:0]        smp, acc;
    logic [LINES_PER_SAMPLE-1:0] ln;
    logic                en, irq_en, urun;

    wire tick  = line && ln[LINES_PER_SAMPLE-1];
    wire empty = !lvl[0];
    wire wctl  = wr && wsel[DEC_BITS-1:0] == SEL_CTRL[DEC_BITS-1:0];
    wire wdat  = wr && wsel[DEC_BITS-1:0] == SEL_DATA[DEC_BITS-1:0];

    always_ff @(posedge clk) begin
        if (rst) begin
            en <= 1'b0; irq_en <= 1'b0; urun <= 1'b0; lvl <= '0; ln <= LN_FIRST; acc <= '0;
            pin <= 1'b0; irq <= 1'b0;
            smp <= SMP_MID;
        end else begin
            if (line)
                ln <= {ln[LINES_PER_SAMPLE-2:0], ln[LINES_PER_SAMPLE-1]};
            if (wctl) begin
                en     <= wdata[CTRL_EN];
                irq_en <= wdata[CTRL_IRQ];
            end
            if (wdat && empty) begin
                nxt <= wdata[NXT_BITS-1:0];
                lvl <= LVL_FULL;
            end else if (tick && !empty) begin
                smp <= nxt[W-1:0];
                nxt <= nxt >> W;
                lvl <= lvl >> 1;
            end
            if (tick && empty && en)
                urun <= 1'b1;
            else if (wctl && wdata[CTRL_CLR])
                urun <= 1'b0;
            if (MOD_PWM) begin
                acc <= acc + 1'b1;                    // carrier counter
                pin <= en && acc < smp;
            end else begin
                {pin, acc} <= {1'b0, acc} + smp;      // carry out = 1-bit stream
                if (!en) pin <= 1'b0;
            end
            irq <= irq_en && empty;
        end
    end
    assign amp_sd_n = en;
    assign status   = {empty, urun, irq};
endmodule
