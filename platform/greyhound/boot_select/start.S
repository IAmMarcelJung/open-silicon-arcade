/* start.S — boot selector entry: SRAM stack, handoff latch (SEL_MENU), .data/.bss, cycle counter on, main.
 * No PSRAM, no vector use. */
#define CSR_MCOUNTINHIBIT 0x320

    .section .init, "ax"
    .global _start
_start:
    .option push
    .option norelax
    la   gp, __global_pointer$
    .option pop
    la   sp, __stack_end
#if CFG_SKIP_SAME
    /* fab_cfg_handoff words (fab_cfg.c: magic, hash, ~hash) */
    .equ HANDOFF_MAGIC_OFS, 0
    .equ HANDOFF_HASH_OFS, 4
    .equ HANDOFF_CHECK_OFS, 8
    /* Warm-restart handoff (common/fab_cfg.h): latch the record for this boot, clear it at once */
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
    csrw CSR_MCOUNTINHIBIT, zero    /* reset inhibits mcycle: cpu_cycles() needs it */
    la   a0, _sidata
    la   a1, _sdata
    la   a2, _edata
4:  bgeu a1, a2, 5f
    lw   t0, 0(a0)
    sw   t0, 0(a1)
    addi a0, a0, 4
    addi a1, a1, 4
    j    4b
5:  la   a0, _sbss
    la   a1, _ebss
1:  bgeu a0, a1, 2f
    sw   zero, 0(a0)
    addi a0, a0, 4
    j    1b
2:  call main
3:  j    3b
