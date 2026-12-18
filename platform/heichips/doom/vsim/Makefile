# Verilator build of the ExoTiny RTL + C++ pin models (main.cpp). make; ./obj/Vexo_vtop ../doom-full.bin ...
EXO ?= $(abspath ../../fabric)/heichips25-fazyrv-exotiny/FazyRV-ExoTiny
all: obj/Vexo_vtop

SRCS = $(wildcard $(EXO)/FazyRV/rtl/*.v $(EXO)/FazyRV/rtl/*.sv) $(filter-out %/wb_qspi_mem.sv,$(wildcard $(EXO)/rtl/*.sv)) obj/wb_qspi_mem.sv \
       $(wildcard $(EXO)/WdgRV/submodules/rggen-verilog-rtl/*.v) \
       $(addprefix $(EXO)/WdgRV/rtl/,wdg_top.v cntr.v fsm.v reg/wdgrv_regs.v clkdiv.v reset_ctrl.v) exo_vtop.sv
# wb_qspi_mem.sv: '?' (= z) digits in the command constants are don't-care pad bits (only io0 driven in SPI
# mode, only the first 2 QPI nibbles used); Verilator rejects z constants, so build a copy with '?' -> '0'.
obj/wb_qspi_mem.sv: $(EXO)/rtl/wb_qspi_mem.sv
	mkdir -p obj
	sed "/localparam/s/?/0/g" $< > $@

obj/Vexo_vtop: $(SRCS) main.cpp Makefile
	verilator --cc --exe --build -j 8 -O3 --x-assign fast --x-initial fast --noassert -Wno-fatal -Wno-lint \
	  -Wno-style -Wno-TIMESCALEMOD -I$(EXO)/WdgRV/submodules/rggen-verilog-rtl --top-module exo_vtop \
	  -Mdir obj -o Vexo_vtop $(SRCS) main.cpp -CFLAGS -O2
