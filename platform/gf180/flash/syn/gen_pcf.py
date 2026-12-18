#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > flash_loader_dec.pcf (decoder Pmod, 74AHC138 not fitted, CS bridged): design pins + every other pad as
nc[k] (high-Z IO cell in the top module). Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

PICO = {
    46: ("qpi_exit", "RP2040 GP9"),
    45: ("gp_sck", "RP2040 GP10 = SPI1 SCK"),
    44: ("gp_mosi", "RP2040 GP11 = SPI1 TX"),
    43: ("gp_miso", "RP2040 GP12 = SPI1 RX"),
    42: ("gp_cs_n", "RP2040 GP13"),
}
DEC_PMOD = {
    47: ("ram_sel", "RP2040 GP8 (0 = flash, 1 = PSRAM)"),
    12: ("qspi_sd3", "J3.1 Bank0"),
    10: ("qspi_sck", "J3.2 Bank0"),
    8: ("qspi_sd0", "J3.3 Bank0"),
    13: ("qspi_sd1", "J3.7 Bank0"),
    11: ("qspi_sd2", "J3.8 Bank0"),
    9: ("qspi_cs_rom_n", "J3.9 Bank0 (A0, bridged to flash CS)"),
    7: ("qspi_cs_ram_n", "J3.10 Bank0 (A2, bridged to PSRAM U4 CS)"),
}
DEC_NC_NOTES = {6: "J3.4 Bank0 (decoder A1, decoder not fitted) unused, high-Z"}

write_pcf(PICO | DEC_PMOD, DEC_NC_NOTES)
