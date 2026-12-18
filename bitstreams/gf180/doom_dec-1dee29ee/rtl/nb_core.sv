// nb_core: nibble-serial RV32I core for the gf180mcu FABulous fabric.
// - RF in 8 RegFile_32x4 tiles (tile t = nibble t of x0..x31), port A select on 4 MULADDs (B = one-hot, C7 = the
//   load nibble when masked; the PC nibble enters opa directly), port B select on 4 MUX8 whose private LUTs also carry the
//   immediate bits (B and imm are never needed in the same step); sign/zero fill of the operand after the MUX8.
// - PC = the I$ index register pcr (PC[17:2], +1 or nibble-loaded jump target); EA/target in 1 RegFile tile (T).
// - IR = I$ SRAM outputs (nb_icache). SoC: gf_soc INT_SR=0, BURST=1, ADR_STREAM=1, byte-addressed loads/stores.
// Per nibble step: S1 = operand select -> opa/opb FFs; S2 = adder / logic / funnel -> RF, T, pcr.
// Shifts: nibble offset = read index rc (loaded with shamt[4:2]), bit offset = 2 MULADD funnels (right: A = {opa,
// prev}, left: A = {prev, opa}); SLL runs from the top nibble down (read index ~rc) so rd == rs1 is safe.
// Load data: qnib -> port A C7 -> opa -> adder -> RF; nibbles beyond the access size are sign/zero filled (opa fill).
// Short loads (lb/lh from flash/PSRAM): nb_seq reads only 2 x bytes nibbles; one extra cycle sFIL after the ack writes
// the fill nibble into all upper tiles at once (periph reads keep 8 strobes).
// Zmmul (ZMMUL=1): column (product-scanning) multiply on the left funnel MULADD f_l, one 4x4 nibble product per clock
// in state sMC: A = {prev = 0, opa = a_i}, B[7:4] = b_k (gated), C[15:4] = 12-bit column accumulator acc (+ link pcq),
// Q[7:4] = result nibble at the column end. Port A index i = ~n, port B index k = rc (column j: n from ~j up to 15,
// rc from 0 up to j). mul = columns 0..7 (36 products), mulh* = 16-nibble sign/zero-extended operands (opa fill / port-B
// fill), columns 0..15 (136 products), result = columns 8..15. Column end (n = 15): rc counts on to j + 1, n wraps to 0;
// then one bubble step (ce2, product gated) loads n = ~rc and clears rc (n's load value from the rc FF, not rc_d: rc_d
// fanout would unpack rc's 4 LUT4_HA+FF pairs). Result nibbles go to the T tile (rd may be rs1/rs2), then a normal EX
// pass copies T -> rd (opa = T via port-A C7, opb = 0): mul 53 clk, mulh* 161 clk.
`default_nettype none
`ifndef NIB_TAG_W
`define NIB_TAG_W 7          // I$ tag = PC[10+NIB_TAG_W:11]; > 7 only in sim
`endif
module nb_core #(parameter ZMMUL = 1) (
  input  wire        clk,
  input  wire        rst,
  // nb_seq
  output wire        fill_req,
  output wire        dreq,
  output wire        dwr,
  output reg         mem_ram,
  output wire        dper,
  output wire [1:0]  dsize,
  input  wire        ack,
  input  wire [4:0]  scnt,
  output wire [3:0]  anib,
  output wire [3:0]  nib_out,
  input  wire        qshift,
  input  wire [3:0]  qnib,
  output reg         psel_gpo,
  output reg         psel_spi,
  output reg         psel_pal,
  output wire [31:0] dbg_ir,
  output wire [31:0] dbg_pcr,
  output reg         dbg_retire
);
  localparam NIB = 4, TILES = 8;
  localparam PCR_W = 9 + `NIB_TAG_W;            // counting PC bits PC[PCR_W+1:2]
  localparam NSH   = (PCR_W + 5) / 4;           // jump target nibbles shifted into pcr (nb_icache)
  localparam XW    = 4 * NSH - 2;               // pcr = PC[XW+1:2]
  localparam PC_LSB = 2;
  localparam [4:0] OP_LOAD = 5'b00000, OP_OPIMM = 5'b00100, OP_AUIPC = 5'b00101, OP_STORE = 5'b01000,
                   OP_OP = 5'b01100, OP_LUI = 5'b01101, OP_BRANCH = 5'b11000, OP_JALR = 5'b11001,
                   OP_JAL = 5'b11011;
  // LUT4 / LUT4_HA truth tables, O = INIT[{I3,I2,I1,I0}] (LUT4_HA: I0 = Ci)
  localparam [15:0] L_BSEL  = 16'hACAC;         // I2 ? I0 : I1          (MUX8 input: rs2 bit or imm bit)
  localparam [15:0] L_CNT   = 16'hF606;         // I2 ? I3 : I1 ^ Ci     (loadable counter bit)
  localparam [15:0] L_LINK0 = 16'h96F0;         // I3 ? I1 ^ I2 ^ Ci : I2 (link adder bit 0 / slt bit)
  localparam [15:0] L_LINK  = 16'h9600;         // I3 ? I1 ^ I2 ^ Ci : 0  (link adder bits 1..3)
  localparam [15:0] L_CAND  = 16'h8888;         // I1 & Ci               (carry out, gated)
  localparam [15:0] L_CSTART = 16'h0000;        // carry start: Co = I1 & I2
  localparam [15:0] L_AOH0  = 16'h0001;         // ~I3 & ({I2,I1,I0} == 0); one-hot output k: << (7 - k)
  localparam [15:0] L_OPA   = 16'hF0CA;         // I3 ? I2 : (I2 ? I1 : I0)   (muxa, pcn, am0, am1)
  localparam [15:0] L_LGC   = 16'h8E60;         // {I3,I2}: 01 I0^I1, 10 I0|I1, 11 I0&I1, 00 0
  localparam [15:0] L_WD    = 16'hFFF8;         // (I0 & I1) | I2 | I3        (sum, arith, qr, ql)
  localparam [3:0]  SHIFT_START = 4'hF;         // shifts start one priming step early (n = -1)
  localparam [2:0]  TOP_NIB = 3'd7;
  localparam [2:0]  SRA_SIGN_NIB = 3'd7;        // SRA: sign = bit 3 of rs1 nibble 7
  localparam [2:0]  LD_SIGN_RC = 3'd6;          // load: rc at the top byte's high nibble
  localparam        FIL_LB = 2, FIL_LH = 4;     // first fill tile of a short lb / lh

  // ---------------- state ----------------
  reg sF, sEX, sMEM, pass2, sFIL, sMC;
  reg mcs2, ce2;                                // sMC S2 step (B gate, not after the bubble), column end in S2 = bubble S1
  reg psel;                                     // data access is a periph access (EA[31:29] != 0)
  reg [3:0] n;                                  // step: EX -1(15)..9; MEM: data strobe count
  reg [3:0] rc;                                 // read index (+ out-of-range bit 3)
  reg [2:0] wk;                                 // S2 write nibble
  reg       wvalid, wpass, jwv;                 // S2: RF write, any EX step, jump-target step

  // ---------------- I-cache ----------------
  wire [31:0] q;
  wire        ir_ok, done, inc;
  wire        pc_sh;
  (* keep *) wire jpass;                        // jump pass (decode below; declared here for the nb_icache port)
  wire [3:0]  sum;
  wire [XW-1:0] pcr;
  nb_icache i_ic (
    .clk(clk), .rst(rst), .req(done), .ir_ok(ir_ok), .q(q), .inc(inc), .jsh(jpass), .pc_sh(pc_sh), .pc_nxt(sum),
    .fill_req(fill_req), .scnt(scnt), .ack(ack), .qshift(qshift), .qnib(qnib), .pcr_o(pcr));
  assign dbg_pcr = {{(32-XW){1'b0}}, pcr};
  assign dbg_ir  = q;

  // ---------------- decode (combinational from the IR) ----------------
  wire [4:0] op   = q[6:2];
  wire [2:0] f3   = q[14:12];
  wire       f7b5 = q[30];
  wire [4:0] rd = q[11:7], rs1 = q[19:15], rs2 = q[24:20];
  wire is_lui = op == OP_LUI, is_auipc = op == OP_AUIPC, is_jal = op == OP_JAL, is_jalr = op == OP_JALR;
  wire is_br  = op == OP_BRANCH, is_ld = op == OP_LOAD, is_st = op == OP_STORE;
  wire is_opi = op == OP_OPIMM, is_op = op == OP_OP;
  wire is_alu   = is_opi | is_op;
  wire is_mul   = (ZMMUL != 0) & is_op & q[25];  // mul, mulh, mulhsu, mulhu (f3[2] = 0)
  wire mulh     = is_mul & (f3[1:0] != 2'b00);
  wire alu_x    = is_opi | (is_op & ~is_mul);    // ALU decode without the multiplies
  wire op_shift = alu_x & (f3[1:0] == 2'b01);
  wire op_slt   = alu_x & (f3[2:1] == 2'b01);
  wire op_logic = is_alu & f3[2] & (f3[1:0] != 2'b01);   // Zmmul: f3[2] = 0
  wire mcp      = is_mul & ~sMC;                 // mul copy pass (sEX; sF: don't care): opa = T, opb = 0
  wire sll      = op_shift & ~f3[2];
  wire shr      = op_shift & f3[2];
  wire sra      = shr & f7b5;
  wire jl       = is_jal | is_jalr;
  wire ldst     = is_ld | is_st;
  wire brp1     = is_br & ~pass2;
  assign jpass  = jl | (is_br & pass2);          // LUT boundary (keep; timing: pcn index select)
  wire wr_rd    = is_lui | is_auipc | jl | is_alu;
  wire arith    = ~(op_logic | op_shift | op_slt | jl);   // sum -> rd (add/sub/lui/auipc, load data)
  wire rs1z = rs1 == 5'd0, rs2z = rs2 == 5'd0;   // x0 read masks: x0's RF entries may hold junk (sFIL)
  wire selpc = sEX & (is_auipc | is_jal | (is_br & pass2));
  (* keep *) wire zA = rs1z | is_lui;
  wire use_b = is_op | brp1 | sMEM;             // MUX8 carries rs2 (else the immediate)
  wire sub   = (is_op & (f3 == 3'b000) & f7b5) | op_slt | brp1;

  // step decode (EX: n in {15, 0..9})
  wire n0 = (n == 4'd0);
  wire n7  = ~n[3] & (n[2:0] == 3'd7);
  wire n8  = n[3] & ~n[1] & ~n[0];
  wire n9  = n[3] & ~n[1] & n[0];
  wire n10 = n[3] & n[1] & ~n[0];
  wire in_rng = ~n[3];                          // S1 step reads a nibble that S2 writes

  // ---------------- T tile (EA / jump target, written every EX step) ----------------
  wire [3:0] ta, tb;
  wire [3:0] wd;
  RegFile_32x4 i_tt (
    .D0(wd[0]), .D1(wd[1]), .D2(wd[2]), .D3(wd[3]),
    .W_ADR0(wk[0]), .W_ADR1(wk[1]), .W_ADR2(wk[2]), .W_ADR3(1'b0), .W_ADR4(1'b0), .W_en(wpass),
    .AD0(ta[0]), .AD1(ta[1]), .AD2(ta[2]), .AD3(ta[3]),
    .A_ADR0(scnt[0]), .A_ADR1(scnt[1]), .A_ADR2(scnt[2]), .A_ADR3(1'b0), .A_ADR4(1'b0),
    .BD0(tb[0]), .BD1(tb[1]), .BD2(tb[2]), .BD3(tb[3]),
    .B_ADR0(rc[0]), .B_ADR1(rc[1]), .B_ADR2(rc[2]), .B_ADR3(1'b0), .B_ADR4(1'b0), .CLK(clk));

  // PC nibble (pcr) for auipc/jal/branch targets/link and the fetch address
  // jump passes shift the target into pcr (one nibble per S2 step): S1 of nibble c = 1..NSH-1 finds the old nibble c
  // at nibble position 1 (c - 1 shifts done); c >= NSH reads a zero nibble (index c)
  wire [2:0]  rcj   = (rc[2:0] == 3'd0) ? 3'd0 : (rc[2:0] < NSH) ? 3'd1 : rc[2:0];
  wire [2:0]  pnsel = sF ? scnt[2:0] : jpass ? rcj : rc[2:0];
  wire [31:0] pcfull = {{(32-PCR_W-PC_LSB){1'b0}}, pcr[PCR_W-1:0], {PC_LSB{1'b0}}};   // PC < 2^(PCR_W+2)
  wire [3:0]  pcn = pcfull[NIB*pnsel +: NIB];
  // address nibble for nb_seq: data EA from T; line fill = line address (nibble 0 = 0)
  assign anib = sMEM ? ta : (pcn & {NIB{scnt[2:0] != 3'd0}});

  // ---------------- register file ----------------
  wire [3:0] ra [0:TILES-1];
  wire [3:0] rb [0:TILES-1];
  wire [TILES-1:0] w_en;
  genvar t, b;
  // sFIL: lb fills tiles 2..7, lh 4..7 (wd = fill nibble: opa filled, opb = c = 0 from the ack cycle)
  // sFIL W_en bypasses wvalid: lb/lh to rd = x0 writes x0's upper tiles. Safe ONLY because every x0 read is masked
  // at the read side (port A: rs1z -> zA -> amask; port B: rs2z -> bfill, nib_out). Keep that invariant.
  generate for (t = 0; t < TILES; t = t + 1) begin : g_wen
    if (t < FIL_LH) begin : g_lo
      if (t < FIL_LB) begin : g_d
        assign w_en[t] = wvalid & (wk == t);
      end else begin : g_b
        assign w_en[t] = (wvalid & (wk == t)) | (sFIL & ~f3[0]);
      end
    end else begin : g_hi
      assign w_en[t] = (wvalid & (wk == t)) | sFIL;
    end
  end endgenerate
  generate for (t = 0; t < TILES; t = t + 1) begin : g_rf
    RegFile_32x4 i_rf (
      .D0(wd[0]), .D1(wd[1]), .D2(wd[2]), .D3(wd[3]),
      .W_ADR0(rd[0]), .W_ADR1(rd[1]), .W_ADR2(rd[2]), .W_ADR3(rd[3]), .W_ADR4(rd[4]), .W_en(w_en[t]),
      .AD0(ra[t][0]), .AD1(ra[t][1]), .AD2(ra[t][2]), .AD3(ra[t][3]),
      .A_ADR0(rs1[0]), .A_ADR1(rs1[1]), .A_ADR2(rs1[2]), .A_ADR3(rs1[3]), .A_ADR4(rs1[4]),
      .BD0(rb[t][0]), .BD1(rb[t][1]), .BD2(rb[t][2]), .BD3(rb[t][3]),
      .B_ADR0(rs2[0]), .B_ADR1(rs2[1]), .B_ADR2(rs2[2]), .B_ADR3(rs2[3]), .B_ADR4(rs2[4]), .CLK(clk));
  end endgenerate

  // port A: MULADD select, B = one-hot(7 - asel) unless masked; C7 = PC nibble (selpc) or load nibble (MEM)
  // (* keep *): LUT boundaries so ABC does not pull decode logic into the datapath LUTs (path depth)
  (* keep *) wire [2:0] asel = sMC ? ~n[2:0] : rc[2:0] ^ {3{sll}};
  // amask = zA | sMEM | mcp as one LUT4 (timing: no extra level for mcp)
  localparam [15:0] L_AMASK = 16'hEFEE;         // I0 zA | I1 sMEM | (I3 is_mul & ~I2 sMC)
  wire amask;
  (* keep *) LUT4 #(.INIT(L_AMASK)) l_am (.O(amask), .I0(zA), .I1(sMEM), .I2(sMC), .I3(is_mul));
  wire [7:0] aoh;
  genvar k;
  generate for (k = 0; k < TILES; k = k + 1) begin : g_aoh
    (* keep *) LUT4 #(.INIT(L_AOH0 << (TILES - 1 - k))) l (.O(aoh[k]), .I0(asel[0]), .I1(asel[1]), .I2(asel[2]), .I3(amask));
  end endgenerate
  wire [3:0] c7  = sMEM ? qnib : tb & {NIB{mcp}};
  wire [3:0] muxa;
  generate for (b = 0; b < NIB; b = b + 1) begin : g_ma
    nib_muladd_mux m_a (.a({ra[7][b], ra[6][b], ra[5][b], ra[4][b], ra[3][b], ra[2][b], ra[1][b], ra[0][b]}),
                        .b(aoh), .c7(c7[b]), .o(muxa[b]));
  end endgenerate

  // port B + immediate: MUX8 per bit, private LUT k = use_b ? rs2 nibble k : immediate bit 4k+b (before fill)
  wire sg   = q[31];
  wire fU   = q[2] & q[4];                      // lui, auipc
  wire fJ   = q[3];                             // jal
  wire fSB  = q[5] & ~q[4] & ~q[2];             // store, branch
  wire fS   = fSB & ~q[6];
  wire fB   = q[6] & ~q[2];
  wire fBJ  = fB | fJ;
  wire [31:0] isrc;
  assign isrc[0]     = fS ? q[7] : (q[20] & ~fBJ);
  assign isrc[3:1]   = fSB ? q[10:8] : q[23:21];
  assign isrc[4]     = fSB ? q[11] : q[24];
  assign isrc[10:5]  = q[30:25];
  assign isrc[11]    = fJ ? q[20] : (fB ? q[7] : sg);
  assign isrc[31:12] = q[31:12];
  wire [2:0] bsel = {rc[2], rc[1], rc[0] ^ sMEM};   // MEM: store nibble order 1,0,3,2,..
  wire [3:0] muxb;
  generate for (b = 0; b < NIB; b = b + 1) begin : g_mb
    wire [7:0] li;
    for (t = 0; t < TILES; t = t + 1) begin : g_l
      (* keep *) LUT4 #(.INIT(L_BSEL)) l (.O(li[t]), .I0(rb[t][b]), .I1(isrc[NIB*t+b]), .I2(use_b), .I3(1'b0));
    end
    FABULOUS_MUX8 m_b (.I0(li[0]), .I1(li[1]), .I2(li[2]), .I3(li[3]), .I4(li[4]), .I5(li[5]), .I6(li[6]), .I7(li[7]),
                       .S0(bsel[0]), .S1(bsel[1]), .S2(bsel[2]), .O(muxb[b]));
  end endgenerate
  assign nib_out = muxb & {NIB{~rs2z}};
  // operand B fill: x0, MEM (load: opb = 0), immediate nibbles outside the encoded field (U: 0..2 = 0;
  // J: 5..7 = sign; I/S/B: 3..7 = sign)
  wire ge3 = rc[2] | (rc[1] & rc[0]);
  wire ge5 = rc[2] & (rc[1] | rc[0]);
  wire immfill = fU ? ~ge3 : (fJ ? ge5 : ge3);
  wire sgnB  = rb[TILES-1][NIB-1] & ~rs2z & f3[0] & ~f3[1];   // mulh: rs2 sign
  wire bfill = sMEM | mcp | (use_b ? rs2z | (sMC & rc[3]) : immfill);
  wire bfv   = use_b ? sMC & sgnB : ~fU & sg;

  // ---------------- S1 operand registers ----------------
  // opa fill (rc[3]): EX out-of-range read (shifts, rc >= 8); MEM load nibbles beyond the access size (rc starts
  // at 8 - 2 * bytes and counts the strobes)
  wire afill = sMC ? ~n[3] : rc[3];
  reg  sgn;
  wire fillv = sgn & ((sEX & sra) | (sMEM & ~f3[2]) | (sMC & (f3[0] ^ f3[1])));
  wire am1   = afill;                           // opa source: 0x RF/load (x = 1: PC nibble), 1x fill with x
  (* keep *) wire am0 = afill ? fillv : selpc;
  reg  [3:0] opa, prev, opb;
  wire [3:0] opa_d;
  generate for (b = 0; b < NIB; b = b + 1) begin : g_opa
    (* keep *) LUT4 #(.INIT(L_OPA)) l (.O(opa_d[b]), .I0(muxa[b]), .I1(pcn[b]), .I2(am0), .I3(am1));
  end endgenerate
  always @(posedge clk) begin
    opa  <= opa_d;
    prev <= opa & {NIB{~sMC}};                  // sMC: f_l A[7:4] = 0
    opb  <= (bfill ? {NIB{bfv}} : muxb) ^ {NIB{sub}};
  end
  // sign capture: SRA / mulh*: port A reads rs1 nibble 7 (asel = 7; also in other states, harmless: every use
  // follows a capture in its own state); load = high nibble of the top byte (lb: strobe 0, lh: strobe 2: rc = 6)
  wire sgn_cap = sMEM ? qshift & (rc == {1'b0, LD_SIGN_RC}) : (asel == SRA_SIGN_NIB);
  always @(posedge clk) if (sgn_cap) sgn <= muxa[3];

  // link (PC + 4) in S1, gated by jl; slt result bit rides on bit 0 when not linking.
  // Zmmul: bits 1 and 3 hold accumulator bits 1, 3 in sMC (free I2 input; acc_g = 0 outside sMC, jl = 0 in sMC)
  localparam ACC_W = 12;
  wire [ACC_W-1:0] acc_g;                       // accumulator D (gated by sMC)
  reg  [3:0] pcq;
  reg        pcc;
  reg        sltb;
  wire [NIB:0] pcy;
  wire [3:0] pcq_d;
  wire       lt;
  wire       slt_lt = op_slt & sEX & n8 & lt;
  LUT4_HA #(.INIT(L_CSTART), .I0MUX(1'b1)) pc_cs (.O(), .Co(pcy[0]), .I0(1'b0), .I1(pcc), .I2(pcc), .I3(1'b0), .Ci());
  generate for (b = 0; b < NIB; b = b + 1) begin : g_pq
    wire i2 = (b == 0) ? slt_lt : (b == 2) ? n0 : acc_g[b];
    LUT4_HA #(.INIT(b == 2 ? L_LINK : L_LINK0), .I0MUX(1'b1)) l (.O(pcq_d[b]), .Co(pcy[b+1]), .I0(1'b0), .I1(pcn[b]), .I2(i2), .I3(jl),
                                              .Ci(pcy[b]));
  end endgenerate
  wire pcc_d;
  LUT4_HA #(.INIT(L_CAND), .I0MUX(1'b1)) pc_co (.O(pcc_d), .Co(), .I0(1'b0), .I1(sEX), .I2(1'b0), .I3(1'b0), .Ci(pcy[NIB]));
  always @(posedge clk) begin
    pcq <= pcq_d;
    pcc <= pcc_d;
  end

  // ---------------- S2: adder, logic, funnels, write data ----------------
  reg        c, zf;
  wire [4:0] add   = {1'b0, opa} + {1'b0, opb} + {4'b0, c};    // carry in straight from an FF
  assign     sum   = add[3:0];
  wire       co    = add[4];
  (* keep *) wire [1:0] lcode = op_logic ? {f3[1], f3[1] & f3[0]} | {1'b0, ~f3[1]} : 2'b00;   // 01 xor, 10 or, 11 and
  wire [3:0] lgc;
  generate for (b = 0; b < NIB; b = b + 1) begin : g_lgc
    (* keep *) LUT4 #(.INIT(L_LGC)) l (.O(lgc[b]), .I0(opa[b]), .I1(opb[b]), .I2(lcode[0]), .I3(lcode[1]));
  end endgenerate
  // funnels: one-hot B loaded at decode (0 for non-shifts); right: Q = {opa, prev} << (4 - r) + logic result,
  // left: Q = {prev, opa} << r + link/slt (C enters at bits 7:4 while B = 0)
  reg  [4:1] shr_oh;
  reg  [3:0] shl_oh;
  wire [19:0] qr, ql;
  // multiply: B nibble gated to the sMC S2 steps; acc low nibble shares C[7:4] with the link/slt nibble (0 in sMC):
  // acc[1], acc[3] live in pcq[1], pcq[3]; acc[0], acc[2] are ORed in
  reg  [ACC_W-1:0] acc;                         // bits 1, 3 unused (pcq)
  wire [3:0] mb = opb & {NIB{mcs2}};
  wire [3:0] lc = {pcq[3], pcq[2] | acc[2], pcq[1], pcq[0] | acc[0]};
  MULADD #(.A_reg(0), .B_reg(0), .C_reg(0), .signExtension(0), .ACC(0), .ACCout(0)) f_r (
    .A0(prev[0]), .A1(prev[1]), .A2(prev[2]), .A3(prev[3]), .A4(opa[0]), .A5(opa[1]), .A6(opa[2]), .A7(opa[3]),
    .B0(1'b0), .B1(shr_oh[1]), .B2(shr_oh[2]), .B3(shr_oh[3]), .B4(shr_oh[4]), .B5(1'b0), .B6(1'b0), .B7(1'b0),
    .C0(1'b0), .C1(1'b0), .C2(1'b0), .C3(1'b0), .C4(lgc[0]), .C5(lgc[1]), .C6(lgc[2]), .C7(lgc[3]),
    .C8(1'b0), .C9(1'b0), .C10(1'b0), .C11(1'b0), .C12(1'b0), .C13(1'b0), .C14(1'b0), .C15(1'b0),
    .C16(1'b0), .C17(1'b0), .C18(1'b0), .C19(1'b0), .clr(1'b0),
    .Q0(qr[0]), .Q1(qr[1]), .Q2(qr[2]), .Q3(qr[3]), .Q4(qr[4]), .Q5(qr[5]), .Q6(qr[6]), .Q7(qr[7]),
    .Q8(qr[8]), .Q9(qr[9]), .Q10(qr[10]), .Q11(qr[11]), .Q12(qr[12]), .Q13(qr[13]), .Q14(qr[14]), .Q15(qr[15]),
    .Q16(qr[16]), .Q17(qr[17]), .Q18(qr[18]), .Q19(qr[19]));
  MULADD #(.A_reg(0), .B_reg(0), .C_reg(0), .signExtension(0), .ACC(0), .ACCout(0)) f_l (
    .A0(opa[0]), .A1(opa[1]), .A2(opa[2]), .A3(opa[3]), .A4(prev[0]), .A5(prev[1]), .A6(prev[2]), .A7(prev[3]),
    .B0(shl_oh[0]), .B1(shl_oh[1]), .B2(shl_oh[2]), .B3(shl_oh[3]), .B4(mb[0]), .B5(mb[1]), .B6(mb[2]), .B7(mb[3]),
    .C0(1'b0), .C1(1'b0), .C2(1'b0), .C3(1'b0), .C4(lc[0]), .C5(lc[1]), .C6(lc[2]), .C7(lc[3]),
    .C8(acc[4]), .C9(acc[5]), .C10(acc[6]), .C11(acc[7]), .C12(acc[8]), .C13(acc[9]), .C14(acc[10]), .C15(acc[11]),
    .C16(1'b0), .C17(1'b0), .C18(1'b0), .C19(1'b0), .clr(1'b0),
    .Q0(ql[0]), .Q1(ql[1]), .Q2(ql[2]), .Q3(ql[3]), .Q4(ql[4]), .Q5(ql[5]), .Q6(ql[6]), .Q7(ql[7]),
    .Q8(ql[8]), .Q9(ql[9]), .Q10(ql[10]), .Q11(ql[11]), .Q12(ql[12]), .Q13(ql[13]), .Q14(ql[14]), .Q15(ql[15]),
    .Q16(ql[16]), .Q17(ql[17]), .Q18(ql[18]), .Q19(ql[19]));
  (* keep *) wire arith_k = arith & ~mcs2;
  generate for (b = 0; b < NIB; b = b + 1) begin : g_wd
    (* keep *) LUT4 #(.INIT(L_WD)) l (.O(wd[b]), .I0(sum[b]), .I1(arith_k), .I2(qr[NIB+b]), .I3(ql[NIB+b]));
  end endgenerate

  // accumulator: column sum = Q[15:4] (Q[19:16] = 0: sum < 4096); column end: result nibble Q[7:4], carry Q[15:8]
  wire [ACC_W-1:0] acc_d = ce2 ? {4'b0, ql[15:8]} : ql[15:4];
  assign acc_g = acc_d & {ACC_W{sMC}};
  always @(posedge clk) acc <= acc_g;

  // compare (zf preset in the step before nibble 0)
  wire eq  = zf & (sum == 4'b0);
  wire ltu = ~co;
  wire lts = (opa[3] ^ ~opb[3]) ? opa[3] : ~co;
  assign lt = (is_br ? f3[1] : f3[0]) ? ltu : lts;
  wire taken = f3[2] ? (lt ^ f3[0]) : (eq ^ f3[0]);
  reg  tk;                                      // branch decision of n8, used at n9
  always @(posedge clk) begin
    c  <= n0 ? sub : (sEX & co);                // n0: S1 reads nibble 0 -> carry in of its S2 step
    zf <= n0 | eq;
    tk <= taken;
  end

  // ---------------- control ----------------
  // ALU/jumps end at n8, slt at n9 (result bit), branch pass 1 decides at n9 (registered tk): taken -> pass 2,
  // not taken -> pcr + 1 at n9, end at n10
  wire to_mem  = sEX & n8 & ldst;
  wire mack    = sMEM & ack;
  wire to_p2   = sEX & n9 & brp1 & tk;
  // done_ex registered one clk early (timing: done -> I$ req -> SRAM CEN was the longest path, at the untimed SRAM
  // border). In sEX n steps +1 per clk, IR and pass2 are static, sEX starts at n 0/15: done at n8/n9/n10 = these
  // conditions at n7/n8/n9 (n9: not slt = done now, not to_p2). Same cycle as the comb form (sim check below).
  reg  done_ex;
  wire done_ex_nx = sEX & ((n7 & ~ldst & ~op_slt & ~brp1) | (n8 & op_slt) | (n9 & ~op_slt & ~(brp1 & tk)));
  always @(posedge clk) done_ex <= ~rst & done_ex_nx;
`ifndef SYNTHESIS
  wire done_ex_ref = sEX & ((n8 & ~ldst & ~op_slt & ~brp1) | (n9 & op_slt) | n10);
  always @(posedge clk) if (!rst && done_ex !== done_ex_ref) begin
    $display("DONE_EX MISMATCH at %0t: reg %b comb %b n %0d", $time, done_ex, done_ex_ref, n);
    $fatal(1);
  end
`endif
  wire short_ld = is_ld & ~f3[1] & ~psel;      // lb(u)/lh(u) from flash/PSRAM: short data phase, then sFIL
  assign done  = done_ex | (mack & ~short_ld) | sFIL;
  // inc in 2 LUT levels from the n FFs (timing: inc -> pcr FF enable): n7k/n9k compares, ak/bk static + sEX/tk
  (* keep *) wire n7k = n7;
  (* keep *) wire n9k = n9;
  (* keep *) wire ak  = sEX & ~jl & ~is_br;
  (* keep *) wire bk  = sEX & brp1 & ~tk;
  assign inc   = (n7k & ak) | (n9k & bk);
  assign pc_sh = jwv & (wk < NSH);

  // n: loadable counter (15 for shifts / 0) on LUT4_HA
  // sMC: column end ce1 (n = 15, rc = j): n wraps to 0, rc -> j + 1; bubble (ce2): n = ~(j + 1) = ~rc, rc = 0.
  // Last column end (mc_end): rc = 0, n wraps to 0 = start of the copy pass.
  wire       ce1   = sMC & (n == 4'hF);
  wire       mc_end = ce1 & (rc[2:0] == 3'd7) & (rc[3] | ~mulh);
  wire       bub   = sMC & ce2;
  wire       n_ld  = sF | to_p2 | to_mem | bub;
  wire       nv0   = sF & (op_shift | is_mul);
  wire       mcn   = sMC & ~mc_end;
  wire [3:0] n_v   = {NIB{nv0}} | ({NIB{bub}} & ~rc);
  wire       n_inc = sEX | sMC | (sMEM & qshift);
  wire [4:0] ny;
  wire [3:0] n_d;
  LUT4_HA #(.INIT(L_CSTART), .I0MUX(1'b1)) n_cs (.O(), .Co(ny[0]), .I0(1'b0), .I1(n_inc), .I2(n_inc), .I3(1'b0), .Ci());
  // rc: loaded at decode with the shift nibble offset shamt[4:2] (MUX8 reads rs2/imm nibble 0 then: rc = 0)
  wire       rc_ld  = (sF & ir_ok) | to_mem;
  wire       sh4    = is_op ? rb[1][0] : q[24];
  // decode: shift nibble offset; MEM start: loads 8 - 2 * bytes (fill flag rc[3] after the data), stores 0
  wire [3:0] rc_v   = sF ? {1'b0, op_shift & sh4, op_shift & muxb[3], op_shift & muxb[2]}
                         : {1'b0, is_ld & ~f3[1], is_ld & ~f3[1] & ~f3[0], 1'b0};
  wire       rc_clr = rst | done | to_p2 | mc_end | bub;
  wire [3:0] rc_d;
  wire [4:0] ry;
  LUT4_HA #(.INIT(L_CSTART), .I0MUX(1'b1)) r_cs (.O(), .Co(ry[0]), .I0(1'b0), .I1(n_inc), .I2(n_inc), .I3(1'b0), .Ci());
  generate for (b = 0; b < NIB; b = b + 1) begin : g_cnt
    LUT4_HA #(.INIT(L_CNT), .I0MUX(1'b1)) ln (.O(n_d[b]), .Co(ny[b+1]), .I0(1'b0), .I1(n[b]), .I2(n_ld), .I3(n_v[b]),
                                             .Ci(ny[b]));
    LUT4_HA #(.INIT(L_CNT), .I0MUX(1'b1)) lr (.O(rc_d[b]), .Co(ry[b+1]), .I0(1'b0), .I1(rc[b]), .I2(rc_ld), .I3(rc_v[b]),
                                             .Ci(ry[b]));
  end endgenerate
  always @(posedge clk) begin
    n  <= n_d;
    if (rc_clr) rc <= 4'd0; else rc <= rc_d;
  end

  // shift one-hots (B of the funnels), loaded in F: r = shamt[1:0] = MUX8 bits 1:0 (nibble 0 of rs2/imm)
  always @(posedge clk) if (sF) begin
    shl_oh <= {NIB{sll}} & (4'b0001 << muxb[1:0]);
    shr_oh <= {NIB{shr}} & (4'b1000 >> muxb[1:0]);
  end

  // S2 bookkeeping
  always @(posedge clk) begin
    dbg_retire <= done;
    wk     <= sMC ? rc[2:0] : n[2:0] ^ {sll, sll, sll | sMEM};
    wpass  <= (sEX & in_rng) | (ce1 & (rc[3] | ~mulh));   // EA / jump target, mul result nibble j -> T[j]
    mcs2   <= sMC & ~ce2;
    ce2    <= ce1;
    wvalid <= ~rst & ((sEX & ((in_rng & wr_rd) | (n8 & op_slt))) | (sMEM & is_ld & qshift));
    jwv    <= ~rst & sEX & in_rng & jpass;
  end

  // data access region from EA nibble 7 (S2 writing nibble 7); mem_ram is 0 during line fills
  wire cap7 = wpass & (wk == TOP_NIB);
  always @(posedge clk) begin
    if (rst) mem_ram <= 1'b0;
    else if (cap7 & ldst) mem_ram <= sum[0];
    else if (mack) mem_ram <= 1'b0;
    if (cap7) begin psel <= |sum[3:1]; psel_gpo <= sum[1]; psel_spi <= sum[2]; psel_pal <= sum[3]; end
  end
  assign dreq  = sMEM;
  assign dwr   = sMEM & is_st;
  assign dper  = sMEM & psel;
  assign dsize = f3[1:0];

  always @(posedge clk) begin
    if (rst) begin
      sF <= 1'b1; sEX <= 1'b0; sMEM <= 1'b0; pass2 <= 1'b0; sFIL <= 1'b0; sMC <= 1'b0;
    end else begin
      sF    <= done | (sF & ~ir_ok);
      sEX   <= (sF & ir_ok & ~is_mul) | (sMC & mc_end) | (sEX & ~done_ex & ~to_mem);
      sMC   <= (sF & ir_ok & is_mul) | mcn;
      sMEM  <= to_mem | (sMEM & ~ack);
      pass2 <= to_p2 | (pass2 & ~done);
      sFIL  <= mack & short_ld;
    end
  end
endmodule
