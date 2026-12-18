/*
 * greyhound.ld — linker script for greyhound_v1 Doom port
 *
 * Memory map (from greyhound-ihp-v1/firmware/bsp/soc.h):
 *   flash  0x00000000  1 MB   execute-in-place NOR flash (code + rodata)
 *   sram   0x10000000  8 KB   on-chip SRAM (palette_map + hot data + hot code + stack)
 *   psram  0x20000000  2 MB   off-chip APS1604M PSRAM (.data, .bss, heap)
 *   fabric_code 0x50800000 1 MB  icache_fb code window (CODE_STORE=fabric): Pmod flash byte k = offset k
 *   fabric_data 0x50C00000 2 MB  fabric D$ data window (DATA_STORE=fabric): Pmod PSRAM, write-through
 *
 * Flash layout:
 *   0x00000000  .vectors   — CV32E40X vectored interrupt table (128 B = 32 × 4)
 *   0x00000080  .init      — _start startup code (__boot_address = 0x80)
 *   0x000000??  LMA of .sram_text
 *   …           .text      — engine + driver code
 *   …           .rodata    — string literals, tables, LMA of .data
 *   0x00060000  WAD_FLASH_OFFSET — stripped WAD appended by Makefile (4 MB flash)
 *
 * SRAM layout:
 *   0x10000000  .sram_data — palette_map[256] (NOLOAD, zeroed by start.S)
 *   …           .sram_text — hot statics, then hot functions, picked by sram_text.ld (copied from
 *                            flash by start.S; picked .bss is zeros in the image); gp-relative
 *   0x10002000  __stack_end — top of SRAM, stack grows down, >= __stack_min above .sram_text
 *
 * PSRAM layout:
 *   0x20000000  .data      — initialised globals (copied from flash by start.S)
 *   …           .bss       — zero-initialised globals (zeroed by start.S)
 *   __heap_start           — sbrk heap: screens (I_AllocLow), zone, newlib malloc
 *   __heap_end = 0x201FF000 — top of heap (leaves 4 KB margin)
 */

OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY {
    /* Makefile IMAGE_BASE (--defsym __image_base): image linked at that flash offset */
    flash  (rx)  : ORIGIN = DEFINED(__image_base) ? __image_base : 0, LENGTH = 1M
    sram   (rw)  : ORIGIN = 0x10000000, LENGTH = 8K
    psram  (rwx) : ORIGIN = 0x20000000, LENGTH = 2M
    fabric_code (rx) : ORIGIN = 0x50800000, LENGTH = 1M
    fabric_data (rw) : ORIGIN = 0x50C00000, LENGTH = 2M
}

__boot_address = ORIGIN(flash) + 0x80;

SECTIONS {

    /* ── Vector table: 32 × j instructions = 128 bytes ───────────── */
    .vectors ORIGIN(flash) : {
        KEEP(*(.vectors))
    } > flash

    /* ── Startup code at CV32E40X boot address ────────────────────── */
    .init __boot_address : {
        KEEP(*(.init))
    } > flash

    /* ── SRAM: palette_map (NOLOAD — zeroed by start.S, filled by I_SetPalette) */
    .sram_data (NOLOAD) : {
        . = ALIGN(4);
        _ssram_data = .;
        *(.sram_data)
        . = ALIGN(4);
        _esram_data = .;
    } > sram

    /* ── SRAM: kept across a restart through the reset vector (menu return flag); empty by default */
    .sram_noinit (NOLOAD) : {
        *(.sram_noinit)
    } > sram

    /* ── SRAM: hot data + code (start.S copies it from its flash LMA, then reads back).
     * Must precede .text/.data/.bss: an input section goes to the first rule that matches. */
    .sram_text : {
        . = ALIGN(4);
        _ssram_text = .;
        *(.sram_text.vectors)       /* IRQ_VEC=sram: 128 B-aligned vector table */
        *(.sram_text .sram_text.*)
        INCLUDE gen/sram_text.ld
        . = ALIGN(4);
        _esram_text = .;
    } > sram AT > flash
    _sisram_text = LOADADDR(.sram_text);

    /* GP at the SRAM start: palette_map and hot data take one-insn gp-relative accesses */
    __gp_reach = 0x800;     /* signed 12-bit offset: +-2 KB */
    __global_pointer$ = ORIGIN(sram) + __gp_reach;

    /* ── Fabric I-cache code window: code listed in fabric_text.ld (make CODE_STORE=fabric), image
     * doom-fabric.bin for the Pmod flash. Not in doom.bin; empty (dropped) by default. ─────────── */
    .fabric_text : {
        INCLUDE gen/fabric_text.ld
    } > fabric_code
    /* CODE_LOAD=copy: start.S copies the window code from main flash (_sifabric_text, --defsym) */
    PROVIDE(_sfabric_text = ADDR(.fabric_text));
    PROVIDE(_efabric_text = ADDR(.fabric_text) + SIZEOF(.fabric_text));
    /* icache_fb CODE_BITS (Makefile FAB_CODE_BITS, --defsym): the code must fit the window */
    PROVIDE(__fab_code_size = LENGTH(fabric_code));
    ASSERT(SIZEOF(.fabric_text) <= __fab_code_size, "fabric code exceeds the icache_fb code window (FAB_CODE_BITS)")

    /* Stack grows downward from top of SRAM */
    PROVIDE(__sram_reserve = 0);   /* handoff.mk --defsym: the top bytes hold the warm-restart records */
    __stack_end = ORIGIN(sram) + LENGTH(sram) - __sram_reserve;   /* handoff.mk */
    PROVIDE(__handoff_base = ORIGIN(sram) + LENGTH(sram));
    ASSERT(__stack_end <= __handoff_base, "SRAM: the stack reaches the handoff records (handoff.mk)")
    /* Stack floor above .sram_text (rvsim low-water: demo 1.8 KB) */
    __stack_min = 3K;
    ASSERT(_esram_text + __stack_min <= __stack_end, "SRAM: .sram_text leaves less than __stack_min for the stack")

    /* ── Code and read-only data. 256-aligned (XIP cache size): text_order.ld places hot
     * functions at cache residues relative to the section start. ─────────────────────── */
    .text : ALIGN(256) {
        . += __text_pad;    /* layout-sensitivity runs (make TEXT_PAD=n) */
        INCLUDE gen/text_order.ld
        *(.text .text.*)
        *(.text.handlers)
        . = ALIGN(4);
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
        . = ALIGN(4);
        _etext = .;
    } > flash

    /* ── Fabric D$ data window (make DATA_STORE=fabric): statics listed in fabric_data.ld /
     * fabric_bss.ld; fabric_data_init (start.S, called by fb_init after the cache-ready wait)
     * copies / zeroes them. Must precede .data/.bss; empty by default. ───────────────────── */
    .fabric_data : {
        _sfabric_data = .;
        INCLUDE gen/fabric_data.ld
        . = ALIGN(4);
        _efabric_data = .;
    } > fabric_data AT > flash
    _sifabric_data = LOADADDR(.fabric_data);
    .fabric_bss (NOLOAD) : {
        _sfabric_bss = .;
        INCLUDE gen/fabric_bss.ld
        . = ALIGN(4);
        _efabric_bss = .;
    } > fabric_data

    /* ── PSRAM: initialised data (copied from flash LMA = _sidata) ── */
    .data : {
        . = ALIGN(4);
        _sdata = .;
        *(.data .data.*)
        *(.sdata .sdata.2 .sdata.4 .sdata.*)
        . = ALIGN(4);
        _edata = .;
    } > psram AT > flash
    _sidata = LOADADDR(.data);

    /* ── PSRAM: zero-initialised data (zeroed by start.S) ─────────── */
    .bss (NOLOAD) : {
        . = ALIGN(4);
        _sbss = .;
        *(.bss .bss.*)
        *(.sbss .sbss.2 .sbss.4 .sbss.*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > psram

    /* ── Heap: _sbrk grows up from end of bss (I_ZoneBase carves the zone from it); in the
     * fabric data window after its bss when __data_store_fabric (--defsym, DATA_STORE=fabric) */
    __heap_slack = 0x1000;  /* reserve at the top for alignment slack */
    __heap_start = __data_store_fabric ? ALIGN(_efabric_bss, 8) : _ebss;
    __heap_end   = __data_store_fabric ? ORIGIN(fabric_data) + LENGTH(fabric_data) - __heap_slack
                                       : ORIGIN(psram) + LENGTH(psram) - __heap_slack;

    /* Discard unnecessary sections from newlib-nano */
    /DISCARD/ : {
        *(.eh_frame)
        *(.note*)
    }
}
