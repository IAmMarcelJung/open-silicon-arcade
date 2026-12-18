#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > lcd_test.pcf: design pins + every other pad as nc[k] (high-Z IO cell in lcd_test_top).
LCD pins = Doom's (bitstreams/gf180/doom_dec-*/pins.pcf). Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    47: ("gp_rst_n", "RP2040 GP8"),
    45: ("gp_sck", "RP2040 GP10 = SPI1 SCK"),
    44: ("gp_mosi", "RP2040 GP11 = SPI1 TX"),
    43: ("gp_dc", "RP2040 GP12"),
    42: ("gp_cs_n", "RP2040 GP13"),
    41: ("lcd_sdo", "J13.1 Bank3 (LCD SDI/MOSI)"),
    39: ("lcd_dc", "J13.2 Bank3"),
    37: ("lcd_rst_n", "J13.3 Bank3"),
    35: ("lcd_cs_n", "J13.4 Bank3"),
    40: ("lcd_sck", "J13.7 Bank3"),
}

write_pcf(DESIGN)
