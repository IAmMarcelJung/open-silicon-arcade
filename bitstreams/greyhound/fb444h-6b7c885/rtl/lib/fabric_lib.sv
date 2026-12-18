// fabric_lib.sv — shared RTL for greyhound fabric designs (add to a design's RTL list).

`default_nettype none

// VGA timing counter (same as vga_demo timing.sv). counter < 0 = blanking.
module vga_timing #(
    parameter RESOLUTION  = 0,
    parameter FRONT_PORCH = 0,
    parameter SYNC_PULSE  = 0,
    parameter BACK_PORCH  = 0,
    parameter TOTAL       = 0,
    parameter POLARITY    = 0
)(
    input  logic clk,
    input  logic enable,
    input  logic reset_n,
    input  logic inc_1_or_4,
    output logic sync,
    output logic blank,
    output logic next,
    output logic signed [$clog2(TOTAL):0] counter
);
    assign next = counter >= RESOLUTION - 1 && enable;

    logic sync_tmp;
    assign sync_tmp = (counter >= -SYNC_PULSE - BACK_PORCH) && (counter < -BACK_PORCH);
    assign sync = POLARITY ? sync_tmp : ~sync_tmp;

    assign blank = (counter >= -FRONT_PORCH - SYNC_PULSE - BACK_PORCH) && (counter < 0);

    always_ff @(posedge clk) begin
        if (!reset_n) begin
            counter <= -FRONT_PORCH - SYNC_PULSE - BACK_PORCH;
        end else if (enable) begin
            counter <= (next) ? -FRONT_PORCH - SYNC_PULSE - BACK_PORCH : counter + (inc_1_or_4 ? 4 : 1);
        end
    end
endmodule

// Registered copy of a toggling clock enable: q follows src (q <= !src each clock, and src
// toggles). Primitive instances, so synthesis keeps every copy.
module ce_copy (
    input  logic clk,
    input  logic src,
    output logic q
);
    wire d;
    (* keep *) LUT1 #(.INIT(2'b01)) inv (.I0(src), .O(d));
    (* keep *) LUTFF ff (.CLK(clk), .D(d), .O(q));
endmodule

// ce_copy for a source that is itself a copy: q <= !src || rst. A copy of a copy would sit at 0 while
// the master toggle is held in reset (its first copies are 1), so its FFs would never see ce in reset.
module ce_relay (
    input  logic clk,
    input  logic rst,
    input  logic src,
    output logic q
);
    localparam logic [15:0] LUT_NOT0_OR1 = 16'hDDDD;   // O = !I0 || I1
    wire d;
    (* keep *) LUT4 #(.INIT(LUT_NOT0_OR1)) lut (.O(d), .I0(src), .I1(rst), .I2(1'b0), .I3(1'b0));
    (* keep *) LUTFF ff (.CLK(clk), .D(d), .O(q));
endmodule

// CPU peripheral bus via the 4 CPU_IF BELs (bit map = fabric_ihp primitive_wrappers.v
// peripheral_wrapper). Only live when firmware sets REG_XIF_OR_PERIPH = 1.
// O[] = from CPU, I[] = to CPU.
module peripheral_wrapper (
    output        REQ,
    output        WE,
    output [3: 0] BE,
    output [23:0] ADDR,
    output [31:0] WDATA,

    input         GNT,
    input         RVALID,
    input  [31:0] RDATA
);
    wire [63:0] O, I;

    assign WDATA = O[31:0];
    assign ADDR  = O[55:32];
    assign BE    = O[59:56];
    assign WE    = O[60];
    assign REQ   = O[61];

    assign I[31:0]  = RDATA;
    assign I[32]    = RVALID;
    assign I[33]    = GNT;
    assign I[63:34] = '0;

    (* keep, BEL="X5Y15.A" *) CPU_IF i_CPU_IF_0 (
        .I0(I[0]),  .I1(I[1]),  .I2(I[2]),  .I3(I[3]),  .I4(I[4]),  .I5(I[5]),
        .I6(I[6]),  .I7(I[7]),  .I8(I[8]),  .I9(I[9]),  .I10(I[10]),.I11(I[11]),
        .I12(I[12]),.I13(I[13]),.I14(I[14]),.I15(I[15]),
        .O0(O[0]),  .O1(O[1]),  .O2(O[2]),  .O3(O[3]),  .O4(O[4]),  .O5(O[5]),
        .O6(O[6]),  .O7(O[7]),  .O8(O[8]),  .O9(O[9]),  .O10(O[10]),.O11(O[11]),
        .O12(O[12]),.O13(O[13]),.O14(O[14]),.O15(O[15])
    );
    (* keep, BEL="X6Y15.A" *) CPU_IF i_CPU_IF_1 (
        .I0(I[16]),.I1(I[17]),.I2(I[18]),.I3(I[19]),.I4(I[20]),.I5(I[21]),
        .I6(I[22]),.I7(I[23]),.I8(I[24]),.I9(I[25]),.I10(I[26]),.I11(I[27]),
        .I12(I[28]),.I13(I[29]),.I14(I[30]),.I15(I[31]),
        .O0(O[16]),.O1(O[17]),.O2(O[18]),.O3(O[19]),.O4(O[20]),.O5(O[21]),
        .O6(O[22]),.O7(O[23]),.O8(O[24]),.O9(O[25]),.O10(O[26]),.O11(O[27]),
        .O12(O[28]),.O13(O[29]),.O14(O[30]),.O15(O[31])
    );
    (* keep, BEL="X8Y15.A" *) CPU_IF i_CPU_IF_2 (
        .I0(I[32]),.I1(I[33]),.I2(I[34]),.I3(I[35]),.I4(I[36]),.I5(I[37]),
        .I6(I[38]),.I7(I[39]),.I8(I[40]),.I9(I[41]),.I10(I[42]),.I11(I[43]),
        .I12(I[44]),.I13(I[45]),.I14(I[46]),.I15(I[47]),
        .O0(O[32]),.O1(O[33]),.O2(O[34]),.O3(O[35]),.O4(O[36]),.O5(O[37]),
        .O6(O[38]),.O7(O[39]),.O8(O[40]),.O9(O[41]),.O10(O[42]),.O11(O[43]),
        .O12(O[44]),.O13(O[45]),.O14(O[46]),.O15(O[47])
    );
    (* keep, BEL="X9Y15.A" *) CPU_IF i_CPU_IF_3 (
        .I0(I[48]),.I1(I[49]),.I2(I[50]),.I3(I[51]),.I4(I[52]),.I5(I[53]),
        .I6(I[54]),.I7(I[55]),.I8(I[56]),.I9(I[57]),.I10(I[58]),.I11(I[59]),
        .I12(I[60]),.I13(I[61]),.I14(I[62]),.I15(I[63]),
        .O0(O[48]),.O1(O[49]),.O2(O[50]),.O3(O[51]),.O4(O[52]),.O5(O[53]),
        .O6(O[54]),.O7(O[55]),.O8(O[56]),.O9(O[57]),.O10(O[58]),.O11(O[59]),
        .O12(O[60]),.O13(O[61]),.O14(O[62]),.O15(O[63])
    );
endmodule

// Single-port fabric SRAM (vector ports over the bit-level BEL). Synchronous read:
// dout valid the cycle after a men&ren access. bm = per-bit write mask (1 = write).
// The CPU has NO direct path into these SRAMs; designs must route CPU_IF here.
module sram_1024x32 (
    input  logic        men,
    input  logic        wen,
    input  logic        ren,
    input  logic [9:0]  addr,
    input  logic [31:0] bm,
    input  logic [31:0] din,
    output logic [31:0] dout
);
    IHP_SRAM_1024x32 sram (
        .ADDR0(addr[0]), .ADDR1(addr[1]), .ADDR2(addr[2]), .ADDR3(addr[3]),
        .ADDR4(addr[4]), .ADDR5(addr[5]), .ADDR6(addr[6]), .ADDR7(addr[7]),
        .ADDR8(addr[8]), .ADDR9(addr[9]),

        .BM0 (bm[0]),  .BM1 (bm[1]),  .BM2 (bm[2]),  .BM3 (bm[3]),
        .BM4 (bm[4]),  .BM5 (bm[5]),  .BM6 (bm[6]),  .BM7 (bm[7]),
        .BM8 (bm[8]),  .BM9 (bm[9]),  .BM10(bm[10]), .BM11(bm[11]),
        .BM12(bm[12]), .BM13(bm[13]), .BM14(bm[14]), .BM15(bm[15]),
        .BM16(bm[16]), .BM17(bm[17]), .BM18(bm[18]), .BM19(bm[19]),
        .BM20(bm[20]), .BM21(bm[21]), .BM22(bm[22]), .BM23(bm[23]),
        .BM24(bm[24]), .BM25(bm[25]), .BM26(bm[26]), .BM27(bm[27]),
        .BM28(bm[28]), .BM29(bm[29]), .BM30(bm[30]), .BM31(bm[31]),

        .DIN0 (din[0]),  .DIN1 (din[1]),  .DIN2 (din[2]),  .DIN3 (din[3]),
        .DIN4 (din[4]),  .DIN5 (din[5]),  .DIN6 (din[6]),  .DIN7 (din[7]),
        .DIN8 (din[8]),  .DIN9 (din[9]),  .DIN10(din[10]), .DIN11(din[11]),
        .DIN12(din[12]), .DIN13(din[13]), .DIN14(din[14]), .DIN15(din[15]),
        .DIN16(din[16]), .DIN17(din[17]), .DIN18(din[18]), .DIN19(din[19]),
        .DIN20(din[20]), .DIN21(din[21]), .DIN22(din[22]), .DIN23(din[23]),
        .DIN24(din[24]), .DIN25(din[25]), .DIN26(din[26]), .DIN27(din[27]),
        .DIN28(din[28]), .DIN29(din[29]), .DIN30(din[30]), .DIN31(din[31]),

        .WEN(wen), .REN(ren), .MEN(men),

        .DOUT0 (dout[0]),  .DOUT1 (dout[1]),  .DOUT2 (dout[2]),  .DOUT3 (dout[3]),
        .DOUT4 (dout[4]),  .DOUT5 (dout[5]),  .DOUT6 (dout[6]),  .DOUT7 (dout[7]),
        .DOUT8 (dout[8]),  .DOUT9 (dout[9]),  .DOUT10(dout[10]), .DOUT11(dout[11]),
        .DOUT12(dout[12]), .DOUT13(dout[13]), .DOUT14(dout[14]), .DOUT15(dout[15]),
        .DOUT16(dout[16]), .DOUT17(dout[17]), .DOUT18(dout[18]), .DOUT19(dout[19]),
        .DOUT20(dout[20]), .DOUT21(dout[21]), .DOUT22(dout[22]), .DOUT23(dout[23]),
        .DOUT24(dout[24]), .DOUT25(dout[25]), .DOUT26(dout[26]), .DOUT27(dout[27]),
        .DOUT28(dout[28]), .DOUT29(dout[29]), .DOUT30(dout[30]), .DOUT31(dout[31])
    );
endmodule
