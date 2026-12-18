// M4: CCX multiply unit + tic counter on top of the M2 routing for Doom on FazyRV ExoTiny (HeiChips 2025).
// Derived from user_designs/designs/classic/fazyrv_ccx_cinsn_and_or (tapeout-march-2026).
// QSPI bus on the south row next to the macro (X0Y9), LCD SPI north, CCX + GPI unconnected (M4).

`default_nettype none

module doom_m4 #(
  parameter int CLK_HZ = 50_000_000
) (
  input  wire       clk_i,        // CPU clock oscillator -> GBUF
  input  wire       rst_in,       // active-low reset -> GBUF -> macro RST_N
  input  wire       rst_logic_in, // same board reset net, second pad: plain routing for the fabric logic
  // QSPI flash (cs_rom) + PSRAM (cs_ram), shared quad bus
  inout  wire [3:0] qspi_sd,
  output wire       qspi_sck_o,
  output wire       qspi_cs_rom_o,
  output wire       qspi_cs_ram_o,
  // LCD (ILI9341, CS tied low on the board)
  output wire       lcd_sck_o,
  output wire       lcd_sdo_o,
  output wire       lcd_dc_o
);

  wire       clk, rst_n, rst;
  wire [3:0] sdi, sdo, sdoen;
  wire       sck, cs_rom, cs_ram, spi_sck, spi_sdo, gpo;
  wire [3:0] ccx_rs_a, ccx_rs_b, ccx_res;
  wire       ccx_req, ccx_sel, ccx_resp;
  wire [5:0] tic;

  ccx_mul i_ccx_mul (.clk(clk), .rst(rst), .req(ccx_req), .sel(ccx_sel), .rs_a(ccx_rs_a), .rs_b(ccx_rs_b),
                     .res(ccx_res), .resp(ccx_resp));
  tic_counter #(.CLK_HZ(CLK_HZ)) i_tic (.clk(clk), .rst(rst), .tic(tic));

  GBUF i_clk_buf (.IN(clk_i),  .OUT(clk));
  GBUF i_rst_buf (.IN(rst_in), .OUT(rst_n));   // macro RST_N (GBUF only)
  // GBUF nets reach FF SR pins but not LUT inputs; yosys folds the reset into LUTs (combine_resets),
  // so the fabric logic takes its reset from a second pad over normal routing.
  assign rst = ~rst_logic_in;

  genvar i;
  generate for (i = 0; i < 4; i++) begin : g_sd
    assign qspi_sd[i] = sdoen[i] ? sdo[i] : 1'bz;
  end endgenerate
  assign sdi           = qspi_sd;
  assign qspi_sck_o    = sck;
  assign qspi_cs_rom_o = cs_rom;
  assign qspi_cs_ram_o = cs_ram;
  assign lcd_sck_o     = spi_sck;
  assign lcd_sdo_o     = spi_sdo;
  assign lcd_dc_o      = gpo;

  // Pin map of src/heichips25_fazyrv_exotiny.sv; gpi = {ui_in[6:4], uio_in[7:5]}. spi_sdi, ENA unconnected.
  (* keep, BEL="X0Y9.A" *) TT_PROJECT i_fazyrv (
    .UI_IN0   (ccx_res[0]),
    .UI_IN1   (ccx_res[1]),
    .UI_IN2   (ccx_res[2]),
    .UI_IN3   (ccx_res[3]),
    .UI_IN4   (tic[3]),
    .UI_IN5   (tic[4]),
    .UI_IN6   (tic[5]),
    .UO_OUT0  (ccx_rs_a[0]),
    .UO_OUT1  (ccx_rs_a[1]),
    .UO_OUT2  (ccx_rs_a[2]),
    .UO_OUT3  (ccx_rs_a[3]),
    .UO_OUT4  (ccx_rs_b[0]),
    .UO_OUT5  (ccx_rs_b[1]),
    .UO_OUT6  (ccx_rs_b[2]),
    .UO_OUT7  (ccx_rs_b[3]),
    .UIO_IN4  (ccx_resp),
    .UIO_IN5  (tic[0]),
    .UIO_IN6  (tic[1]),
    .UIO_IN7  (tic[2]),
    .UIO_OE0  (ccx_sel),
    .UIO_OE5  (ccx_req),
    .UIO_IN0  (sdi[0]),
    .UIO_IN1  (sdi[1]),
    .UIO_IN2  (sdi[2]),
    .UIO_IN3  (sdi[3]),
    .UIO_OUT0 (cs_rom),
    .UIO_OUT1 (sdo[0]),
    .UIO_OUT2 (sdo[1]),
    .UIO_OUT3 (sck),
    .UIO_OUT4 (sdo[2]),
    .UIO_OUT5 (sdo[3]),
    .UIO_OUT6 (cs_ram),
    .UIO_OUT7 (gpo),
    .UIO_OE1  (sdoen[0]),
    .UIO_OE2  (sdoen[1]),
    .UIO_OE3  (sdoen[2]),
    .UIO_OE4  (sdoen[3]),
    .UIO_OE6  (spi_sck),
    .UIO_OE7  (spi_sdo),
    .CLK      (clk),
    .RST_N    (rst_n)
  );

endmodule
