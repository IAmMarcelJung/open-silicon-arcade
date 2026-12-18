#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > lcd_rtl.pcf: design pins + every other pad as nc[k] (high-Z IO cell in lcd_rtl_top).
LCD, reset and debug pins = Doom's (bitstreams/gf180/doom_dec-*/pins.pcf); status UART on GP9. Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    46: ("uart_tx", "RP2040 GP9 = UART1 RX"),
    45: ("cpu_rst_n", "RP2040 GP10"),
    44: ("dbg_sck", "RP2040 GP11"),
    43: ("dbg_sdo", "RP2040 GP12"),
    42: ("dbg_sel", "RP2040 GP13"),
    41: ("lcd_sdo", "J13.1 Bank3 (LCD SDI/MOSI)"),
    40: ("lcd_sck", "J13.7 Bank3"),
    39: ("lcd_dc", "J13.2 Bank3"),
    37: ("lcd_rst_n", "J13.3 Bank3"),
    35: ("lcd_cs_n", "J13.4 Bank3"),
}

write_pcf(DESIGN)
