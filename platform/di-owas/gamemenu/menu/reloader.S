// SPDX-License-Identifier: Apache-2.0
// reloader: copied by the menu to RES_BASE (position independent). Interrupts off, copy the menu image
// (length at RES_BASE + 0xF8) from RES_BASE + 0x100 back to SRAM0 at 0, jump to 0 (menu crt0). No fence.i:
// no I-cache, and the jump flushes the CPU's prefetch buffer.
  .section .text.reloader, "ax"
  .globl reloader_start, reloader_end
reloader_start:
  auipc a0, 0          // a0 = RES_BASE: must be the first instruction
  csrci mstatus, 8
  lw    a2, 0xF8(a0)
  addi  a0, a0, 0x100
  li    a1, 0
1:
  lw    a3, 0(a0)
  sw    a3, 0(a1)
  addi  a0, a0, 4
  addi  a1, a1, 4
  addi  a2, a2, -4
  bgtz  a2, 1b
  jr    zero
reloader_end:
