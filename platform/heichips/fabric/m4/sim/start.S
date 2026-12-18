.section .text.start
.global _start
_start:
    li sp, 0x10020000
    la t0, __data_size
    la t1, __data_rom_start
    la t2, __data_ram_start
1:  beqz t0, 2f
    lw t3, 0(t1)
    sw t3, 0(t2)
    addi t1, t1, 4
    addi t2, t2, 4
    addi t0, t0, -4
    j 1b
2:  la t0, __bss_start
    la t1, __bss_end
3:  bge t0, t1, 4f
    sw zero, 0(t0)
    addi t0, t0, 4
    j 3b
4:  call main
5:  j 5b
