`timescale 1ns/1ps
// Taped-out HeiChips FazyRV wrapper + QSPI flash/PSRAM models on its pins + a CCX unit model on its pins.
module ccx_unit_tb;
  localparam int CHUNKS = 8;
  localparam int CHUNK = 4;
  localparam int FRACBITS = 16;
  localparam longint TIMEOUT_CLK = 20_000_000;
  logic clk = 0, rst_n = 0;
  always #20 clk = ~clk;
  wire [7:0] uo_out, uio_out, uio_oe;
  logic [7:0] ui_in;
  wire  [7:0] uio_in;
  heichips25_fazyrv_exotiny dut (.ui_in, .uo_out, .uio_in, .uio_out, .uio_oe, .ena(1'b1), .clk, .rst_n);

  // QSPI pins as mapped by the wrapper
  wire cs_rom_n = uio_out[0], cs_ram_n = uio_out[6], sck = uio_out[3];
  wire [3:0] sdo = {uio_out[5], uio_out[4], uio_out[2], uio_out[1]};
  wire [3:0] sdoen = {uio_oe[4], uio_oe[3], uio_oe[2], uio_oe[1]};
  wire [3:0] sdio;
  for (genvar i = 0; i < 4; i++) assign sdio[i] = sdoen[i] ? sdo[i] : 1'bz;
  spiflash flash (.csb(cs_rom_n), .clk(sck), .io0(sdio[0]), .io1(sdio[1]), .io2(sdio[2]), .io3(sdio[3]));
  qspi_psram #(.DEPTH(1024*1024)) psram (.sck_i(sck), .cs_in(cs_ram_n), .io0_io(sdio[0]), .io1_io(sdio[1]),
                                         .io2_io(sdio[2]), .io3_io(sdio[3]));

  // CCX pins as mapped by the wrapper
  wire [3:0] rs_a = uo_out[3:0], rs_b = uo_out[7:4];
  wire req = uio_oe[5], sel = uio_oe[0];
  wire [3:0] res;
  wire resp;
  assign uio_in = {3'b000, resp, sdio};
  always_comb ui_in = {4'b0000, res};
  int nccx = 0;
  always @(posedge clk) if (resp) nccx++;

  ccx_mul i_mul (.clk, .rst(!rst_n), .req, .sel, .rs_a, .rs_b, .res, .resp);

  logic dstb_q; longint cyc = 0, t_a = 0, t_b = 0;
  string out = "";
  byte c;
  always @(posedge clk) begin
    cyc++;
    dstb_q <= dut.i_exotiny.wb_cpu_dmem_stb;
    if (dut.i_exotiny.sel_regs && dut.i_exotiny.wb_regs_adr[4:0] == 'hC && !dstb_q && dut.i_exotiny.wb_cpu_dmem_stb) begin
      c = dut.i_exotiny.wb_cpu_dmem_wdat[7:0];
      out = {out, string'(c)};
      if (c == "A") t_a = cyc;
      if (c == "B") t_b = cyc;
      if (out.len() >= 4 && out.substr(out.len() - 4, out.len() - 1) == "DONE") begin
        $display("out=%s ccx_calls=%0d bench=%0d clk/fixmul-loop-iter", out, nccx, (t_b - t_a) / 64);
        $finish;
      end
    end
    if (cyc > TIMEOUT_CLK) begin $display("TIMEOUT out=%s ccx_calls=%0d", out, nccx); $finish; end
  end
  // CCX instruction cost: cycles from its fetch ack to the next fetch ack, per funct3 (min/max over all calls)
  localparam logic [6:0] OP_CCX = 7'h5B;
  longint ccx_t0 = 0, cmin[2] = '{1 << 30, 1 << 30}, cmax[2] = '{0, 0};
  int ccx_f3 = -1;
  always @(posedge clk) if (dut.i_exotiny.wb_cpu_imem_ack) begin
    if (ccx_f3 >= 0) begin
      if (cyc - ccx_t0 < cmin[ccx_f3]) cmin[ccx_f3] = cyc - ccx_t0;
      if (cyc - ccx_t0 > cmax[ccx_f3]) cmax[ccx_f3] = cyc - ccx_t0;
    end
    ccx_f3 = (dut.i_exotiny.wb_cpu_imem_rdat[6:0] == OP_CCX) ? dut.i_exotiny.wb_cpu_imem_rdat[12] : -1;
    ccx_t0 = cyc;
  end
  final $display("ccx cost fetch-to-fetch: MUL %0d..%0d clk, FIXMUL %0d..%0d clk", cmin[0], cmax[0], cmin[1], cmax[1]);
  initial begin repeat (100) @(posedge clk); rst_n = 1; end
endmodule
