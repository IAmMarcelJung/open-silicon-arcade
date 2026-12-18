/*
 * start.S — FazyRV ExoTiny reset code (BOOTADR 0, MTVAL 4).
 * CONF MIN has no CSRs and no traps: the word at 4 just hangs.
 */
    .section .text.start, "ax"
    .option norvc
    .global _start
_start:
    j reset
trap_hang:
    j trap_hang

reset:
    .option push
    .option norelax
    la gp, __global_pointer$
    .option pop
    la sp, __stack_top

    /* .data: ROM image -> RAM */
    la t0, __data_lma
    la t1, __data_start
    la t2, __data_end
1:  bgeu t1, t2, 2f
    lw t3, 0(t0)
    sw t3, 0(t1)
    addi t0, t0, 4
    addi t1, t1, 4
    j 1b

    /* .bss */
2:  la t0, __bss_start
    la t1, __bss_end
3:  bgeu t0, t1, 4f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 3b

4:  call main
5:  j 5b
