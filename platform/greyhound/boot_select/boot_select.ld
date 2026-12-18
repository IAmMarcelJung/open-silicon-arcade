/* boot_select.ld — selector at flash 0 (cv32e40x boots at 0x80), data + stack in SRAM. */
OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    flash (rx) : ORIGIN = 0x00000000, LENGTH = DEFINED(__sel_size) ? __sel_size : 64K
    sram  (rw) : ORIGIN = 0x10000000, LENGTH = 8K
}

SECTIONS {
    /* No vectors (games set their own mtvec): zeros up to the boot address so the .bin starts at 0 */
    .reset 0 : { LONG(0); . = 0x80; } > flash
    .init 0x80 : { KEEP(*(.init)) } > flash
    .text : { *(.text .text.*) *(.rodata .rodata.* .srodata .srodata.*) } > flash
    .data : {
        . = ALIGN(4);
        _sdata = .;
        *(.data .data.* .sdata .sdata.*)
        . = ALIGN(4);
        _edata = .;
    } > sram AT > flash
    _sidata = LOADADDR(.data);
    .bss (NOLOAD) : {
        . = ALIGN(4);
        _sbss = .;
        *(.sbss .sbss.* .bss .bss.* COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > sram
    /* SEL_MENU: the latched warm-restart record (fab_cfg.c); not cleared by start.S */
    .sram_noinit (NOLOAD) : {
        *(.sram_noinit)
    } > sram
    __global_pointer$ = ORIGIN(sram) + 0x800;
    /* common/handoff.mk: the top __sram_reserve bytes hold the records shared with the games */
    PROVIDE(__sram_reserve = 0);   /* handoff.mk --defsym: the top bytes hold the warm-restart records */
    __stack_end = ORIGIN(sram) + LENGTH(sram) - __sram_reserve;
    PROVIDE(__handoff_base = ORIGIN(sram) + LENGTH(sram));
    ASSERT(__stack_end <= __handoff_base, "SRAM: the stack reaches the handoff records (handoff.mk)")
}
