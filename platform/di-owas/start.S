// SPDX-License-Identifier: Apache-2.0
// start.S - DI-OWAS game entry (Doom and Wolf3D): loaded into the octal PSRAM by the NEORV32 bootloader (exe base = _start).
// .text/.rodata/.data are already in place (VMA = LMA), only .bss is cleared. Stack in SRAM1.

#include "gamemenu/resident.h"

	.section .text.start, "ax"
	.global _start
_start:
	.option push
	.option norelax
	la	gp, __global_pointer$
	.option pop
	la	sp, __stack_top

	la	t0, trap_entry
	csrw	mtvec, t0
	csrw	mie, zero

	// copy the on-chip SRAM0 section (hot code/data) from its load address in PSRAM
	la	a0, __sram0_start
	la	a1, __sram0_end
	la	a2, __sram0_load
	bgeu	a0, a1, 4f
3:	lw	t1, 0(a2)
	sw	t1, 0(a0)
	addi	a0, a0, 4
	addi	a2, a2, 4
	bltu	a0, a1, 3b
4:
	// zero the on-chip SRAM .bss parts (hot renderer globals), then the PSRAM .bss
	la	a0, __sram0_bss_start
	la	a1, __sram0_bss_end
	call	zero_range
	la	a0, __sram1_bss_start
	la	a1, __sram1_bss_end
	call	zero_range

	la	a0, __bss_start
	la	a1, __bss_end
	bgeu	a0, a1, 2f
1:	sw	zero, 0(a0)
	addi	a0, a0, 4
	bltu	a0, a1, 1b
2:
#if START_INIT_ARRAY
	call	__libc_init_array	// C++ static constructors (Wolf3D)
#endif
	call	main
	.global	_exit
// exit() (quit from the game's own menu, fatal errors): back to the resident game menu when the game was
// started by it (magic "MENU" in the PSRAM, gamemenu/menu_return.h), otherwise stop here.
_exit:
	csrci	mstatus, 8
	li	t0, RES_MAGIC
	lw	t1, 0(t0)
	li	t2, MENU_MAGIC
	bne	t1, t2, 6f
	li	t0, RES_BASE
	jr	t0
6:	j	6b

// zero [a0, a1), word aligned
zero_range:
	bgeu	a0, a1, 2f
1:	sw	zero, 0(a0)
	addi	a0, a0, 4
	bltu	a0, a1, 1b
2:	ret

// Trap entry. Interrupt (mcause bit 31): UART0 RX input (uart_input.c irq_handler), then mret.
// Any exception = fatal: report mcause/mepc/mtval and stop.
	.align 2
trap_entry:
	addi	sp, sp, -40
	sw	t0, 0(sp)
	csrr	t0, mcause
	bltz	t0, irq_entry
	la	sp, __stack_top
	csrr	a0, mcause
	csrr	a1, mepc
	csrr	a2, mtval
	call	trap_report
5:	j	5b

irq_entry:				// save the caller-saved registers of RV32E (ra, t0-t2, a0-a5)
	sw	ra, 4(sp)
	sw	t1, 8(sp)
	sw	t2, 12(sp)
	sw	a0, 16(sp)
	sw	a1, 20(sp)
	sw	a2, 24(sp)
	sw	a3, 28(sp)
	sw	a4, 32(sp)
	sw	a5, 36(sp)
	call	irq_handler
	lw	ra, 4(sp)
	lw	t1, 8(sp)
	lw	t2, 12(sp)
	lw	a0, 16(sp)
	lw	a1, 20(sp)
	lw	a2, 24(sp)
	lw	a3, 28(sp)
	lw	a4, 32(sp)
	lw	a5, 36(sp)
	lw	t0, 0(sp)
	addi	sp, sp, 40
	mret
