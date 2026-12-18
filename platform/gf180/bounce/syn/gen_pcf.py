#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > bounce.pcf: st7735_bounce's SPI outputs and sw0 on the RP2040 pads (GP8..13), RGB LEDs on the board's
LEDs as in the upstream constraints.pcf, every other pad nc[k] (high-Z on the routed fasm, build.sh hiz_fasm.py).
Order GP9..12 = MOSI, D/C, SCK, CS: one PIO 'in pins, 4' reads them, 'jmp pin' = CS. Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    47: ("sw0", "RP2040 GP8 (design reset, low = reset)"),
    46: ("tft2_mosi", "RP2040 GP9"),
    45: ("tft2_dc", "RP2040 GP10"),
    44: ("tft2_sclk", "RP2040 GP11"),
    43: ("tft2_cs", "RP2040 GP12"),
    42: ("tft2_rst", "RP2040 GP13"),
    19: ("rgb1_g", "RGB1 green (upstream pin)"),
    18: ("rgb1_r", "RGB1 red (upstream pin)"),
    17: ("rgb1_b", "RGB1 blue (upstream pin)"),
    16: ("rgb0_g", "RGB0 green (upstream pin)"),
    15: ("rgb0_r", "RGB0 red (upstream pin)"),
    14: ("rgb0_b", "RGB0 blue (upstream pin)"),
}

write_pcf(DESIGN)
