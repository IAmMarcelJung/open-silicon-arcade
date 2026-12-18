// gf180 lean SoC peripherals: reset sync, gpo, LCD SPI byte TX, button status.
// The memory/QSPI sequencer (nb_seq) decodes the bus, assembles the write byte and drives pw_* ;
// it must hold a periph write (no pw_stb, no ack) while spi_busy = 1.
// gpo byte: bit0 = lcd_dc, bit1 = dbg_sel (= lcd_cs_n; 1: LCD deselected, RP2040 captures the SPI bytes).
`default_nettype none
module gf_periph #(
  // 1: SPI TX inline (LC-bound designs, -4 LC); 0: spi_tx8 submodule (routed better with a SERV core: 6/12 vs 3/12 seeds).
  // Same logic; only ABC/P&R results differ.
  parameter [0:0] SPI_INLINE = 1'b1,
  // 1: LCD palette port (last GF_SRAM): pixel write = 8-bit index -> 16-bit RGB565 on the LCD SPI. 0: no palette.
  parameter [0:0] PAL        = 1'b0
) (
  input  wire       clk,
  input  wire       rst_n,      // pin (RP2040), synchronised here
  output wire       rst,        // active high, to core + sequencer
  input  wire [3:0] btn,
  output wire [3:0] status,     // periph read nibble
  input  wire       pw_stb,     // 1 clk: periph write takes effect
  input  wire       pw_gpo,     // write targets gpo (adr[29])
  input  wire       pw_spi,     // write targets the LCD SPI (adr[30])
  input  wire       pw_pal,     // PAL: write targets the palette port (adr[31]); +pw_gpo = palette data byte
  input  wire [7:0] pw_dat,
  output wire       spi_busy,
  output wire       lcd_sck,
  output wire       lcd_sdo,
  output wire       lcd_dc,
  output wire       lcd_cs_n
);
  localparam RST_SYNC = 2;     // reset synchroniser depth
  localparam GPO_BITS = 2;     // {dbg_sel = lcd_cs_n, lcd_dc}
  localparam GPO_DC   = 0;
  localparam GPO_DBG  = 1;

  reg [RST_SYNC-1:0] rst_sync;
  always @(posedge clk) rst_sync <= {rst_sync[RST_SYNC-2:0], rst_n};
  assign rst = ~rst_sync[RST_SYNC-1];

  assign status = btn;

  wire wr_gpo = pw_stb & pw_gpo & ~(PAL & pw_pal);
  reg [GPO_BITS-1:0] gpo;
  always @(posedge clk)
    if (rst) gpo <= '0;
    else if (wr_gpo) gpo <= pw_dat[GPO_BITS-1:0];
  assign lcd_dc   = gpo[GPO_DC];
  assign lcd_cs_n = gpo[GPO_DBG];

`ifdef GF_SPI_INLINE
  localparam [0:0] SPI_SEL = `GF_SPI_INLINE;   // sim override (regress.sh runs both)
`else
  localparam [0:0] SPI_SEL = SPI_INLINE;
`endif
  generate if (PAL) begin : g_pal
    // LCD SPI TX (mode 0, MSB first, SCK = clk/2) with a 256 x RGB565 palette in one GF_SRAM.
    // raw byte (pw_spi): 8 bits. pixel (pw_pal): pal[pw_dat] hi byte, then lo byte, 16 bits back to back.
    // set address (pw_pal + pw_gpo + pw_spi): pa <= {pw_dat, 0}. palette data (pw_pal + pw_gpo): byte written at pa,
    // pa[0] toggles; entry k = bytes {k,0} (hi), {k,1} (lo). fw per entry: set address k, hi, lo.
    // pa is also the pixel address (a pixel leaves pa = {index, 1}). Caller never strobes while spi_busy.
    // Pixel: strobe -> rd_hi (SRAM reads {index,0}, pa+1) -> ld_hi (sh <= hi, SRAM reads {index,1}, q holds lo)
    // -> 16 half-bits -> ld_lo (sh <= q) -> 16 half-bits. spi_busy = direct FF.
    localparam PAL_AW = 9;                 // GF_SRAM 512 x 8
    localparam [4:0] HALF_BITS = 5'd16;    // 8 bits x 2 SCK phases
    localparam [4:0] LAST_HALF = 5'd1;
    wire raw  = pw_stb & pw_spi & ~pw_pal;
    wire pix  = pw_stb & pw_pal & ~pw_gpo;
    wire pdat = pw_stb & pw_pal & pw_gpo & ~pw_spi;
    wire padr = pw_stb & pw_pal & pw_gpo & pw_spi;   // set palette address: pa <= {pw_dat, 0}
    reg  [PAL_AW-1:0] pa;
    reg  [4:0] cnt;
    reg  [7:0] sh;
    reg        rd_hi, ld_hi, lo_pend, busy;
    wire [7:0] q;
    wire last  = cnt == LAST_HALF;
    wire ld_lo = last & lo_pend;
    wire ld_q  = ld_hi | ld_lo;
    assign spi_busy = busy;
    assign lcd_sck  = cnt[0];             // high on odd counts: LCD samples sh[7]
    assign lcd_sdo  = sh[7];
    always @(posedge clk) begin
      rd_hi <= pix;
      ld_hi <= rd_hi;
      if (pix | padr)        pa <= {pw_dat, 1'b0};
      else if (pdat | rd_hi) pa[0] <= ~pa[0];
      if (rst)        lo_pend <= 1'b0;
      else if (pix)   lo_pend <= 1'b1;
      else if (ld_lo) lo_pend <= 1'b0;
      if (rst)                     busy <= 1'b0;
      else if (raw | pix)          busy <= 1'b1;
      else if (last & ~lo_pend)    busy <= 1'b0;
      if (rst)              cnt <= 5'd0;
      else if (raw | ld_q)  cnt <= HALF_BITS;
      else if (|cnt)        cnt <= cnt - 5'd1;
      if (raw)              sh <= pw_dat;
      else if (ld_q)        sh <= q;
      else if (cnt[0])      sh <= {sh[6:0], 1'b0};
    end
    GF_SRAM_512x8 i_pal (
      .A0(pa[0]), .A1(pa[1]), .A2(pa[2]), .A3(pa[3]), .A4(pa[4]), .A5(pa[5]), .A6(pa[6]), .A7(pa[7]), .A8(pa[8]),
      .WEN0(1'b0), .WEN1(1'b0), .WEN2(1'b0), .WEN3(1'b0), .WEN4(1'b0), .WEN5(1'b0), .WEN6(1'b0), .WEN7(1'b0),
      .D0(pw_dat[0]), .D1(pw_dat[1]), .D2(pw_dat[2]), .D3(pw_dat[3]),
      .D4(pw_dat[4]), .D5(pw_dat[5]), .D6(pw_dat[6]), .D7(pw_dat[7]),
      .GWEN(~pdat), .CEN(~(pdat | rd_hi | ld_hi)),
      .Q0(q[0]), .Q1(q[1]), .Q2(q[2]), .Q3(q[3]), .Q4(q[4]), .Q5(q[5]), .Q6(q[6]), .Q7(q[7]));
  end else if (SPI_SEL) begin : g_spi_inl
    // LCD SPI TX, mode 0, MSB first, SCK = clk/2, 1 byte per write; a write while busy is dropped (caller holds it).
    localparam [4:0] HALF_BITS = 5'd16;   // 8 bits x 2 SCK phases
    reg [4:0] cnt;
    reg [7:0] sh;
    assign spi_busy = |cnt;
    assign lcd_sck  = cnt[0];             // high on odd counts: LCD samples sh[7]
    assign lcd_sdo  = sh[7];
    always @(posedge clk) begin
      if (rst) cnt <= 5'd0;
      else if (!spi_busy) begin
        if (pw_stb & pw_spi) begin
          cnt <= HALF_BITS;
          sh  <= pw_dat;
        end
      end else begin
        cnt <= cnt - 5'd1;
        if (cnt[0]) sh <= {sh[6:0], 1'b0};
      end
    end
  end else begin : g_spi_mod
    spi_tx8 i_spi (.clk(clk), .rst(rst), .we(pw_stb & pw_spi), .dat(pw_dat),
                   .busy(spi_busy), .sck(lcd_sck), .sdo(lcd_sdo));
  end endgenerate
endmodule

// LCD SPI TX as a submodule (SPI_INLINE=0); same logic as g_spi_inl.
module spi_tx8 (
  input  wire       clk,
  input  wire       rst,
  input  wire       we,
  input  wire [7:0] dat,
  output wire       busy,
  output wire       sck,
  output wire       sdo
);
  localparam [4:0] HALF_BITS = 5'd16;   // 8 bits x 2 SCK phases
  reg [4:0] cnt;
  reg [7:0] sh;
  assign busy = |cnt;
  assign sck  = cnt[0];                 // high on odd counts: LCD samples sh[7]
  assign sdo  = sh[7];
  always @(posedge clk) begin
    if (rst) cnt <= 5'd0;
    else if (!busy) begin
      if (we) begin
        cnt <= HALF_BITS;
        sh  <= dat;
      end
    end else begin
      cnt <= cnt - 5'd1;
      if (cnt[0]) sh <= {sh[6:0], 1'b0};
    end
  end
endmodule
