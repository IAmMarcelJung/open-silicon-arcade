// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// flash_loader_dec_top against small SPI / QPI flash and PSRAM models: JEDEC ID, write enable + page program + read
// back, and the QPI exit: qpi_exit high = QPI framing (SD3 = SD1 = MOSI, SD2 = SD0 = 1: nibble Fh / 5h); strict models
// take a QPI command only from a frame of exactly 2 SCK. ram_sel moves the CS to the PSRAM: its read ID, its QPI exit
// F5h; the flash CS stays high meanwhile and vice versa.
`timescale 1ns/1ps
`default_nettype none
module IO_1_bidirectional_frame_config_pass (inout wire PAD, input wire T);   // unused pads only
  assign PAD = T ? 1'bz : 1'b0;
endmodule

module spi_flash (input wire cs_n, sck, inout wire [3:0] sd);
  localparam [23:0] ID = 24'hEF7018;
  reg [7:0] mem [0:255], cmd, sh; reg [23:0] addr; reg wel = 0, qpi = 0, so = 0, oe = 0; integer n, i;
  initial for (i = 0; i < 256; i = i + 1) mem[i] = 8'hFF;
  assign sd[1] = (oe && !cs_n && !qpi) ? so : 1'bz;
  always @(negedge cs_n) begin n = 0; oe = 0; cmd = 0; end
  always @(posedge sck) if (!cs_n) begin
    if (qpi) begin
      cmd = {cmd[3:0], sd}; n = n + 1;
    end else begin
      sh = {sh[6:0], sd[0]}; n = n + 1;
      if (n == 8) cmd = sh;
      if (n <= 32) addr = {addr[22:0], sd[0]};
      if (cmd == 8'h02 && n > 32 && n % 8 == 0 && wel) mem[(addr[7:0] + n / 8 - 5) & 255] = mem[(addr[7:0] + n / 8 - 5) & 255] & sh;
    end
  end
  always @(negedge sck) if (!cs_n && !qpi) begin
    if (cmd == 8'h9F && n >= 8) begin oe = 1; so = ID[23 - ((n - 8) % 24)]; end
    if (cmd == 8'h03 && n >= 32) begin oe = 1; so = mem[(addr[7:0] + (n - 32) / 8) & 255][7 - (n % 8)]; end
  end
  always @(posedge cs_n) if (qpi) begin
    if (n == 2 && cmd === 8'hFF) qpi = 0;
  end else begin
    if (n == 8 && cmd == 8'h06) wel = 1;
    if (cmd == 8'h02 && n > 32) wel = 0;
    if (n == 8 && cmd == 8'h38) qpi = 1;
  end
endmodule

// APS6404L read ID: 9Fh, 3 address bytes, MF ID, KGD; QPI enable 35h (SPI), QPI exit F5h (QPI only)
module spi_psram (input wire cs_n, sck, inout wire [3:0] sd);
  localparam [15:0] ID = 16'h0D5D;
  reg [7:0] cmd, sh; reg so = 0, oe = 0, qpi = 0; integer n;
  assign sd[1] = (oe && !cs_n && !qpi) ? so : 1'bz;
  always @(negedge cs_n) begin n = 0; oe = 0; cmd = 0; end
  always @(posedge sck) if (!cs_n) begin
    if (qpi) cmd = {cmd[3:0], sd}; else begin sh = {sh[6:0], sd[0]}; if (n == 7) cmd = sh; end
    n = n + 1;
  end
  always @(negedge sck) if (!cs_n && !qpi && cmd == 8'h9F && n >= 32 && n < 48) begin oe = 1; so = ID[15 - (n - 32)]; end
  always @(posedge cs_n) if (qpi) begin if (n == 2 && cmd === 8'hF5) qpi = 0; end
                         else if (n == 8 && cmd == 8'h35) qpi = 1;
endmodule

module tb;
  localparam HALF = 250;                       // 2 MHz
  localparam CMD_JEDEC = 8'h9F, CMD_WREN = 8'h06, CMD_PP = 8'h02, CMD_READ = 8'h03, CMD_QPI = 8'h38, CMD_FF = 8'hFF;
  localparam [7:0] A = 8'h40;
  localparam N_NC = 35;
  reg sck = 0, mosi = 0, cs_n = 1, qx = 0, rs = 0; wire miso, f_sck, f_cs, ram; wire [3:0] sd; wire [N_NC-1:0] nc;
  pulldown (sd[1]);                            // a released SD1 reads 0
  flash_loader_dec_top dut (.gp_sck(sck), .gp_mosi(mosi), .gp_miso(miso), .gp_cs_n(cs_n), .qpi_exit(qx), .ram_sel(rs),
    .qspi_sck(f_sck), .qspi_sd0(sd[0]), .qspi_sd1(sd[1]), .qspi_sd2(sd[2]), .qspi_sd3(sd[3]), .qspi_cs_rom_n(f_cs),
    .qspi_cs_ram_n(ram), .nc(nc));
  spi_flash fl (.cs_n(f_cs), .sck(f_sck), .sd(sd));
  spi_psram ps (.cs_n(ram), .sck(f_sck), .sd(sd));
  integer wrong_cs = 0;                        // a CS low that ram_sel did not pick
  always @(negedge f_cs) if (rs) wrong_cs = wrong_cs + 1;
  always @(negedge ram) if (!rs) wrong_cs = wrong_cs + 1;
  reg [7:0] r; integer errs = 0, i;
  task xfer(input [7:0] o); integer k; begin
    for (k = 7; k >= 0; k = k - 1) begin mosi = o[k]; #HALF sck = 1; r = {r[6:0], miso}; #HALF sck = 0; end end endtask
  task check(input [7:0] got, want); if (got !== want) begin errs = errs + 1; $display("FAIL got %h want %h", got, want); end endtask
  task sel(input v); begin #HALF cs_n = !v; #HALF; end endtask
  task one(input [7:0] c); begin sel(1); xfer(c); sel(0); end endtask
  task quad(input [7:0] o); integer k; begin   // one byte in QPI framing (qpi_exit high): nibble Fh = MOSI 1, 5h = 0
    for (k = 1; k >= 0; k = k - 1) begin
      mosi = (o[k * 4 +: 4] == 4'hF); #HALF sck = 1;
      if (sd !== o[k * 4 +: 4]) begin errs = errs + 1; $display("FAIL QPI nibble %h want %h", sd, o[k * 4 +: 4]); end
      #HALF sck = 0;
    end end endtask
  task qone(input [7:0] c); begin qx = 1; sel(1); quad(c); sel(0); qx = 0; end endtask
  task id; begin sel(1); xfer(CMD_JEDEC); xfer(0); check(r, 8'hEF); xfer(0); check(r, 8'h70); xfer(0); check(r, 8'h18); sel(0); end endtask
  initial begin
    #HALF; if (ram !== 1 || sd[2] !== 1 || sd[3] !== 1) begin errs = errs + 1; $display("FAIL static pins"); end
    if (nc !== {N_NC{1'bz}}) begin errs = errs + 1; $display("FAIL unused pads driven"); end
    id;
    one(CMD_WREN);
    sel(1); xfer(CMD_PP); xfer(0); xfer(0); xfer(A); xfer(8'h5A); xfer(8'hC3); sel(0);
    sel(1); xfer(CMD_READ); xfer(0); xfer(0); xfer(A); xfer(0); check(r, 8'h5A); xfer(0); check(r, 8'hC3); xfer(0); check(r, 8'hFF); sel(0);
    one(CMD_QPI); if (!fl.qpi) begin errs = errs + 1; $display("FAIL model not in QPI"); end
    one(CMD_FF);
    if (!fl.qpi) begin errs = errs + 1; $display("FAIL left QPI in SPI framing"); end
    qx = 1; sel(1); quad(CMD_FF); quad(CMD_FF); quad(CMD_FF); quad(CMD_FF); sel(0); qx = 0;   // continuous-read reset
    if (!fl.qpi) begin errs = errs + 1; $display("FAIL strict model took an 8-SCK FFh"); end
    qone(CMD_FF);
    if (fl.qpi) begin errs = errs + 1; $display("FAIL still in QPI"); end
    #HALF if (sd[3:2] !== 2'b11) begin errs = errs + 1; $display("FAIL WP# / HOLD# not high after the exit"); end
    id;
    rs = 1; #HALF if (ram !== 1 || f_cs !== 1) begin errs = errs + 1; $display("FAIL CS low while idle"); end
    sel(1); xfer(8'h9F); xfer(0); xfer(0); xfer(0); xfer(0); check(r, 8'h0D); xfer(0); check(r, 8'h5D); sel(0);
    one(8'h35); if (!ps.qpi) begin errs = errs + 1; $display("FAIL PSRAM model not in QPI"); end
    qone(CMD_FF); if (!ps.qpi) begin errs = errs + 1; $display("FAIL PSRAM left QPI on FFh"); end
    qone(8'hF5); if (ps.qpi) begin errs = errs + 1; $display("FAIL PSRAM still in QPI"); end
    sel(1); xfer(8'h9F); xfer(0); xfer(0); xfer(0); xfer(0); check(r, 8'h0D); xfer(0); check(r, 8'h5D); sel(0);
    rs = 0; id;
    if (wrong_cs) begin errs = errs + 1; $display("FAIL %0d CS lows on the chip not selected", wrong_cs); end
    if (errs) $display("TB FAILED (%0d)", errs); else $display("TB PASS");
    $finish;
  end
endmodule
