// SPDX-FileCopyrightText: 2026 Marcel Jung
// SPDX-License-Identifier: Apache-2.0
// tb_cfg: chip config path (fabric_spi_receiver + fabric_config, RTL from the chip repo) fed like the Pico does it:
// SPI mode 1, MSB first, one CS-low transfer per packet. After each transfer: wait for busy low, dump every config
// latch (+OUT, one line per transfer: "snap <k> <busy clk> <configured>" then the latch words in stream order).
// Inputs: +BYTES=<hex, one byte per line> +LENS=<hex, bytes per transfer, 0 = end>.
`timescale 1ns/1ps
`default_nettype none
module tb_cfg;
  localparam NCOLS = 9, NFRAMES = 20, NROWS = 14, ROW_BITS = 32;
  localparam CLK_NS = 100;          // 10 MHz chip clock
  localparam SCK_HALF = 5;          // clk per SCK half period (1 MHz SPI)
  localparam CS_GAP = 50;           // clk with CS high between transfers
  localparam BUSY_TIMEOUT = 100000;
  localparam MAX_BYTES = 1 << 16, MAX_XFER = 64;
  localparam NLAT = NCOLS * NFRAMES * NROWS;

  reg clk = 0, rst_n = 0, sclk = 0, cs_n = 1, mosi = 0;
  always #(CLK_NS / 2) clk = ~clk;
  wire [31:0] data;
  wire valid, busy, configured, miso;
  wire [ROW_BITS*NROWS-1:0] fdata;
  wire [NFRAMES*NCOLS-1:0] fstrobe;
  fabric_spi_receiver rx (.clk_i(clk), .rst_ni(rst_n), .bitstream_data_o(data), .bitstream_valid_o(valid),
                          .enable_i(1'b1), .sclk_i(sclk), .cs_ni(cs_n), .mosi_i(mosi), .miso_o(miso));
  fabric_config #(.FrameBitsPerRow(ROW_BITS), .MaxFramesPerCol(NFRAMES), .NumColumns(NCOLS), .NumRows(NROWS)) cfg (
    .clk_i(clk), .rst_ni(rst_n), .bitstream_valid_i(valid), .bitstream_data_i(data), .busy_o(busy),
    .configured_o(configured), .FrameData_o(fdata), .FrameStrobe_o(fstrobe));

  // config latches: transparent while their frame strobe is high; index (col, frame, stream row)
  reg [ROW_BITS-1:0] lat [0:NLAT-1];
  integer c, f, r;
  always @(posedge clk)
    for (c = 0; c < NCOLS; c = c + 1)
      for (f = 0; f < NFRAMES; f = f + 1)
        if (fstrobe[c * NFRAMES + f])
          for (r = 0; r < NROWS; r = r + 1)
            lat[(c * NFRAMES + f) * NROWS + r] <= fdata[ROW_BITS * (NROWS - 1 - r) +: ROW_BITS];

  integer busy_clks = 0;
  always @(posedge clk) if (busy) busy_clks <= busy_clks + 1;

  reg [7:0] bytes [0:MAX_BYTES-1];
  reg [15:0] lens [0:MAX_XFER-1];
  reg [1023:0] fb, fl, fo;
  integer fd, k, n, pos, i, b, t;
  initial begin
    if (!$value$plusargs("BYTES=%s", fb) || !$value$plusargs("LENS=%s", fl) || !$value$plusargs("OUT=%s", fo)) begin
      $display("need +BYTES +LENS +OUT");
      $finish;
    end
    $readmemh(fb, bytes);
    $readmemh(fl, lens);
    for (i = 0; i < NLAT; i = i + 1) lat[i] = 0;
    fd = $fopen(fo, "w");
    repeat (4) @(posedge clk);
    rst_n = 1;
    repeat (4) @(posedge clk);
    pos = 0;
    for (k = 0; lens[k] != 0; k = k + 1) begin
      busy_clks = 0;
      cs_n = 0;
      repeat (SCK_HALF) @(posedge clk);
      for (n = 0; n < lens[k]; n = n + 1) begin
        for (b = 7; b >= 0; b = b - 1) begin
          sclk = 1; mosi = bytes[pos][b];      // mode 1: shift out on the rising edge
          repeat (SCK_HALF) @(posedge clk);
          sclk = 0;                            // sampled on the falling edge
          repeat (SCK_HALF) @(posedge clk);
        end
        pos = pos + 1;
      end
      cs_n = 1;
      repeat (CS_GAP) @(posedge clk);
      for (t = 0; busy && t < BUSY_TIMEOUT; t = t + 1) @(posedge clk);
      $fdisplay(fd, "snap %0d %0d %0d %0d", k, busy_clks, configured, busy);
      for (i = 0; i < NLAT; i = i + 1) $fdisplay(fd, "%08x", lat[i]);
    end
    $fclose(fd);
    $finish;
  end
endmodule
