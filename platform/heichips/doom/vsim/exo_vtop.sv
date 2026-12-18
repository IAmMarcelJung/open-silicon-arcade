// exo_vtop.sv — Verilator top: the taped-out FazyRV ExoTiny RTL (CHUNKSIZE 4, CONF MIN, RFTYPE LOGIC, as
// fazy_bench) with its pins to the C++ harness (main.cpp: QSPI flash + PSRAM, LCD, char-out).
module exo_vtop (
  input  logic        clk_i,
  input  logic        rst_in,
  output logic        mem_cs_ram_on,
  output logic        mem_cs_rom_on,
  input  logic [3:0]  mem_sd_i,
  output logic [3:0]  mem_sd_o,
  output logic [3:0]  mem_sd_oen_o,
  output logic        spi_sck_o,
  output logic        spi_sdo_o,
  output logic        gpo_o,
  // probes
  output logic        fetch_stb,
  output logic [31:0] fetch_adr,
  output logic        char_valid,
  output logic [7:0]  char_data
);
  localparam logic [4:0] SIMCHAR_ADR = 5'hC;
  logic mem_sck_unused;
  logic [3:0] ccx_rs_a, ccx_rs_b;
  logic [1:0] ccx_sel;
  logic ccx_req;

  exotiny #(.CHUNKSIZE(4), .CONF("MIN"), .RFTYPE("LOGIC"), .GPICNT(6)) i_exotiny (
    .clk_i, .rst_in,
    .gpi_i        ( 6'b0 ),
    .gpo_o,
    .mem_cs_ram_on, .mem_cs_rom_on,
    .mem_sck_o    ( mem_sck_unused ),   // = ~clk: the harness samples on the falling clock edge
    .mem_sd_i, .mem_sd_o, .mem_sd_oen_o,
    .spi_sck_o, .spi_sdo_o,
    .spi_sdi_i    ( 1'b0 ),
    .ccx_rs_a_o   ( ccx_rs_a ), .ccx_rs_b_o ( ccx_rs_b ),
    .ccx_res_i    ( 4'b0 ),
    .ccx_sel_o    ( ccx_sel ), .ccx_req_o ( ccx_req ),
    .ccx_resp_i   ( 1'b0 )
  );

  assign fetch_stb = i_exotiny.wb_cpu_imem_stb;
  assign fetch_adr = i_exotiny.wb_cpu_imem_adr;

  // Same snoop as exotiny_tb.sv: first cycle of a data strobe to wb_regs offset 0xC.
  logic dstb_q;
  always_ff @(posedge clk_i) dstb_q <= i_exotiny.wb_cpu_dmem_stb;
  assign char_valid = (i_exotiny.wb_regs_adr[4:0] == SIMCHAR_ADR) & i_exotiny.sel_regs & ~dstb_q
                      & i_exotiny.wb_cpu_dmem_stb & i_exotiny.wb_cpu_dmem_we;
  assign char_data  = i_exotiny.wb_cpu_dmem_wdat[7:0];
endmodule
