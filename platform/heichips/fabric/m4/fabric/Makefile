# Build: nix-shell $(TAPEOUT)/user_designs/shell.nix --run make
TAPEOUT ?= $(abspath ../../heichips25-tapeout)
RTL = doom_m4.sv ../rtl/ccx_mul.sv ../rtl/tic_counter.sv
TOP = doom_m4
# Plain DFFs only: an 8-LC tile shares one SR and one EN net with no per-LC bypass, but nextpnr assumes a bypass
# (fabulous.cc init_default_ctrlset_cfg), so enables / sync resets go into LUTs.
FFS = -ff "\$$_DFF_P_" x
# best of 40 seeds (m2/tools/seed_sweep.sh): QSPI worst 6 mux stages, sdi <= 4 tiles
PNR_SEED = 8
include makefile.include
