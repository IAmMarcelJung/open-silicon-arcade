// M4 top-level sim (M2 harness + CCX multiply unit in the fabric): HeiChips 2025 chip RTL (core + fabric + FazyRV ExoTiny RTL), bitstream loaded through
// passive SPI config, ExoTiny boots from the QSPI flash model through the fabric routing, LCD SPI bytes monitored.
`timescale 1ns/1ps

module m4_tb;
  localparam CFG_CLK_HALF   = 5;      // fpga_clk 100 MHz (config logic only)
  localparam CPU_CLK_HALF   = 20;     // FazyRV 25 MHz
  localparam SPI_HALF       = 50;     // config SPI 10 MHz
  localparam SPI_GAP        = 500;    // ns between config words
  localparam CFG_COLUMNS    = 6;
  localparam CFG_FRAMES     = 20;
  localparam CFG_ROWS       = 11;
  localparam CFG_DESYNC_BIT = 20;
  localparam CFG_SYNC       = 32'hFAB0FAB1;
  localparam BIT_MAX_BYTES  = 65536;
  localparam LCD_BYTES_EXP  = 5;
  localparam TIMEOUT_NS     = 64'd200_000_000;

  // fabric IO pad numbers (constraints.pcf; X1Y10/A = 0 .. X4Y10/D = 15, X1Y0/A = 16 ..)
  localparam P_SD0 = 0, P_SD3 = 1, P_SCK = 2, P_SD2 = 3, P_SD1 = 4, P_CS_ROM = 5, P_CS_RAM = 6;
  localparam P_CLK = 7, P_RST = 8, P_RST_LOGIC = 9, P_LCD_SCK = 16, P_LCD_SDO = 17, P_LCD_DC = 18;

  reg fpga_clk = 0, fpga_rst_n = 0, fpga_mode = 1, cfg_trig = 0;
  reg cfg_sclk = 0, cfg_cs_n = 1, cfg_mosi = 0;
  reg cpu_clk = 0, cpu_rst_n = 0;
  wire cfg_miso, cfg_busy, cfg_done;
  wire [31:0] io;

  always #CFG_CLK_HALF fpga_clk = ~fpga_clk;
  always #CPU_CLK_HALF cpu_clk = ~cpu_clk;

  assign io[P_CLK] = cpu_clk;
  assign io[P_RST] = cpu_rst_n;
  assign io[P_RST_LOGIC] = cpu_rst_n;   // same board reset net, second pad (fabric logic reset)

  // pads are inout ports: drive them through wires
  wire w_clk = fpga_clk, w_rst_n = fpga_rst_n, w_sclk = cfg_sclk, w_cs_n = cfg_cs_n, w_mosi = cfg_mosi;
  wire w_mode = fpga_mode, w_trig = cfg_trig;
  wire [3:0] w_slot = 4'd0;

  heichips25_top dut (
    .fpga_clk_PAD(w_clk), .fpga_rst_n_PAD(w_rst_n),
    .fpga_sclk_PAD(w_sclk), .fpga_cs_n_PAD(w_cs_n), .fpga_mosi_PAD(w_mosi), .fpga_miso_PAD(cfg_miso),
    .fpga_mode_PAD(w_mode), .fpga_config_busy_PAD(cfg_busy), .fpga_config_configured_PAD(cfg_done),
    .fpga_config_slot_PAD(w_slot), .fpga_config_trigger_PAD(w_trig),
    .fpga_io_PAD(io)
  );

  // Board pull-ups keep both CS high (SCK low) while the fabric pads are unconfigured (x in RTL sim).
  wire mem_cs_rom = cpu_rst_n ? io[P_CS_ROM] : 1'b1;
  wire mem_cs_ram = cpu_rst_n ? io[P_CS_RAM] : 1'b1;
  wire mem_sck    = cpu_rst_n ? io[P_SCK]    : 1'b0;

  spiflash i_flash (.csb(mem_cs_rom), .clk(mem_sck),
                    .io0(io[P_SD0]), .io1(io[P_SD1]), .io2(io[P_SD2]), .io3(io[P_SD3]));
  qspi_psram #(.DEPTH(1024*1024)) i_psram (.sck_i(mem_sck), .cs_in(mem_cs_ram),
                    .io0_io(io[P_SD0]), .io1_io(io[P_SD1]), .io2_io(io[P_SD2]), .io3_io(io[P_SD3]));

  // ---- config SPI (mode 1: change on rising, sample on falling) ----
  localparam PROGRESS_WORDS = 64;
  integer spi_words = 0;
  task spi_word(input [31:0] w);
    integer b;
    begin
      spi_words = spi_words + 1;
      if (spi_words % PROGRESS_WORDS == 0) begin $display("[%0t] config word %0d", $time, spi_words); $fflush; end
      cfg_cs_n = 0;
      for (b = 31; b >= 0; b = b - 1) begin
        #SPI_HALF cfg_sclk = 1; cfg_mosi = w[b];
        #SPI_HALF cfg_sclk = 0;
      end
      #SPI_HALF cfg_cs_n = 1;
      #SPI_GAP;
    end
  endtask

  task clear_bitstream;
    integer c, f, r;
    begin
      spi_word(CFG_SYNC);
      for (c = CFG_COLUMNS - 1; c >= 0; c = c - 1)
        for (f = CFG_FRAMES - 1; f >= 0; f = f - 1) begin
          spi_word((c << 27) | (1 << f));
          for (r = 0; r < CFG_ROWS; r = r + 1) spi_word(0);
        end
      spi_word(1 << CFG_DESYNC_BIT);
    end
  endtask

  reg [7:0] bitmem [0:BIT_MAX_BYTES-1];
  task load_bitstream;
    reg [1023:0] fn; integer fd, n, i;
    begin
      if (!$value$plusargs("bitstream=%s", fn)) begin $display("ERR no +bitstream"); $finish; end
      fd = $fopen(fn, "rb");
      n = $fread(bitmem, fd);
      $fclose(fd);
      $display("[%0t] bitstream %0d bytes", $time, n);
      for (i = 0; i < n; i = i + 4)
        spi_word({bitmem[i], bitmem[i+1], bitmem[i+2], bitmem[i+3]});
    end
  endtask

  // ---- config sanity: x config bits in the tiles on the QSPI path ----
  `define FAB dut.heichips25_core.fabric_wrapper.classic_fabric_heichips25
  `define CHK(t) $display("cfg %-26s x-bits: %0d", `"t`", $countbits(`FAB.t.ConfigBits, 'x, 'z));
  task check_cfg;
    begin
      `CHK(Tile_X0Y8_W_TT_IF2.Tile_X0Y0_W_TT_IF2_top) `CHK(Tile_X0Y8_W_TT_IF2.Tile_X0Y1_W_TT_IF2_bot)
      `CHK(Tile_X1Y8_LUT4x8_ha) `CHK(Tile_X1Y9_LUT4x8_ha) `CHK(Tile_X2Y8_LUT4x8_ha) `CHK(Tile_X2Y9_LUT4x8_ha)
      `CHK(Tile_X0Y10_SW_term) `CHK(Tile_X1Y10_S_IO4) `CHK(Tile_X2Y10_S_IO4) `CHK(Tile_X3Y10_S_IO4)
    end
  endtask

  // ---- monitors ----
  `define EXO dut.heichips25_core.fabric_wrapper.heichips25_example_large_1.i_exotiny
  reg prev_stb = 0; reg [31:0] tail = 0; integer lcd_err = 0, lcd_n = 0, lcd_bits = 0; reg [7:0] lcd_sr = 0;
  always @(posedge cpu_clk) begin
    prev_stb <= `EXO.wb_cpu_dmem_stb;
    if (`EXO.wb_regs_adr[4:0] == 'hC && `EXO.sel_regs && !prev_stb && `EXO.wb_cpu_dmem_stb) begin
      $write("%c", `EXO.wb_mem_wdat[7:0]); $fflush;
      tail = {tail[23:0], `EXO.wb_mem_wdat[7:0]};
      if (tail[23:0] == "ERR") begin $display("\nFAIL firmware ERR"); $finish; end
      if (tail == "DONE") begin
        $display("\n[%0t] DONE, LCD bytes on pins: %0d", $time, lcd_n);
        if (lcd_n == LCD_BYTES_EXP && !lcd_err) $display("PASS");
        else $display("FAIL lcd bytes (count %0d, value errors %0d)", lcd_n, lcd_err);
        $finish;
      end
    end
  end
  // LCD RESET = CPU reset on the board (CS tied low): config-time SCK edges are ignored.
  reg [7:0] lcd_bytes [0:LCD_BYTES_EXP-1];
  initial $readmemh("lcd_expect.hex", lcd_bytes);
  reg lcd_sck_q = 0;
  always @(io[P_LCD_SCK]) begin   // clean 0->1 edges only (x after the macro's reset is not a clock)
    if (cpu_rst_n && lcd_sck_q === 1'b0 && io[P_LCD_SCK] === 1'b1) lcd_bit;
    lcd_sck_q = io[P_LCD_SCK];
  end
  task lcd_bit; begin
    lcd_sr = {lcd_sr[6:0], io[P_LCD_SDO]};
    lcd_bits = lcd_bits + 1;
    if (lcd_bits == 8) begin
      $display("[%0t] LCD %s 0x%02x", $time, io[P_LCD_DC] ? "data" : "cmd ", lcd_sr);
      if (lcd_n < LCD_BYTES_EXP && lcd_sr !== lcd_bytes[lcd_n]) lcd_err = lcd_err + 1;
      lcd_bits = 0; lcd_n = lcd_n + 1;
    end
  end endtask

  initial begin
    if ($test$plusargs("vcd")) begin $dumpfile("m4_tb.fst"); $dumpvars(0, m4_tb); end
    #(10 * 2 * CFG_CLK_HALF) fpga_rst_n = 1;
    #(10 * 2 * CFG_CLK_HALF);
    clear_bitstream;
    $display("[%0t] cleared", $time);
    load_bitstream;
    #1000;
    $display("[%0t] config busy=%b configured=%b", $time, cfg_busy, cfg_done);
    check_cfg;
    repeat (100) @(posedge cpu_clk);
    cpu_rst_n = 1;
    $display("[%0t] CPU reset released", $time);
  end
  reg [63:0] timeout_ns;
  initial begin
    if (!$value$plusargs("timeout_ns=%d", timeout_ns)) timeout_ns = TIMEOUT_NS;
    #(timeout_ns); $display("TIMEOUT lcd=%0d", lcd_n); $finish;
  end
  // +dbg: waveform of pads and the macro pins from CPU reset release on
  initial if ($test$plusargs("dbg")) begin
    wait (cpu_rst_n);
    $dumpfile("m4_dbg.vcd");
    $dumpvars(0, io);
    $dumpvars(1, dut.heichips25_core.fabric_wrapper.heichips25_example_large_1);
    $dumpvars(1, `EXO);
    $dumpvars(1, i_flash);
    $dumpvars(1, i_psram);
    $dumpvars(1, `FAB);
    $dumpvars(1, dut.fpga_ios[0].fpga_io);
  end
endmodule
