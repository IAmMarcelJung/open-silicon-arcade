/* SPDX-License-Identifier: Apache-2.0 */
/* wolf.ld - DI-OWAS Wolf3D: image (code, rodata, data pack, data) in the octal PSRAM, stack in SRAM1.
   PSRAM_SIZE covers 8 MB chips too (4 x 8 MB = 32 MB); the heap ends below the top 8 MB. */
MEMORY
{
    SRAM0 (rwx) : ORIGIN = 0x00000000, LENGTH = 16K
    PSRAM (rwx) : ORIGIN = 0x20000000, LENGTH = 24M
    SRAM1 (rw)  : ORIGIN = 0x80000000, LENGTH = 16K
}
ENTRY(_start)
SECTIONS
{
    .text.start :
    {
        KEEP(*(.text.start))
    } > PSRAM

    /* On-chip SRAM placement (pure software speed-up): hot code and data, copied from PSRAM by start.S.
       The function list comes from $(BUILD)/sram_text.ld (empty = default build, nothing moves).
       Before .text: the first matching input section rule wins. */
    .sram0 : ALIGN(4)
    {
        __sram0_start = .;
        INCLUDE sram_text.ld
        *(.sram0 .sram0.*)
        . = ALIGN(4);
        __sram0_end = .;
    } > SRAM0 AT > PSRAM
    __sram0_load = LOADADDR(.sram0);

    .text :
    {
        *(.text .text.*)
    } > PSRAM

    .rodata : ALIGN(4)
    {
        *(.rodata .rodata.* .srodata .srodata.*)
    } > PSRAM

    /* C++ static constructors (__libc_init_array, start.S) */
    .init_array : ALIGN(4)
    {
        PROVIDE_HIDDEN(__preinit_array_start = .);
        KEEP(*(.preinit_array))
        PROVIDE_HIDDEN(__preinit_array_end = .);
        PROVIDE_HIDDEN(__init_array_start = .);
        KEEP(*(SORT_BY_INIT_PRIORITY(.init_array.*) SORT_BY_INIT_PRIORITY(.ctors.*)))
        KEEP(*(.init_array .ctors))
        PROVIDE_HIDDEN(__init_array_end = .);
        PROVIDE_HIDDEN(__fini_array_start = .);
        KEEP(*(.fini_array .fini_array.* .dtors))
        PROVIDE_HIDDEN(__fini_array_end = .);
    } > PSRAM

    .pak : ALIGN(32)
    {
        KEEP(*(.pak))
    } > PSRAM

    .data : ALIGN(4)
    {
        *(.data .data.*)
        . = ALIGN(4);
        __global_pointer$ = . + 0x800;
        *(.sdata .sdata.*)
        . = ALIGN(4);
    } > PSRAM

    .sram0_bss (NOLOAD) : ALIGN(4)
    {
        __sram0_bss_start = .;
        *(.sram0_bss .sram0_bss.*)
        . = ALIGN(4);
        __sram0_bss_end = .;
    } > SRAM0

    .sram1_bss (NOLOAD) : ALIGN(4)
    {
        __sram1_bss_start = .;
        *(.sram1_bss .sram1_bss.*)
        . = ALIGN(4);
        __sram1_bss_end = .;
    } > SRAM1

    .bss (NOLOAD) : ALIGN(4)
    {
        __bss_start = .;
        *(.sbss .sbss.* .bss .bss.* COMMON)
        . = ALIGN(4);
        __bss_end = .;
    } > PSRAM

    __heap_start = ALIGN(__bss_end, 16);
    __heap_end   = ORIGIN(PSRAM) + LENGTH(PSRAM);
    __stack_top  = ORIGIN(SRAM1) + LENGTH(SRAM1);
    /* keep at least 3 KB for the stack above the SRAM1 data */
    ASSERT(__sram1_bss_end + 3072 <= __stack_top, "SRAM1: not enough room for the stack")
}
