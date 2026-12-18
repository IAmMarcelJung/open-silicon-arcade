// 8:1 select on a hard MULADD (Q = A * B + C, combinational): B = one-hot 1 << (7 - sel) puts A[sel] on Q[7];
// with B = 0, Q[7] = C7 (alternative input). No private LUTs needed (unlike FABULOUS_MUX8).
`default_nettype none
module nib_muladd_mux (
  input  wire [7:0] a,        // data
  input  wire [7:0] b,        // one-hot 1 << (7 - sel), or 0
  input  wire       c7,       // output when b = 0
  output wire       o
);
  wire [19:0] q;
  MULADD #(.A_reg(0), .B_reg(0), .C_reg(0), .signExtension(0), .ACC(0), .ACCout(0)) i_m (
    .A0(a[0]), .A1(a[1]), .A2(a[2]), .A3(a[3]), .A4(a[4]), .A5(a[5]), .A6(a[6]), .A7(a[7]),
    .B0(b[0]), .B1(b[1]), .B2(b[2]), .B3(b[3]), .B4(b[4]), .B5(b[5]), .B6(b[6]), .B7(b[7]),
    .C0(1'b0), .C1(1'b0), .C2(1'b0), .C3(1'b0), .C4(1'b0), .C5(1'b0), .C6(1'b0), .C7(c7),
    .C8(1'b0), .C9(1'b0), .C10(1'b0), .C11(1'b0), .C12(1'b0), .C13(1'b0), .C14(1'b0), .C15(1'b0),
    .C16(1'b0), .C17(1'b0), .C18(1'b0), .C19(1'b0), .clr(1'b0),
    .Q0(q[0]), .Q1(q[1]), .Q2(q[2]), .Q3(q[3]), .Q4(q[4]), .Q5(q[5]), .Q6(q[6]), .Q7(q[7]),
    .Q8(q[8]), .Q9(q[9]), .Q10(q[10]), .Q11(q[11]), .Q12(q[12]), .Q13(q[13]), .Q14(q[14]), .Q15(q[15]),
    .Q16(q[16]), .Q17(q[17]), .Q18(q[18]), .Q19(q[19]));
  assign o = q[7];
endmodule
