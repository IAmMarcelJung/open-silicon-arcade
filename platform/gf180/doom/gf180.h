#ifndef GF180_H
#define GF180_H
/* gf180 lean SoC periph (gf_periph.sv, PAL=1): memory map as ExoTiny (exotiny.h); periph writes use byte lane 0
 * and are held by the SoC while the LCD SPI is busy (no polling). adr[31] palette, adr[30] SPI, adr[29] gpo. */

#include <stdint.h>
#include "exotiny.h"

#define GF_GPO      (*(volatile uint8_t *)0x20000000UL)   /* bit0 = LCD D/C, bit1 = dbg_sel */
#define GF_SPI      (*(volatile uint8_t *)0x40000000UL)   /* one byte to the LCD SPI (SCK = clk / 2) */
#define GF_PIX      (*(volatile uint8_t *)0x80000000UL)   /* palette index -> entry hi, lo byte on the SPI */
#define GF_PAL_DATA (*(volatile uint8_t *)0xA0000000UL)   /* palette byte at the address, then address ^ 1 */
#define GF_PAL_ADR  (*(volatile uint8_t *)0xE0000000UL)   /* palette address = {index, 0} (hi byte) */

#define GF_GPO_DC   0x1U   /* LCD D/C: 1 = data */
#define GF_GPO_DBG  0x2U   /* dbg_sel: LCD deselected, the RP2040 captures the SPI bytes (console) */

#endif
