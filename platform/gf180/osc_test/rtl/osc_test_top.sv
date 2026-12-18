// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// gf180 unused-block oscillation test (README.md). Loops of the bottom row: MULADD X6Y12 and RegFile X4Y12.
// Probe LUTs: I0 = inject (RP2040 square wave, positive control), the other inputs unconnected here;
// tools/osc_fasm.py routes them to loop wires in the routed fasm and sets the LUT to the XOR of all.
// Kick LUTs = kick AND rnd[i]: their outputs are unconnected here; osc_fasm.py routes each to a free block input
// (kick low: that input is 0). Pins: syn/gen_pcf.py.
`default_nettype none
module osc_test_top #(
  parameter N_NC = 38
) (
  input  wire            rst_n,      // RP2040 GP10
  input  wire            kick,       // RP2040 GP8
  input  wire            inject,     // RP2040 GP12
  output wire            uart_tx,    // RP2040 GP9 (UART1 RX)
  output wire            mul_gp,     // RP2040 GP11 (PWM5 B)
  output wire            rf_gp,      // RP2040 GP13 (PWM6 B)
  output wire            mul_la,     // J13.1
  output wire            rf_la,      // J13.2
  output wire            mul_smp,    // J13.3, after the synchroniser
  output wire            rf_smp,     // J13.4, after the synchroniser
  inout  wire [N_NC-1:0] nc
);
  localparam NRND = 9;
  wire clk, mul, rf;
  wire [NRND-1:0] rnd;
  (* keep *) Global_Clock clk_i (.CLK(clk));

  localparam [15:0] PASS_I0 = 16'hAAAA;   // osc_fasm.py rewrites it: XOR with the taps
  (* keep, BEL="X7Y12.E" *) LUT4 #(.INIT(PASS_I0)) osc_probe_mul (.O(mul), .I0(inject), .I1(), .I2(), .I3());
  (* keep, BEL="X5Y12.A" *) LUT4 #(.INIT(PASS_I0)) osc_probe_rf (.O(rf), .I0(inject), .I1(), .I2(), .I3());

  localparam [15:0] AND_I0_I1 = 16'h8888;
  (* keep, BEL="X7Y12.A" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_m0 (.O(), .I0(kick), .I1(rnd[0]), .I2(), .I3());
  (* keep, BEL="X7Y12.B" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_m1 (.O(), .I0(kick), .I1(rnd[1]), .I2(), .I3());
  (* keep, BEL="X7Y12.C" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_m2 (.O(), .I0(kick), .I1(rnd[2]), .I2(), .I3());
  (* keep, BEL="X7Y12.D" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_m3 (.O(), .I0(kick), .I1(rnd[3]), .I2(), .I3());
  (* keep, BEL="X7Y11.A" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_m4 (.O(), .I0(kick), .I1(rnd[4]), .I2(), .I3());
  (* keep, BEL="X3Y12.A" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_r0 (.O(), .I0(kick), .I1(rnd[5]), .I2(), .I3());
  (* keep, BEL="X3Y12.B" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_r1 (.O(), .I0(kick), .I1(rnd[6]), .I2(), .I3());
  (* keep, BEL="X3Y12.C" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_r2 (.O(), .I0(kick), .I1(rnd[7]), .I2(), .I3());
  (* keep, BEL="X3Y12.D" *) LUT4 #(.INIT(AND_I0_I1)) osc_kick_r3 (.O(), .I0(kick), .I1(rnd[8]), .I2(), .I3());

  osc_test #(.NPROBE(2), .NRND(NRND)) u (.clk(clk), .rst_n(rst_n), .probe({rf, mul}), .sampled({rf_smp, mul_smp}),
                                         .uart_tx(uart_tx), .rnd(rnd));
  assign mul_gp = mul;
  assign mul_la = mul;
  assign rf_gp = rf;
  assign rf_la = rf;

  localparam [0:0] HIZ = 1'b1;   // IO T: 1 = output disabled
  genvar j;
  generate for (j = 0; j < N_NC; j++) begin : g_nc
    (* keep *) IO_1_bidirectional_frame_config_pass io_nc (.PAD(nc[j]), .T(HIZ));
  end endgenerate
endmodule
