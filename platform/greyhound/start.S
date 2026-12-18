// SPDX-License-Identifier: GPL-2.0-or-later AND BSD-2-Clause AND Apache-2.0
// SPDX-FileCopyrightText: 2021 Sylvain Munaut
// SPDX-FileCopyrightText: 2017 SiFive Inc.
// SPDX-FileCopyrightText: 2019 ETH Zürich and University of Bologna
// SPDX-FileCopyrightText: 2026 Marcel Jung
/*
 * start.S — combined vector table + startup of the greyhound_v1 games (Doom and Wolf3D; boot_select has its own)
 *
 * CV32E40X reset:  fetches from 0x00000000 → vector table (.vectors)
 * CV32E40X boot:   jumps to __boot_address (0x80) → _start (.text.start)
 *
 * Based on doom_riscv/src/riscv/start.S (Sylvain Munaut, GPL-2.0-or-later),
 * greyhound-ihp-v1/firmware/bsp/vectors.S (ETH Zürich and University of Bologna, Apache-2.0) and
 * crt0.S (SiFive Inc., ETH Zürich and University of Bologna, FreeBSD licence = BSD-2-Clause).
 */

#define VEC_SLOTS        32  /* CV32E40X vectored mtvec: 32 x 4 B */
#define SRAM_VEC_ALIGN   128 /* mtvec base alignment = table size */
#define FABRIC_IRQ_FIRST 16  /* fast IRQ 0 = cause 16 */
#define FABRIC_IRQS      4
#define INV_FRAME        16         /* fabric_data_init frame around fb_cache_invalidate: ra, a4 */
#define INV_RA           12
#define INV_A4           8

/* ── CV32E40X vectored interrupt table ─────────────────────────── */
/* Must land at ORIGIN(flash) = 0x00000000.                         */
/* Each entry is one 32-bit J instruction (4 bytes, no compressed). */

/* Fast IRQs 0-3 = fabric_irq[0..3] -> weak fabric_irqN_handler. IRQ_VEC=sram (-DIRQ_VEC_SRAM): the SRAM
 * table below dispatches them (handlers must sit in .sram_text: j range), this table keeps the defaults. */
#ifdef IRQ_VEC_SRAM
#define FABRIC_IRQ0 __no_irq_handler
#define FABRIC_IRQ1 __no_irq_handler
#define FABRIC_IRQ2 __no_irq_handler
#define FABRIC_IRQ3 __no_irq_handler
#else
#define FABRIC_IRQ0 fabric_irq0_handler
#define FABRIC_IRQ1 fabric_irq1_handler
#define FABRIC_IRQ2 fabric_irq2_handler
#define FABRIC_IRQ3 fabric_irq3_handler
#endif

    .section .vectors, "ax"
    .option norvc
    .global vector_table
    .global __vector_start

vector_table:
__vector_start:
    j u_sw_irq_handler      /* 0: exception / user software IRQ    */
    j __no_irq_handler       /* 1: supervisor software IRQ          */
    j __no_irq_handler       /* 2: (reserved)                       */
    j m_software_irq_handler /* 3: machine software IRQ             */
    j __no_irq_handler       /* 4: (reserved)                       */
    j __no_irq_handler       /* 5: (reserved)                       */
    j __no_irq_handler       /* 6: (reserved)                       */
    j m_timer_irq_handler    /* 7: machine timer IRQ                */
    j __no_irq_handler       /* 8: (reserved)                       */
    j __no_irq_handler       /* 9: (reserved)                       */
    j __no_irq_handler       /* 10: (reserved)                      */
    j m_external_irq_handler /* 11: machine external IRQ            */
    j __no_irq_handler       /* 12 */
    j __no_irq_handler       /* 13 */
    j __no_irq_handler       /* 14 */
    j __no_irq_handler       /* 15 */
    j FABRIC_IRQ0            /* 16: fast IRQ 0 = fabric_irq[0]      */
    j FABRIC_IRQ1            /* 17: fast IRQ 1                      */
    j FABRIC_IRQ2            /* 18: fast IRQ 2                      */
    j FABRIC_IRQ3            /* 19: fast IRQ 3                      */
    j __no_irq_handler       /* 20 */
    j __no_irq_handler       /* 21 */
    j __no_irq_handler       /* 22 */
    j __no_irq_handler       /* 23 */
    j __no_irq_handler       /* 24 */
    j __no_irq_handler       /* 25 */
    j __no_irq_handler       /* 26 */
    j __no_irq_handler       /* 27 */
    j __no_irq_handler       /* 28 */
    j __no_irq_handler       /* 29 */
    j __no_irq_handler       /* 30 */
    j __no_irq_handler       /* 31 */

/* ── Startup code at __boot_address (0x80) ─────────────────────── */

    .section .init
    .global _start
_start:

    /* Initialise global pointer for linker-relaxed GP-relative access */
    .option push
    .option norelax
1:  auipc gp, %pcrel_hi(__global_pointer$)
    addi  gp, gp, %pcrel_lo(1b)
    .option pop

    /* Set mtvec to vectored mode pointing at vector_table */
    la   a0, vector_table
    ori  a0, a0, 1          /* bit 0 = vectored mode */
    csrw mtvec, a0

    /* Stack pointer = top of SRAM (__stack_end from linker script) */
    la   sp, __stack_end

#if CFG_SKIP_SAME
    /* fab_cfg_handoff words (fab_cfg.c: magic, hash, ~hash) */
    .equ HANDOFF_MAGIC_OFS, 0
    .equ HANDOFF_HASH_OFS, 4
    .equ HANDOFF_CHECK_OFS, 8
    /* Warm-restart handoff (common/fab_cfg.h): latch the record for this boot and clear it at once (before
     * psram_reset and the SRAM clears; the record sits at the SRAM top, above the stack), so a reset button
     * press later in this boot finds none (the record is good for exactly one boot). */
    la   t0, fab_cfg_handoff
    la   t1, fab_cfg_handoff_boot
    lw   t2, HANDOFF_MAGIC_OFS(t0)
    sw   t2, HANDOFF_MAGIC_OFS(t1)
    lw   t2, HANDOFF_HASH_OFS(t0)
    sw   t2, HANDOFF_HASH_OFS(t1)
    lw   t2, HANDOFF_CHECK_OFS(t0)
    sw   t2, HANDOFF_CHECK_OFS(t1)
    sw   zero, HANDOFF_MAGIC_OFS(t0)
    sw   zero, HANDOFF_HASH_OFS(t0)
    sw   zero, HANDOFF_CHECK_OFS(t0)
#endif
    /* mcycle resets inhibited on CV32E40X; I_GetTime needs it running */
    csrw mcountinhibit, zero

    /* Copy hot code (.sram_text) from flash to SRAM before any C call */
    la   a0, _sisram_text
    la   a1, _ssram_text
    la   a2, _esram_text
    bge  a1, a2, end_copy_sram_text
copy_sram_text:
    lw   a3, 0(a0)
    sw   a3, 0(a1)
    addi a0, a0, 4
    addi a1, a1, 4
    blt  a1, a2, copy_sram_text
    /* Read back the last word: drains buffered SRAM stores. No fence/fence.i (both
     * freeze the RTL sim); no I-cache, the jump into SRAM flushes the prefetcher. */
    lw   a3, -4(a1)
end_copy_sram_text:

#ifdef IRQ_VEC_SRAM
    /* Traps through the SRAM vector table (copied above) */
    la   a0, sram_vector_table
    ori  a0, a0, 1          /* bit 0 = vectored mode */
    csrw mtvec, a0
#endif

    /* PSRAM keeps its mode across SoC resets: force SPI before .data/.bss */
    call psram_reset

    /* Zero the .sram_data BSS region in SRAM (palette_map lives here) */
    la   a0, _ssram_data
    la   a1, _esram_data
    bge  a0, a1, end_clear_sram
clear_sram:
    sw   zero, 0(a0)
    addi a0, a0, 4
    blt  a0, a1, clear_sram
end_clear_sram:

    /* Copy initialised .data section from flash LMA to PSRAM VMA */
    la   a0, _sidata
    la   a1, _sdata
    la   a2, _edata
    bge  a1, a2, end_copy_data
copy_data:
    lw   a3, 0(a0)
    sw   a3, 0(a1)
    addi a0, a0, 4
    addi a1, a1, 4
    blt  a1, a2, copy_data
end_copy_data:

    /* Zero the .bss section in PSRAM */
    la   a0, _sbss
    la   a1, _ebss
    bge  a0, a1, end_clear_bss
clear_bss:
    sw   zero, 0(a0)
    addi a0, a0, 4
    blt  a0, a1, clear_bss
end_clear_bss:
    /* Call C++ static constructors (newlib-nano atexit hook) */
    call __libc_init_array

    /* Jump to main — should not return */
    li   a0, 0
    li   a1, 0
    li   a2, 0
    call main
    tail _exit

/* ── Default interrupt/exception handlers ────────────────────────── */
/* Weak symbols — override to add real handling.                     */

    .section .text.handlers
    .weak __no_irq_handler
    .weak u_sw_irq_handler
    .weak m_software_irq_handler
    .weak m_timer_irq_handler
    .weak m_external_irq_handler

__no_irq_handler:
    j __no_irq_handler      /* hang on unhandled IRQ */

m_software_irq_handler:
    j __no_irq_handler
m_timer_irq_handler:
    j __no_irq_handler
m_external_irq_handler:
    j __no_irq_handler

/*
 * u_sw_irq_handler: exception handler used for ecall (newlib syscall ABI).
 * Saves caller-saved registers, dispatches to handle_syscall(), restores.
 */
u_sw_irq_handler:
    addi sp, sp, -64
    sw   ra,  0(sp)
    sw   a0,  4(sp)
    sw   a1,  8(sp)
    sw   a2, 12(sp)
    sw   a3, 16(sp)
    sw   a4, 20(sp)
    sw   a5, 24(sp)
    sw   a6, 28(sp)
    sw   a7, 32(sp)
    sw   t0, 36(sp)
    sw   t1, 40(sp)
    sw   t2, 44(sp)
    sw   t3, 48(sp)
    sw   t4, 52(sp)
    sw   t5, 56(sp)
    sw   t6, 60(sp)

    csrr t0, mcause
    li   t1, 11             /* EXCEPTION_ECALL_M */
    bne  t0, t1, not_ecall

    /* Dispatch ecall to handle_syscall(a0..a7) */
    jal  ra, handle_syscall

    /* Advance mepc past the ecall instruction (4 bytes) */
    csrr t0, mepc
    addi t0, t0, 4
    csrw mepc, t0
    j    restore_regs

not_ecall:
    /* All other exceptions: report on screen, then wfi (core_sleep high) */
    csrr a0, mcause
    csrr a1, mepc
    csrr a2, mtval
    jal  ra, trap_report
    j    __no_irq_handler

restore_regs:
    lw   ra,  0(sp)
    lw   a0,  4(sp)
    lw   a1,  8(sp)
    lw   a2, 12(sp)
    lw   a3, 16(sp)
    lw   a4, 20(sp)
    lw   a5, 24(sp)
    lw   a6, 28(sp)
    lw   a7, 32(sp)
    lw   t0, 36(sp)
    lw   t1, 40(sp)
    lw   t2, 44(sp)
    lw   t3, 48(sp)
    lw   t4, 52(sp)
    lw   t5, 56(sp)
    lw   t6, 60(sp)
    addi sp, sp, 64
    mret

    .global _init
    .global _fini
_init:
_fini:
    ret

/* Weak fabric IRQ handlers: default spin (SRAM-local with IRQ_VEC=sram, j range). */
    .weak fabric_irq0_handler
    .weak fabric_irq1_handler
    .weak fabric_irq2_handler
    .weak fabric_irq3_handler
#ifdef IRQ_VEC_SRAM
    .set fabric_irq0_handler, __no_irq_handler_sram
    .set fabric_irq1_handler, __no_irq_handler_sram
    .set fabric_irq2_handler, __no_irq_handler_sram
    .set fabric_irq3_handler, __no_irq_handler_sram

/* ── SRAM vector table (IRQ_VEC=sram): first in .sram_text, 128 B aligned ── */
/* Slot 0 (exceptions/ecall) reaches the flash handler through mscratch.   */
    .section .sram_text.vectors, "ax"
    .option push
    .option norvc
    .option norelax          /* exact padding: no linker-relaxed alignment */
    .balign SRAM_VEC_ALIGN
    .global sram_vector_table
sram_vector_table:
    j    sram_exc_entry      /* 0: exception / ecall */
    .rept FABRIC_IRQ_FIRST - 1
    j    __no_irq_handler_sram
    .endr
    j    fabric_irq0_handler /* 16 */
    j    fabric_irq1_handler /* 17 */
    j    fabric_irq2_handler /* 18 */
    j    fabric_irq3_handler /* 19 */
    .rept VEC_SLOTS - FABRIC_IRQ_FIRST - FABRIC_IRQS
    j    __no_irq_handler_sram
    .endr
    .section .sram_text.irq_stubs, "ax"
    .balign 4
sram_exc_entry:
    csrw mscratch, t0
    la   t0, u_sw_irq_far
    jr   t0
__no_irq_handler_sram:
    j    __no_irq_handler_sram
    .option pop

    .section .text.handlers
u_sw_irq_far:
    csrr t0, mscratch        /* t0 as at the trap */
    j    u_sw_irq_handler
#else
    .set fabric_irq0_handler, __no_irq_handler
    .set fabric_irq1_handler, __no_irq_handler
    .set fabric_irq2_handler, __no_irq_handler
    .set fabric_irq3_handler, __no_irq_handler
#endif

/* ── fabric_data_init: fabric D$ data window (DATA_STORE=fabric) ── */
/* Called by fb_init after the cache-ready wait (the window answers   */
/* only then): copy .fabric_data from flash, zero .fabric_bss.        */
/* Write-through D$: no flush needed. Dropped by --gc-sections unless */
/* referenced (overrides fb.c's weak empty default).                  */
/* CODE_LOAD=copy (-DFABRIC_CODE_COPY, icache_fb p8d/p4dc): also fill */
/* the PSRAM code store through the code window from main flash; at   */
/* the end fb_cache_invalidate() (fb.c: tags + ctrl, ready wait), then */
/* read the last code word back (orders the stores; no fence).         */
/* a4 = code end.                                                      */
    .section .text.fabric_data_init, "ax"
    .global fabric_data_init
fabric_data_init:
#ifdef FABRIC_CODE_COPY
    la   a0, _sifabric_text
    la   a1, _sfabric_text
    la   a2, _efabric_text
    bgeu a1, a2, 6f
5:  lw   a3, 0(a0)
    sw   a3, 0(a1)
    addi a0, a0, 4
    addi a1, a1, 4
    bltu a1, a2, 5b
6:  mv   a4, a1
#endif
    la   a0, _sifabric_data
    la   a1, _sfabric_data
    la   a2, _efabric_data
    bge  a1, a2, 2f
1:  lw   a3, 0(a0)
    sw   a3, 0(a1)
    addi a0, a0, 4
    addi a1, a1, 4
    blt  a1, a2, 1b
2:  la   a0, _sfabric_bss
    la   a1, _efabric_bss
    bge  a0, a1, 4f
3:  sw   zero, 0(a0)
    addi a0, a0, 4
    blt  a0, a1, 3b
4:
#ifdef FABRIC_CODE_COPY
    addi sp, sp, -INV_FRAME
    sw   ra, INV_RA(sp)
    sw   a4, INV_A4(sp)
    call fb_cache_invalidate
    lw   a4, INV_A4(sp)
    lw   ra, INV_RA(sp)
    addi sp, sp, INV_FRAME
    la   a0, _sfabric_text
    beq  a4, a0, 8f
    lw   a3, -4(a4)
8:
#ifdef FABRIC_VERIFY
    addi sp, sp, -INV_FRAME
    sw   ra, INV_RA(sp)
    call fabric_code_verify
    lw   ra, INV_RA(sp)
    addi sp, sp, INV_FRAME
#endif
#endif
    ret
