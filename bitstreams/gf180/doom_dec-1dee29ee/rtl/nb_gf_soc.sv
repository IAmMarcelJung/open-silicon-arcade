// nb SoC: nb_core (+ I$) + nb_seq (the one memory/QSPI sequencer, instance i_soc) + gf_periph (reset sync,
// LCD SPI, gpo, buttons, LCD palette port).
// testbench trace nets: ibus_ack ibus_adr rdt dbus_ack dbus_adr dbus_we dbus_sel dbus_dat, i_soc.mem_ack,
// i_soc.dmem. Fetches come from the I$ here: ibus_ack = line fill done.
`default_nettype none
module nb_gf_soc (
  input  wire       clk,
  input  wire       rst_n,
  input  wire [3:0] btn,
  output wire       qspi_cs_rom_n,
  output wire       qspi_cs_ram_n,
  output wire       qspi_sck,
  input  wire [3:0] qspi_sd_i,
  output wire [3:0] qspi_sd_o,
  output wire [3:0] qspi_sd_oe,
  output wire       lcd_sck,
  output wire       lcd_sdo,
  output wire       lcd_dc,
  output wire       lcd_cs_n
);
  wire        rst, fill_req, dreq, dwr, mem_ram, dper, ack, qshift, psel_gpo, psel_spi, psel_pal, spi_busy, pw_stb;
  wire [1:0]  dsize;
  wire [4:0]  scnt;
  wire [3:0]  anib, nib_out, qnib, status;
  wire [7:0]  pw_dat;
  wire [31:0] dbg_ir, dbg_pcr;
  wire        dbg_retire;
  // tb probes (trace only)
  wire        ibus_ack = fill_req & ack;
  wire [31:0] ibus_adr = {dbg_pcr[29:0], 2'b0};
  wire [31:0] rdt      = dbg_ir;
  wire        dbus_ack = dreq & ack;
  wire        dbus_we  = dwr;
  wire [3:0]  dbus_sel = 4'b0;
  wire [31:0] dbus_adr = 32'b0;
  wire [31:0] dbus_dat = 32'b0;

  nb_core i_core (
    .clk(clk), .rst(rst),
    .fill_req(fill_req), .dreq(dreq), .dwr(dwr), .mem_ram(mem_ram), .dper(dper), .dsize(dsize), .ack(ack),
    .scnt(scnt), .anib(anib), .nib_out(nib_out), .qshift(qshift), .qnib(qnib), .psel_gpo(psel_gpo), .psel_spi(psel_spi),
    .psel_pal(psel_pal),
    .dbg_ir(dbg_ir), .dbg_pcr(dbg_pcr), .dbg_retire(dbg_retire));

  nb_seq i_soc (
    .clk(clk), .rst(rst), .fill(fill_req), .dreq(dreq), .wr(dwr), .ram(mem_ram), .per(dper), .size(dsize),
    .ack(ack), .cnt_o(scnt), .anib(anib), .wnib(nib_out), .qshift(qshift), .qnib(qnib),
    .status(status), .spi_busy(spi_busy), .pw_stb(pw_stb), .pw_dat(pw_dat),
    .cs_rom_n(qspi_cs_rom_n), .cs_ram_n(qspi_cs_ram_n), .sck(qspi_sck),
    .sd_i(qspi_sd_i), .sd_o(qspi_sd_o), .sd_oe(qspi_sd_oe));

  localparam [0:0] PAL = 1'b1;   // LCD palette port: pixel 0x8000_0000, palette address 0xE000_0000, data 0xA000_0000
  gf_periph #(.PAL(PAL)) i_periph (
    .clk(clk), .rst_n(rst_n), .rst(rst), .btn(btn), .status(status),
    .pw_stb(pw_stb), .pw_gpo(psel_gpo), .pw_spi(psel_spi), .pw_pal(psel_pal), .pw_dat(pw_dat), .spi_busy(spi_busy),
    .lcd_sck(lcd_sck), .lcd_sdo(lcd_sdo), .lcd_dc(lcd_dc), .lcd_cs_n(lcd_cs_n));
endmodule
