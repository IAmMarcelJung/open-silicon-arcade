/* exotiny.ld — FazyRV ExoTiny: code + rodata + .data image in flash (below the WAD), RAM = 8 MB PSRAM. */
OUTPUT_ARCH(riscv)
ENTRY(_start)

STACK_SIZE = 64K;

MEMORY {
    rom (rx)  : ORIGIN = 0x00000000, LENGTH = 0x00060000   /* WAD_FLASH_OFFSET */
    ram (rwx) : ORIGIN = 0x10000000, LENGTH = 8M
}

SECTIONS
{
    .text : {
        KEEP(*(.text.start))
        INCLUDE text_layout_gen.ld   /* hot functions at I$ residues (doom.mk TEXT_LAYOUT; empty: link order) */
        *(.text .text.*)
        *(.rodata .rodata.* .srodata .srodata.*)
        . = ALIGN(4);
    } > rom

    .data : {
        . = ALIGN(4);
        __data_start = .;
        *(.data .data.*)
        __global_pointer$ = . + 0x800;
        *(.sdata .sdata.*)
        . = ALIGN(4);
        __data_end = .;
    } > ram AT > rom
    __data_lma = LOADADDR(.data);

    .bss (NOLOAD) : {
        . = ALIGN(4);
        __bss_start = .;
        *(.sbss .sbss.* .bss .bss.* COMMON)
        . = ALIGN(4);
        __bss_end = .;
    } > ram

    __stack_top = ORIGIN(ram) + LENGTH(ram);
    __heap_start = __bss_end;
    __heap_end = __stack_top - STACK_SIZE;

    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
