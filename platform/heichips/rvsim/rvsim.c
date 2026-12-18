// rvsim.c — RV32IMAC + Zcb/Zcmp + Zba/Zbb/Zbs + Zicsr emulator of the Greyhound board
// memory map, for running firmware images (doom-full.bin, psram_test.bin) offline.
// Code runs from flash, SRAM or the fabric. Models: 4 MB XIP flash (8x32 B direct-mapped cache),
// 8 KB SRAM, 2 MB APS1604M PSRAM behind EF_PSRAM_CTRL (aliasing, mode registers, SPI/QSPI/QPI chip
// state), EF_UART TX, fabric config, vga_framebuffer_periph framebuffer (CPU_IF), fabric I-cache (-I).
// Cycle counts are estimates from the controller RTL (see COST_*), not exact.
// Unmapped accesses raise access faults like the SoC's error slave.
#include <inttypes.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// ── Memory map ──────────────────────────────────────────────────────
#define FLASH_BASE      0x00000000u
#define FLASH_WINDOW    0x01000000u
#define FLASH_SIZE      (4u << 20)
#define SRAM_BASE       0x10000000u
#define SRAM_SIZE       (8u << 10)
#define PSRAM_BASE      0x20000000u
#define PSRAM_WINDOW    0x01000000u
#define PSRAM_SIZE      (2u << 20)
#define PSRAM_CFG_BIT   23
#define UART_BASE       0x30000000u
#define UART_WINDOW     0x00010000u
#define FCFG_BASE       0x40000000u
#define FCFG_WINDOW     0x00000100u
#define FABRIC_BASE     0x50000000u
#define FABRIC_WINDOW   0x01000000u

// EF_UART registers (offsets).
#define UART_TXDATA     0x0004u
#define UART_RIS        0xFF08u
#define UART_RIS_TX_OK  0x5u   // TXE | TXB

// Fabric config registers (offsets).
#define FCFG_XIF_OR_PERIPH 0x0u
#define FCFG_BUSY          0x4u
#define FCFG_BITSTREAM     0x8u

// vga_framebuffer_periph: CPU ADDR[14:2] -> 7 x 1024-word SRAMs, 160x120 bytes shown.
#define FAB_ADDR_MASK   0x7FFFu
#define FAB_SRAM_WORDS  1024u
#define FAB_NUM_SRAM    7u
#define FAB_MEM_SIZE    (FAB_NUM_SRAM * FAB_SRAM_WORDS * 4u)
#define FB_W            160
#define FB_H            120
#define FB_SCALE        4
#define FB_RED_LSB      7
#define FB_GREEN_LSB    6
#define FB_RED_SH       4
#define FB_GREEN_SH     2
#define FB_CH_MASK      3u
#define PPM_MAX         255u

// EF_PSRAM_CTRL config register bits (address bit = register).
#define PCFG_RD_CMD    8
#define PCFG_WR_CMD    9
#define PCFG_EQPI_CMD  10
#define PCFG_XQPI_CMD  11
#define PCFG_WAIT      12
#define PCFG_MODE      13
#define PCFG_ENTER     14
#define PCFG_EXIT      15
#define PMODE_QSPI     1u
#define PMODE_QPI      2u
#define CMD_READ       0x03u
#define CMD_WRITE      0x02u
#define CMD_QREAD      0xEBu
#define CMD_QWRITE     0x38u
#define CMD_ENTER_QPI  0x35u
#define CMD_EXIT_QPI   0xF5u
#define CMD_RESET_EN   0x66u
#define CMD_RESET      0x99u
#define QREAD_WAIT     6u
#define GARBAGE        0xDEADBEEFu

// ── Cycle model (RTL bus trace, firmware/mem_bench, 2026-11-13) ──────
// Fetches and data accesses share one OBI path with 1 transaction in flight: each one
// costs COST_BUS (grant + response) plus the slave's wait states. The core fetches aligned
// words (two C insns per fetch; a 32-bit insn across a word boundary needs two). A taken
// branch/jump wastes the already-issued fetch of the word after it (OBI can't cancel it);
// a taken C branch in the upper word half wastes two (branch resolves in EX, its word is
// used up, so the prefetcher issues one more). C fetch rules: RTL fetch set, 2026-11-15.
#define COST_BUS         2u
#define COST_MULH        3u     // extra: 4-cycle MULH* (cv32e40x_mult.sv ALBL..AHBH)
#define COST_DIV_BASE    2u     // extra beyond clz(divisor): cv32e40x_div.sv IDLE, FINISH, cnt+1
#define COST_ZCMP_MV     1u     // cm.mvsa01/mva01s: second micro-op
#define BR_UPPER_WASTE   2u
#define XIP_LINES        8u     // greyhound_soc.sv EF_QSPI_XIP_CTRL NUM_LINES (rev2: 16, -L)
#define XIP_LINES_MAX    4096u
#define XIP_LINE         32u    // LINE_SIZE
#define XIP_FILL_BASE    28u    // EF datasheet: fill = 28 + 4 * LINE_SIZE
#define XIP_FILL_PER_B   4u
#define COST_XIP_MISS    (XIP_FILL_BASE + XIP_FILL_PER_B * XIP_LINE)
#define PSRAM_SCK_CLK    2u     // sck = clk/2
#define COST_PSRAM_OVH   5u     // grant -> ce_n low + ce_n high -> rvalid

// -I: fabric I-cache (bringup designs/greyhound/icache_fb) at FABRIC_BASE. Costs = whole transfer
// (grant + REQ->RVALID), like COST_BUS; full-chip RTL: hit REQ->RVALID 2, 32 B line miss 161.
#define ICF_CODE_BIT     0x00800000u   // ADDR[23]: code window = store[CODE_BASE + offset]
#define ICF_CODE_SIZE    (1u << 20)    // CODE_BITS
#define ICF_CTRL_BIT     0x00400000u   // ADDR[22]: R [0] ready, W [0] invalidate all
#define ICF_READY        0x1u          // status: tags cleared, Pmod init done
#define ICF_BUSY         0x2u          // status: memory engine busy
#define ICF_WBUF_EMPTY   0x4u          // status: D$ write buffer drained
#define ICF_INVAL        0x1u          // ctrl: invalidate I$
#define ICF_DINVAL       0x2u          // ctrl: invalidate D$ (-V)
#define ICF_REG_MASK     0xFFFCu       // register word offset in the ctrl block
#define ICF_REG_CTRL     0x0u          // ctrl (W) / status (R)
#define ICF_REG_MARK     0x4u          // FRAME_MARK: a write toggles a pin (counted)
#define ICF_SIZE         8192u
#define ICF_LINE         32u
#define ICF_WAYS         1u
#define ICF_HIT          3u
#define ICF_MISS         162u
// Option list fields: -I size,line,ways,hit,miss[,code_base[,first]]; -i ...,hit[,miss]; -d see below.
enum { COPT_SIZE, COPT_LINE, COPT_WAYS, COPT_HIT, COPT_MISS, ICF_BASE, ICF_FIRST, ICF_ARGS_MAX };
#define ICF_ARGS_MIN     ICF_BASE

// Chip-revision what-ifs. -i: hard I-cache in front of flash (miss default = hit + XIP-style fill).
// -d: PSRAM data cache; line fill/write-back priced like the controller's current mode (QPI burst,
// sck = clk/2) unless given; policy wb (write-back + allocate), wt (write-through), wbna (write-back,
// no write-allocate); write buffer of N entries; dirty victims are posted after the line fill.
// wc: write combining, a word write joins the youngest posted write that has not started yet when
// both are in the same line and their bytes touch (one PSRAM burst), wc cycles per added byte.
// -2: parallel I/D ports: fetches overlap data/exec, up to PF_WORDS words ahead of the core.
#define HIC_ARGS_MIN     COPT_MISS
#define HIC_ARGS_MAX     ICF_BASE
enum { DC_POLICY = COPT_HIT + 1, DC_WBUF, DC_FILL, DC_WLINE, DC_WWORD, DC_FIRST, DC_WC, DC_ARGS_MAX };
#define DC_ARGS_MIN      DC_FILL
enum { DC_WB, DC_WT, DC_WBNA, DC_POLICY_N };   // write-back + allocate, write-through, write-back no-allocate
static const char *const dc_policy_name[DC_POLICY_N] = {"wb", "wt", "wbna"};
#define DC_COST_AUTO     0u            // fill/wline/wword: price from the PSRAM mode
#define WBUF_MAX         64u
#define RANGE_ARGS       2u            // lo,hi
// -W FILE ("lo hi" per line, PSRAM addresses): those PSRAM data live in fabric SRAM, -w cycles each.
#define FRAM_MAX         4096u
#define FRAM_COST        3u
#define FRAM_LINE_LEN    256
#define PF_WORDS         2u            // cv32e40x alignment buffer: words fetched ahead
#define CORE_MIN_CYC     1u            // -2: an insn takes >= 1 cycle once fetched

// ── RISC-V encodings ────────────────────────────────────────────────
enum {
    OP_LOAD = 0x03, OP_MISC_MEM = 0x0F, OP_IMM = 0x13, OP_AUIPC = 0x17, OP_STORE = 0x23,
    OP_AMO = 0x2F, OP_OP = 0x33, OP_LUI = 0x37, OP_BRANCH = 0x63, OP_JALR = 0x67,
    OP_JAL = 0x6F, OP_SYSTEM = 0x73, OP_CCX = 0x5B,   // custom-2: FazyRV CCX (fabric unit, -xc)
};
enum {
    AMO_ADD = 0x00, AMO_SWAP = 0x01, AMO_LR = 0x02, AMO_SC = 0x03, AMO_XOR = 0x04, AMO_OR = 0x08,
    AMO_AND = 0x0C, AMO_MIN = 0x10, AMO_MAX = 0x14, AMO_MINU = 0x18, AMO_MAXU = 0x1C,
};
enum {
    EXC_INSN_FAULT = 1, EXC_ILLEGAL = 2, EXC_LOAD_FAULT = 5, EXC_STORE_FAULT = 7, EXC_ECALL_M = 11,
};
enum {
    CSR_MSTATUS = 0x300, CSR_MISA = 0x301, CSR_MIE = 0x304, CSR_MTVEC = 0x305,
    CSR_MCOUNTINHIBIT = 0x320, CSR_MSCRATCH = 0x340, CSR_MEPC = 0x341, CSR_MCAUSE = 0x342,
    CSR_MTVAL = 0x343, CSR_MIP = 0x344, CSR_MCYCLE = 0xB00, CSR_MINSTRET = 0xB02,
    CSR_MCYCLEH = 0xB80, CSR_MINSTRETH = 0xB82, CSR_CYCLE = 0xC00, CSR_INSTRET = 0xC02,
    CSR_CYCLEH = 0xC80, CSR_INSTRETH = 0xC82, CSR_MHARTID = 0xF14,
};
#define MSTATUS_MIE      (1u << 3)
// cv32e40x CLINT mode (greyhound_soc.sv: irq = {11'b0, uart0_irq, fabric_irq_i[3:0], 16'b0}): platform
// irq k -> mcause k, highest id first, vectored mtvec = base + 4 * id.
#define IRQ_MASK         0xFFFF0888u   // cv32e40x_pkg IRQ_MASK (writable mie bits)
#define IRQ_FABRIC_LSB   16u
#define IRQ_ID_MAX       31u
#define MCAUSE_IRQ       0x80000000u
#define MTVEC_VECTORED   0x1u
#define NO_EVENT         UINT64_MAX
#define MSTATUS_MPIE     (1u << 7)
#define MCOUNTINHIBIT_RESET 0x5u   // cv32e40x: mcycle + minstret inhibited
#define MCOUNTINHIBIT_CY    0x1u
#define MCOUNTINHIBIT_IR    0x4u
#define MTVEC_MODE_MASK  0x3u
#define INSN_WFI         0x10500073u
#define INSN_MRET        0x30200073u
#define INSN_ECALL       0x00000073u
#define INSN_EBREAK      0x00100073u
#define INSN_LEN_MASK    0x3u
#define INSN_32BIT       0x3u
#define INSN_LEN         4u
#define INSN_C_LEN       2u
#define HALF_MASK        0xFFFFu
#define HALF_BITS        16u
#define WORD_MASK        0x3u
#define REG_RA           1
#define REG_SP           2
#define REG_S0           8
#define REG_S1           9
#define REG_A0           10
#define REG_A1           11
#define F3_MASK          0x7u
#define OPCODE_MASK      0x7Fu
#define REG_MASK         0x1Fu
#define F3_SLL           1u
#define F3_SRL           5u
#define F3_W             2u
#define BRANCH_F3_OK     0xF3u  // legal f3 bitmap: beq bne blt bge bltu bgeu
#define LOAD_F3_OK       0x37u  // lb lh lw lbu lhu
#define STORE_F3_MAX     2u
#define AMO_F5_SHIFT     27
// funct7 (OP) / imm[11:5] (OP-IMM shifts) groups incl. Zba/Zbb/Zbs.
#define F7_BASE          0x00u
#define F7_MULDIV        0x01u
#define F7_ZEXTH         0x04u
#define F7_MINMAX        0x05u
#define F7_SHADD         0x10u
#define F7_BSET          0x14u
#define F7_ALT           0x20u
#define F7_BCLR          0x24u
#define F7_ROT           0x30u
#define F7_BINV          0x34u
#define ZKEY(f7, f3)     (((f7) << 3) | (f3))
// Zbb unary ops (OP-IMM f3=1, f7=F7_ROT): rs2 field selects.
#define UN_CLZ           0u
#define UN_CTZ           1u
#define UN_CPOP          2u
#define UN_SEXTB         4u
#define UN_SEXTH         5u
#define ORCB_SHAMT       7u     // orc.b = f7 F7_BSET, shamt 7
#define REV8_SHAMT       24u    // rev8 (RV32) = f7 F7_BINV, shamt 24
#define SHAMT_MASK       0x1Fu
#define XLEN             32u
#define BYTE_MASK        0xFFu
#define BYTE_BITS        8u

// ── State ───────────────────────────────────────────────────────────
static uint8_t flash[FLASH_SIZE], sram[SRAM_SIZE], psram[PSRAM_SIZE], fab[FAB_MEM_SIZE];
static uint32_t x[32], pc;
static uint32_t csr_mstatus, csr_mie, csr_mtvec, csr_mscratch, csr_mepc, csr_mcause, csr_mtval;
static uint32_t csr_mcountinhibit = MCOUNTINHIBIT_RESET;
static uint64_t mcycle, minstret, cycles, insns;
static uint64_t step_start;   // cycles when the current insn's step began (mcycle catches up at its end)
static uint32_t xip_tag[XIP_LINES_MAX], xip_lines = XIP_LINES;
static bool xip_valid[XIP_LINES_MAX];
static uint32_t lr_addr;
static bool lr_valid;

// Prefetch buffer: last fetched aligned word (sequential code reuses it).
static uint32_t fbuf_word;
static bool fbuf_valid;
static unsigned cur_len = INSN_LEN;   // length of the executing insn

// PSRAM controller + chip.
static uint32_t pc_rd = CMD_READ, pc_wr = CMD_WRITE, pc_eqpi = CMD_ENTER_QPI, pc_xqpi = CMD_EXIT_QPI;
static uint32_t pc_wait, pc_mode;
static bool pc_enter, pc_exit, chip_qpi, chip_reset_en;

// Fabric.
static uint32_t fab_periph, bitstream_words;
static bool fab_dirty;

// Cycles by cause (also per address with -P).
typedef enum { C_FETCH, C_XIP, C_PSRAM, C_SRAM, C_FLASHD, C_PERIPH, C_EXEC, C_ICF, C_FRAM, C_FDATA, C_SLEEP, CAUSE_N } cause_t;
static const char *const cause_name[CAUSE_N] = {"fetch", "xip_miss", "psram", "sram", "flash_data",
                                                "periph", "exec", "icache_miss", "fabric_ram",
                                                "fabric_data", "sleep"};

// Set-associative LRU cache (tags only; data stays in the backing arrays).
typedef struct {
    uint32_t line, ways, sets;
    uint32_t *tag;      // line number per [set][way]
    uint64_t *stamp;    // last use per [set][way], 0 = invalid
    bool *dirty;
    uint64_t tick, hits, misses, writebacks;
    // Early restart: line fill_ln streams in from its critical word (fill_crit at fill_t0, one word
    // per fill_step) until fill_end.
    uint32_t fill_ln, fill_crit, fill_step;
    uint64_t fill_t0, fill_end;
} cache_t;

// -I fabric I-cache: code window (and -Y flash range) fetched through it.
static cache_t icf;
static bool icf_on;
static uint32_t icf_hit = ICF_HIT, icf_miss = ICF_MISS, icf_first, icf_base, icf_alias_lo, icf_alias_hi;
static uint64_t fab_busy;   // fabric memory engine (Pmod) busy until
// -A cost[,mode]: a new fill on the fabric engine aborts the streaming tail of the last early-restart
// line fill (burst ends after cost cycles; that line is dropped: valid only once complete).
enum { ABORT_ANY, ABORT_DATA_OVER_CODE, ABORT_MODE_N };
enum { ABORT_COST, ABORT_MODE, ABORT_ARGS_MAX };
static bool abort_on;
static uint32_t abort_cost, abort_mode;
static cache_t *tail_c;       // cache whose line tail ends the engine's timeline (NULL: none)
static uint32_t tail_ln;
static uint64_t tail_end, st_aborts, st_abort_saved;
// -Z: a store waits while an early-restart line stream runs on the fabric engine (icache_fb RTL), then posts.
static bool store_stream_stall;
static uint64_t st_store_stream_stall;
static uint8_t *icf_store;

// -i hard flash I-cache, -d PSRAM D-cache (+ write buffer on the PSRAM busy timeline), -2 ports.
static cache_t hic, dc;
static bool hic_on, dc_on, par_ports;
static uint32_t dc_pol;
static uint32_t hic_hit, hic_miss, dc_hit, dc_wbuf, dc_fill, dc_wline, dc_wword;
static uint32_t dc_first, dc_wc;
static uint64_t psram_busy, wbuf_done[WBUF_MAX], st_wbuf_stall, st_dc_rd, st_dc_rd_miss;
static uint64_t wbuf_start[WBUF_MAX], st_wbuf_drain, st_wbuf_posted, st_wbuf_merged;
static uint32_t wbuf_lo[WBUF_MAX], wbuf_hi[WBUF_MAX];   // byte range [lo, hi) of each posted write
static uint64_t *dc_busy = &psram_busy;   // -J: the fabric engine (fabric D-cache what-if)
static cause_t dc_cause = C_PSRAM;      // -V: the D-cache serves the fabric data window
static uint64_t st_frame_marks, st_irqs;        // icache_fb FRAME_MARK writes
static FILE *mark_f;          // -M: cycle of every FRAME_MARK write (any fabric design, +0x400004) + counters
static bool in_wasted;        // a wasted fetch is on the bus (XIP misses it causes are counted apart)
static uint64_t st_xip_miss_wasted;
static void mark_log(void);
// Misaligned data accesses that cross a word: the core issues two bus transactions (silicon: PSRAM lw +29 clk,
// SRAM +2). -N: old model (one transaction). Counted per region; -U FILE: count per pc.
enum { MIS_FLASH, MIS_SRAM, MIS_PSRAM_LD, MIS_PSRAM_ST, MIS_OTHER, MIS_N };
#define MIS_PC_SLOTS 8192u
#define WORD_BYTES   4u
#define MIS_PSRAM_OVERLAP 4u   // silicon mem_bench P MIS: the 2nd PSRAM transaction's handshake overlaps the 1st
static bool mis_single;
static uint64_t st_mis[MIS_N];
static FILE *mis_f;
static uint32_t mis_pc[MIS_PC_SLOTS];
static uint64_t mis_pc_n[MIS_PC_SLOTS];
static uint32_t fdw_base, fdw_size;     // -V fabric data window (absolute), its Pmod PSRAM store
static uint8_t *fdw_store;
static uint32_t fram_lo[FRAM_MAX], fram_hi[FRAM_MAX], fram_n, fram_cost = FRAM_COST;
static unsigned wbuf_head, wbuf_n;
static uint64_t if_free, seq_from, pf_used[PF_WORDS];
static unsigned pf_i;
static uint64_t exec_start;   // cycles when the current insn was fetched
static uint64_t cause_cyc[CAUSE_N];

// Stats.
static uint64_t st_xip_miss, st_psram_rd, st_psram_wr, st_psram_cycles, st_fab_wr, st_fab_drop;
static uint64_t st_psram_bad, st_psram_cmds, st_uart_chars;
static uint64_t st_fetch_words, st_c_insns, st_sram_insns;
static uint64_t st_ibus, st_dbus;   // bus transactions: fetches (incl. wasted), data

// -B: tb bus monitor windows (tb/greyhound_soc_tb): a store of {WIN_MAGIC, open, id} opens/closes
// window id; on close print cycles, fetches, data accesses, flash fills, PSRAM transfers.
#define WIN_MAGIC     0xB0B0u
#define WIN_MAGIC_SH  16
#define WIN_OPEN_BIT  8
#define WIN_ID_MASK   0xFFu
static bool busmon, win_open;
static uint32_t win_id;
static uint64_t win_cyc, win_ibus, win_dbus, win_xip, win_psram;
static uint32_t st_min_sp = UINT32_MAX, st_psram_hi;

// -P FILE: cycles per instruction address (halfword slots: flash code window + SRAM),
// counted from -S start_ms on.
#define PROF_GRAN        2u
#define PROF_FLASH       (1u << 20)
#define PROF_SLOTS_FLASH (PROF_FLASH / PROF_GRAN)
#define PROF_SLOTS_SRAM  (SRAM_SIZE / PROF_GRAN)
#define PROF_CODE_WIN    (FABRIC_BASE + ICF_CODE_BIT)   // -I code window pcs, at their VMA
#define PROF_SLOTS       (PROF_SLOTS_FLASH + PROF_SLOTS_SRAM + ICF_CODE_SIZE / PROF_GRAN)
#define PROF_NONE        UINT32_MAX
static uint64_t *prof;
static uint64_t prof_start;   // also the -D start

// -D FILE: PSRAM data accesses per (insn pc, address granule) from -S start_ms on (reads, writes,
// cycles) for tools/rvsim/dhist.py; FILE.psram = PSRAM image at the end (zone heap walk).
#define DHIST_GRAN_SH  4                 // 16 B granules (-g bytes)
#define DHIST_GRAN_MAX 12
#define DHIST_SIZE     (1u << 22)        // hash slots
#define DHIST_PROBES   64u
#define DHIST_HASH_PC  2654435761u
#define DHIST_HASH_G   40503u
typedef struct {
    uint32_t pc, gran, rd, wr;
    uint64_t cyc;
} dhist_t;
static dhist_t *dhist;
static unsigned dhist_gran_sh = DHIST_GRAN_SH;
static uint64_t dhist_lost;

// -K ADDR -H FILE: at each -m marker hit, hash of the fabric framebuffer keyed by the word
// at ADDR (e.g. gametic) at the previous hit = which game tic that frame shows.
#define FNV_OFFSET 2166136261u
#define FNV_PRIME  16777619u
static uint32_t key_addr = UINT32_MAX, prev_key;
static bool prev_key_valid;
static FILE *hash_f;
// -k FILE (with -F): also dump <frame_dir>/key_<key>.ppm at hits whose key is listed in FILE
// (first number per line, so a -H file works too).
#define DUMP_KEYS_MAX 65536u
#define KEY_PATH_LEN  512
static uint32_t dump_keys[DUMP_KEYS_MAX];
static unsigned dump_keys_n;
static const char *dump_dir;

// -m ADDR: timestamps (cycles) of every fetch of that PC, e.g. once per frame.
#define MARK_MAX 100000u
static uint32_t mark_pc = UINT32_MAX;
static uint64_t mark_at[MARK_MAX];
static unsigned mark_n;
static bool quiet;

// -R FILE: one record per taken control transfer = the run of sequential insns before it
// (start pc, end pc exclusive), cycles in [-S start_ms, -E end_ms). For common/tools/layout_eval.c.
#define TRACE_REC_WORDS 2u
static FILE *trace_f;
static uint64_t trace_lo, trace_hi = UINT64_MAX;
static uint32_t run_start;
static bool run_valid;

static void warn(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "rvsim: ");
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}

static bool in(uint32_t a, uint32_t base, uint32_t size)
{
    return a - base < size;
}

static void charge(cause_t c, uint32_t n)
{
    cycles += n;
    cause_cyc[c] += n;
}

// ── -x: FazyRV ExoTiny timing (HeiChips 2025) ───────────────────────
// Exact per-class fetch-to-fetch cycles from the RTL trace of FazyRV ExoTiny (CHUNKSIZE 4, CONF MIN,
// heichips/fazy_bench K_ISA/K_COL/K_SPAN/K_MUL, 2026-11-17). Every insn = one uncached QSPI word fetch
// (wb_qspi_mem: IDLE + 8 addr/mode + 4 dummy + 8 data + ACK) + 4-bit serial execute; a load/store adds one
// QSPI transaction on the same bus. Flash (continuous read) and PSRAM reads cost the same. No overlap.
#define EXO_FETCH        22u   // ROM word read, continuous-read mode
#define EXO_ALU          9u    // add/sub/logic/lui/auipc: 31 total
#define EXO_CTRL         17u   // branch (taken or not), jal, jalr, slt/sltu/slti/sltiu: 39 total
#define EXO_SHR_BASE     18u   // srl/sra(i): 40 + shamt/4
#define EXO_SHL_BASE     26u   // sll(i): 48 - shamt/4
#define EXO_SH_STEP      4u    // shamt per cycle step (4-bit chunks)
#define EXO_LD_EXEC      17u   // load: 61 + 2 * byte offset = 22 fetch + 17 + 22 data
#define EXO_LD_ALIGN     2u    // per byte of address offset (result shifted down by nibbles)
#define EXO_RD           22u   // QSPI read transaction (RAM 0Bh or ROM continuous)
#define EXO_ST_EXEC      17u   // store: 39 + write transaction
#define EXO_WR_B         12u   // RAM write 38h: 1 + 2 cmd + 6 addr + 2 data + ack
#define EXO_WR_H         14u
#define EXO_WR_W         18u
#define EXO_IO           1u    // wb_regs access: acked the next cycle (store 40 total)
#define EXO_CSR          17u   // [A] CONF MIN has no CSRs; stands in for a CCX tick read
#define EXO_CCX_MUL      71u   // CCX sel0 MUL low 32: fetch-to-fetch 70..72 (heichips/m4 unit bench, RTL)
#define EXO_CCX_FIXMUL   87u   // CCX sel1 FIXMUL (a*b)>>16: fetch-to-fetch 86..88 (RTL)
#define EXO_CCX_FIXSHIFT 16u
#define EXO_BAD          31u   // [A] insns ExoTiny lacks (C, M, A): counted, charged as ALU
#define EXO_SHAMT_MASK   0x1Fu
#define EXO_F3_SLT       2u
#define EXO_F3_SLTU      3u
#define EXO_F7_MULDIV    1u
#define EXO_F3_B         0u
#define EXO_F3_H         1u
static int32_t sx(uint32_t v, unsigned bits);
// -C file: "addr name" lines; executions of each pc from -S on, reported per -m marker hit (calls per frame).
#define CALLS_MAX        64u
#define CALLS_NAME_LEN   64u
static uint32_t calls_pc[CALLS_MAX], calls_n;
static uint64_t calls_cnt[CALLS_MAX];
static char calls_name[CALLS_MAX][CALLS_NAME_LEN];
#define CALLER_SLOTS     8192u   // open-addressed (function, ra) histogram
#define CALLER_HASH      2654435761u
static uint32_t caller_ra[CALLER_SLOTS], caller_fn[CALLER_SLOTS];
static uint64_t caller_cnt[CALLER_SLOTS];
static const char *calls_out;

static void caller_add(unsigned k, uint32_t ra)
{
    uint32_t h = ((ra ^ k) * CALLER_HASH) % CALLER_SLOTS;
    for (unsigned n = 0; n < CALLER_SLOTS; n++, h = (h + 1u) % CALLER_SLOTS) {
        if (!caller_cnt[h]) {
            caller_ra[h] = ra;
            caller_fn[h] = k;
        }
        if (caller_ra[h] == ra && caller_fn[h] == k) {
            caller_cnt[h]++;
            return;
        }
    }
}
static bool exo_on, exo_uart_log, exo_ccx;   // exo_ccx: -xc, opcode 0x5B = m4 multiply unit
static bool exo_tic;   // -xt: GPI[5:0] = m4 fabric tic counter (m4/rtl/tic_counter.sv)
static int exo_uart_last;   // last UART char (-xu logs it with the cycle count after its store)
static uint64_t st_exo_bad, st_exo_mem_rd, st_exo_mem_wr, st_exo_io;

// Data address is in one of the QSPI memories (flash, SRAM and PSRAM windows all map to QSPI on ExoTiny)?
static bool exo_map;
static bool exo_is_mem(uint32_t ea)
{
    if (exo_map)
        return !(ea & (0x80000000u | 0x40000000u | 0x20000000u));   // -X: QSPI ROM/RAM
    return in(ea, FLASH_BASE, FLASH_WINDOW) || in(ea, SRAM_BASE, SRAM_SIZE) || in(ea, PSRAM_BASE, PSRAM_WINDOW);
}

// Charge one executed insn (a, b = rs1/rs2 values before it ran). Replaces all other timing models.
static void exo_charge(uint32_t insn, unsigned len, uint32_t a, uint32_t b)
{
    uint32_t op = insn & OPCODE_MASK, f3 = (insn >> 12) & F3_MASK, f7 = insn >> 25;
    charge(C_FETCH, EXO_FETCH);
    if (len != INSN_LEN) {
        st_exo_bad++;
        charge(C_EXEC, EXO_BAD - EXO_FETCH);
        return;
    }
    switch (op) {
    case OP_JAL: case OP_JALR: case OP_BRANCH: charge(C_EXEC, EXO_CTRL); return;
    case OP_LOAD: {
        uint32_t ea = a + (uint32_t)sx(insn >> 20, 12);
        charge(C_EXEC, EXO_LD_EXEC + EXO_LD_ALIGN * (ea & (WORD_BYTES - 1u)));
        if (exo_is_mem(ea)) {
            st_exo_mem_rd++;
            charge((exo_map ? !(ea & 0x10000000u) : in(ea, FLASH_BASE, FLASH_WINDOW)) ? C_FLASHD : C_PSRAM, EXO_RD);
        } else {
            st_exo_io++;
            charge(C_PERIPH, EXO_IO);
        }
        return;
    }
    case OP_STORE: {
        uint32_t ea = a + (uint32_t)sx(((insn >> 25) << 5) | ((insn >> 7) & 0x1Fu), 12);
        charge(C_EXEC, EXO_ST_EXEC);
        if (exo_is_mem(ea)) {
            st_exo_mem_wr++;
            charge(C_PSRAM, f3 == EXO_F3_B ? EXO_WR_B : f3 == EXO_F3_H ? EXO_WR_H : EXO_WR_W);
        } else {
            st_exo_io++;
            charge(C_PERIPH, EXO_IO);
        }
        return;
    }
    case OP_IMM: case OP_OP: {
        if (op == OP_OP && f7 == EXO_F7_MULDIV) {
            st_exo_bad++;
            charge(C_EXEC, EXO_BAD - EXO_FETCH);
            return;
        }
        uint32_t sh = (op == OP_IMM ? insn >> 20 : b) & EXO_SHAMT_MASK;
        if (f3 == F3_SLL)
            charge(C_EXEC, EXO_SHL_BASE - sh / EXO_SH_STEP);
        else if (f3 == F3_SRL)
            charge(C_EXEC, EXO_SHR_BASE + sh / EXO_SH_STEP);
        else
            charge(C_EXEC, f3 == EXO_F3_SLT || f3 == EXO_F3_SLTU ? EXO_CTRL : EXO_ALU);
        return;
    }
    case OP_SYSTEM: charge(C_EXEC, EXO_CSR); return;
    case OP_CCX: charge(C_EXEC, ((f3 & 1u) ? EXO_CCX_FIXMUL : EXO_CCX_MUL) - EXO_FETCH); return;
    case OP_AMO: st_exo_bad++; /* fall through */
    default: charge(C_EXEC, EXO_ALU); return;
    }
}

// ── XIP flash ───────────────────────────────────────────────────────
static void xip_touch(uint32_t a)
{
    uint32_t line = a / XIP_LINE, idx = line % xip_lines;
    if (!xip_valid[idx] || xip_tag[idx] != line) {
        xip_valid[idx] = true;
        xip_tag[idx] = line;
        charge(C_XIP, COST_XIP_MISS);
        st_xip_miss++;
        st_xip_miss_wasted += in_wasted;
    }
}

// ── Caches ──────────────────────────────────────────────────────────
static void cache_init(cache_t *c, const char *what, uint32_t size, uint32_t line, uint32_t ways)
{
    if (!size || !ways || line < INSN_LEN || (line & (line - 1u)) || size % (line * ways)) {
        warn("%s: bad geometry %u B, %u B lines, %u ways", what, size, line, ways);
        exit(2);
    }
    c->line = line;
    c->ways = ways;
    c->sets = size / (line * ways);
    c->tag = calloc(c->sets * ways, sizeof *c->tag);
    c->stamp = calloc(c->sets * ways, sizeof *c->stamp);
    c->dirty = calloc(c->sets * ways, sizeof *c->dirty);
    if (!c->tag || !c->stamp || !c->dirty) {
        perror(what);
        exit(2);
    }
}

static void cache_invalidate(cache_t *c)
{
    memset(c->stamp, 0, (size_t)c->sets * c->ways * sizeof *c->stamp);
}

// Hit: true. Miss: with alloc the LRU (or an invalid) way takes the line (*wb = it held a dirty
// line), false. dirty marks the hit or allocated line.
static bool cache_access_d(cache_t *c, uint32_t a, bool dirty, bool alloc, bool *wb)
{
    uint32_t ln = a / c->line, base = (ln % c->sets) * c->ways, victim = base;
    c->tick++;
    *wb = false;
    for (uint32_t k = base; k < base + c->ways; k++) {
        if (c->stamp[k] && c->tag[k] == ln) {
            c->stamp[k] = c->tick;
            c->dirty[k] |= dirty;
            c->hits++;
            return true;
        }
        if (c->stamp[k] < c->stamp[victim])
            victim = k;
    }
    c->misses++;
    if (!alloc)
        return false;
    *wb = c->stamp[victim] && c->dirty[victim];
    c->writebacks += *wb;
    c->tag[victim] = ln;
    c->stamp[victim] = c->tick;
    c->dirty[victim] = dirty;
    return false;
}

// -O step[,wrap]: early restart words arrive step cycles apart; without wrap the line streams from word 0
// (no critical-word-first: word k at t0 + k*step), with wrap from the missed word.
enum { ER_STEP, ER_WRAP, ER_ARGS_MAX };
static uint32_t er_ordered_step, er_wrap;

// Early restart: line of a fills from now, word a first at t0 (-O: word 0 at t0), the whole line at end.
static void cache_fill_start(cache_t *c, uint32_t a, uint64_t t0, uint64_t end)
{
    uint32_t words = c->line / INSN_LEN;
    c->fill_ln = a / c->line;
    c->fill_crit = er_ordered_step && !er_wrap ? 0u : (a % c->line) / INSN_LEN;
    c->fill_t0 = t0;
    c->fill_end = end;
    c->fill_step = er_ordered_step ? er_ordered_step : words > 1 ? (uint32_t)((end - t0) / (words - 1u)) : 0;
}

// Cycles until word a is in the cache (0 unless its line is still streaming in).
static uint32_t cache_word_wait(const cache_t *c, uint32_t a)
{
    if (cycles >= c->fill_end || a / c->line != c->fill_ln)
        return 0;
    uint32_t words = c->line / INSN_LEN, k = ((a % c->line) / INSN_LEN + words - c->fill_crit) % words;
    uint64_t t = c->fill_t0 + (uint64_t)k * c->fill_step;
    return t > cycles ? (uint32_t)(t - cycles) : 0;
}

static bool cache_access(cache_t *c, uint32_t a)
{
    bool wb;
    return cache_access_d(c, a, false, true, &wb);
}

// ── Fabric I-cache (-I) ─────────────────────────────────────────────
// A design is loaded: bitstream words written, or -I/-V (icache_fb, loaded from a flash slot).
static bool fab_configured(void)
{
    return bitstream_words || icf_on || fdw_size;
}

// Store offset served by the fabric I-cache for word a: the code window, or a -Y flash range
// (what-if: that code linked into the window, store = this image).
static bool icf_serves(uint32_t a, uint32_t *o)
{
    if (!icf_on)
        return false;
    if (in(a, FABRIC_BASE, FABRIC_WINDOW) && (a & ICF_CODE_BIT)) {
        *o = a & (ICF_CODE_SIZE - 1u);
        return true;
    }
    if (a >= icf_alias_lo && a < icf_alias_hi) {
        *o = a & (FLASH_SIZE - 1u);
        return true;
    }
    return false;
}

static void cache_drop(cache_t *c, uint32_t ln)
{
    uint32_t base = (ln % c->sets) * c->ways;
    for (uint32_t k = base; k < base + c->ways; k++)
        if (c->stamp[k] && c->tag[k] == ln)
            c->stamp[k] = 0;
    if (c->fill_ln == ln)
        c->fill_end = cycles;
}

// -A: the engine's last job is line ln of cache c streaming in until fab_busy.
static void tail_note(cache_t *c, uint32_t a)
{
    tail_c = c;
    tail_ln = a / c->line;
    tail_end = fab_busy;
}

// -A: a fill for cache req is about to wait for the engine: abort the tail if it runs past the abort
// cost; posted writes queued behind it (-J) move up by the saved cycles.
static void tail_abort(const cache_t *req)
{
    if (!abort_on || !tail_c || tail_end <= cycles + abort_cost)
        return;
    if (abort_mode == ABORT_DATA_OVER_CODE && !(req == &dc && tail_c == &icf))
        return;
    uint64_t saved = tail_end - cycles - abort_cost;
    cache_drop(tail_c, tail_ln);
    for (unsigned k = 0; k < wbuf_n && dc_busy == &fab_busy; k++) {
        unsigned t = (wbuf_head + k) % WBUF_MAX;
        if (wbuf_start[t] >= tail_end) {
            wbuf_start[t] -= saved;
            wbuf_done[t] -= saved;
        }
    }
    fab_busy -= saved;
    tail_c = NULL;
    st_aborts++;
    st_abort_saved += saved;
}

// One transfer through the cache; a miss adds the line fill (whole transfer = icf_miss; with early
// restart icf_first, the rest of the line streams in behind it).
static void icf_xfer(uint32_t o, cause_t c)
{
    charge(c, icf_hit);
    if (cache_access(&icf, o)) {
        uint32_t w = cache_word_wait(&icf, o);
        if (w)
            charge(C_ICF, w);
        return;
    }
    tail_abort(&icf);
    if (fab_busy > cycles)
        charge(C_ICF, (uint32_t)(fab_busy - cycles));
    uint64_t start = cycles;
    fab_busy = start + icf_miss - icf_hit;
    tail_c = NULL;
    if (icf_first) {
        cache_fill_start(&icf, o, start + icf_first - icf_hit, fab_busy);
        tail_note(&icf, o);
        charge(C_ICF, cache_word_wait(&icf, o));
    } else
        charge(C_ICF, icf_miss - icf_hit);
}

// ── PSRAM ───────────────────────────────────────────────────────────
static void psram_cfg_write(uint32_t off, uint32_t v)
{
    if (off & (1u << PCFG_RD_CMD)) pc_rd = v & 0xFFu;
    if (off & (1u << PCFG_WR_CMD)) pc_wr = v & 0xFFu;
    if (off & (1u << PCFG_EQPI_CMD)) pc_eqpi = v & 0xFFu;
    if (off & (1u << PCFG_XQPI_CMD)) pc_xqpi = v & 0xFFu;
    if (off & (1u << PCFG_WAIT)) pc_wait = v & 0xFu;
    if (off & (1u << PCFG_MODE)) pc_mode = v & 0x3u;
    if (off & (1u << PCFG_ENTER)) pc_enter = v & 1u;
    if (off & (1u << PCFG_EXIT)) pc_exit = v & 1u;
}

// Short command (ENTER/EXIT flag set): what the chip sees depends on its mode.
static void psram_short_cmd(void)
{
    uint32_t cmd = pc_enter ? pc_eqpi : pc_xqpi;
    bool qpi_framing = pc_mode & PMODE_QPI;
    st_psram_cmds++;
    charge(C_PSRAM, (8u * PSRAM_SCK_CLK) + COST_PSRAM_OVH);
    if (qpi_framing != chip_qpi) {
        // SPI chip reading QPI-framed F5 sees C0 (wrap toggle): harmless. Anything else: lost.
        if (!(cmd == CMD_EXIT_QPI && !chip_qpi))
            warn("psram: short cmd %02X framed %s but chip in %s mode", cmd,
                 qpi_framing ? "QPI" : "SPI", chip_qpi ? "QPI" : "SPI");
        chip_reset_en = false;
        return;
    }
    bool was_reset_en = chip_reset_en;
    chip_reset_en = false;
    if (cmd == CMD_ENTER_QPI && !chip_qpi)
        chip_qpi = true;
    else if (cmd == CMD_EXIT_QPI && chip_qpi)
        chip_qpi = false;
    else if (cmd == CMD_RESET_EN)
        chip_reset_en = true;
    else if (cmd == CMD_RESET && was_reset_en)
        chip_qpi = false;
}

// Data access legal for the current controller config + chip state?
static bool psram_cfg_ok(bool write)
{
    uint32_t cmd = write ? pc_wr : pc_rd;
    if (pc_mode & PMODE_QPI)
        return chip_qpi && (write ? (cmd == CMD_QWRITE || cmd == CMD_WRITE)
                                  : (cmd == CMD_QREAD && pc_wait == QREAD_WAIT));
    if (chip_qpi)
        return false;
    if (pc_mode & PMODE_QSPI)
        return write ? cmd == CMD_QWRITE : (cmd == CMD_QREAD && pc_wait == QREAD_WAIT);
    return write ? cmd == CMD_WRITE : (cmd == CMD_READ && pc_wait == 0);
}

// One PSRAM transfer of size bytes in the controller's current mode (cmd, addr, wait, data).
static uint32_t psram_xfer(bool write, unsigned size)
{
    bool quad = pc_mode != 0;
    uint32_t sck = ((pc_mode & PMODE_QPI) ? 2u : 8u) + (quad ? 6u : 24u) +
                   (write ? 0u : pc_wait) + (quad ? 2u : 8u) * size;
    return sck * PSRAM_SCK_CLK + COST_PSRAM_OVH;
}

static uint32_t psram_cost(bool write, unsigned size)
{
    uint32_t c = psram_xfer(write, size);
    charge(C_PSRAM, c);
    st_psram_cycles += c;
    return c;
}

// -W: PSRAM offset m in a fabric-RAM range (sorted, disjoint)?
static bool fram_serves(uint32_t m)
{
    uint32_t lo = 0, hi = fram_n;
    while (lo < hi) {
        uint32_t mid = (lo + hi) / 2u;
        if (m < fram_lo[mid])
            hi = mid;
        else if (m >= fram_hi[mid])
            lo = mid + 1u;
        else
            return true;
    }
    return false;
}

static int fram_cmp(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}

static void fram_load(const char *path)
{
    FILE *f = fopen(path, "r");
    static uint32_t pairs[FRAM_MAX][RANGE_ARGS];
    char line[FRAM_LINE_LEN];
    if (!f) {
        perror(path);
        exit(2);
    }
    while (fgets(line, sizeof line, f)) {
        char *end;
        uint32_t lo = (uint32_t)strtoul(line, &end, 0), hi = (uint32_t)strtoul(end, NULL, 0);
        if (end == line || line[0] == '#')
            continue;
        if (hi <= lo || !in(lo, PSRAM_BASE, PSRAM_SIZE) || hi - PSRAM_BASE > PSRAM_SIZE || fram_n == FRAM_MAX) {
            warn("%s: bad range %08X %08X or more than %u ranges", path, lo, hi, FRAM_MAX);
            exit(2);
        }
        pairs[fram_n][0] = lo - PSRAM_BASE;
        pairs[fram_n++][1] = hi - PSRAM_BASE;
    }
    fclose(f);
    qsort(pairs, fram_n, sizeof *pairs, fram_cmp);
    for (uint32_t k = 0; k < fram_n; k++) {
        fram_lo[k] = pairs[k][0];
        fram_hi[k] = pairs[k][1];
        if (k && fram_lo[k] < fram_hi[k - 1u]) {
            warn("%s: overlapping ranges", path);
            exit(2);
        }
    }
}

// ── PSRAM D-cache (-d) ──────────────────────────────────────────────
// Wait until queued writes have reached the chip (a line fill needs it).
static void psram_drain(void)
{
    if (*dc_busy > cycles) {
        st_wbuf_drain += *dc_busy - cycles;
        charge(dc_cause, (uint32_t)(*dc_busy - cycles));
    }
}

// All posted writes done?
static bool wbuf_drained(void)
{
    return *dc_busy <= cycles;
}

// -d wc: join the write [m, m+size) to the youngest posted write if it has not started, is the last
// job on the engine, lies in the same line and its bytes touch; the burst grows by wc per new byte.
static bool wbuf_merge(uint32_t m, unsigned size)
{
    if (!dc_wc || !wbuf_n)
        return false;
    unsigned t = (wbuf_head + wbuf_n - 1u) % WBUF_MAX;
    uint32_t lo = wbuf_lo[t], hi = wbuf_hi[t];
    if (wbuf_start[t] <= cycles || wbuf_done[t] != *dc_busy || m / dc.line != lo / dc.line || m > hi ||
        m + size < lo)
        return false;
    uint32_t nlo = m < lo ? m : lo, nhi = m + size > hi ? m + size : hi;
    uint32_t extra = dc_wc * ((nhi - nlo) - (hi - lo));
    wbuf_lo[t] = nlo;
    wbuf_hi[t] = nhi;
    wbuf_done[t] += extra;
    *dc_busy += extra;
    st_wbuf_merged++;
    return true;
}

// Posted PSRAM write of cost c to [m, m+size): stalls only while the write buffer is full.
static void wbuf_push(uint32_t c, uint32_t m, unsigned size)
{
    st_wbuf_posted++;
    if (!dc_wbuf) {
        psram_drain();
        charge(dc_cause, c);
        *dc_busy = cycles;
        return;
    }
    while (wbuf_n && wbuf_done[wbuf_head] <= cycles) {
        wbuf_head = (wbuf_head + 1u) % WBUF_MAX;
        wbuf_n--;
    }
    if (wbuf_n == dc_wbuf) {
        st_wbuf_stall += wbuf_done[wbuf_head] - cycles;
        charge(dc_cause, (uint32_t)(wbuf_done[wbuf_head] - cycles));
        wbuf_head = (wbuf_head + 1u) % WBUF_MAX;
        wbuf_n--;
    }
    unsigned t = (wbuf_head + wbuf_n++) % WBUF_MAX;
    wbuf_start[t] = *dc_busy > cycles ? *dc_busy : cycles;
    *dc_busy = wbuf_start[t] + c;
    wbuf_done[t] = *dc_busy;
    wbuf_lo[t] = m;
    wbuf_hi[t] = m + size;
}

// Data access through the D-cache (write-allocate for wb, no-allocate for wt); returns its cycles.
static uint32_t dc_access(uint32_t m, bool write, unsigned size)
{
    uint64_t t0 = cycles;
    bool wb, alloc = !write || dc_pol == DC_WB;
    bool hit = cache_access_d(&dc, m, write && dc_pol != DC_WT, alloc, &wb);
    charge(dc_cause, dc_hit);
    st_dc_rd += !write;
    st_dc_rd_miss += !write && !hit;
    if (hit) {
        uint32_t w = cache_word_wait(&dc, m);
        if (w)
            charge(dc_cause, w);
    } else if (alloc) {   // read the line first, then post the dirty victim
        if (dc_busy == &fab_busy)
            tail_abort(&dc);
        psram_drain();
        uint32_t fill = dc_fill ? dc_fill : psram_xfer(false, dc.line);
        uint64_t start = cycles;
        *dc_busy = start + fill;
        if (dc_busy == &fab_busy)
            tail_c = NULL;
        if (dc_first && dc_first < fill) {
            cache_fill_start(&dc, m, start + dc_first, *dc_busy);
            if (dc_busy == &fab_busy)
                tail_note(&dc, m);
            charge(dc_cause, cache_word_wait(&dc, m));
        } else
            charge(dc_cause, fill);
        if (wb)
            wbuf_push(dc_wline ? dc_wline : psram_xfer(true, dc.line), m - m % dc.line, dc.line);
    }
    if (write && (dc_pol == DC_WT || (dc_pol == DC_WBNA && !hit))) {
        if (store_stream_stall && dc_busy == &fab_busy && tail_c && tail_end > cycles) {
            st_store_stream_stall += tail_end - cycles;
            charge(dc_cause, (uint32_t)(tail_end - cycles));
        }
        if (!wbuf_merge(m, size))
            wbuf_push(dc_wword ? dc_wword : psram_xfer(true, size), m, size);
    }
    if (dc_cause == C_PSRAM)
        st_psram_cycles += cycles - t0;
    return (uint32_t)(cycles - t0);
}

static void dhist_add(uint32_t a, bool write, uint32_t c)
{
    if (!dhist || cycles < prof_start)
        return;
    uint32_t g = a >> dhist_gran_sh, h = (pc * DHIST_HASH_PC ^ g * DHIST_HASH_G) & (DHIST_SIZE - 1u);
    for (unsigned k = 0; k < DHIST_PROBES; k++, h = (h + 1u) & (DHIST_SIZE - 1u)) {
        dhist_t *e = &dhist[h];
        if (!e->rd && !e->wr) {
            e->pc = pc;
            e->gran = g;
        }
        if (e->pc == pc && e->gran == g) {
            if (write)
                e->wr++;
            else
                e->rd++;
            e->cyc += c;
            return;
        }
    }
    dhist_lost++;
}

static bool psram_access(uint32_t a, unsigned size, uint32_t *v, bool write)
{
    uint32_t off = a - PSRAM_BASE;
    if (off & (1u << PSRAM_CFG_BIT)) {
        if (write)
            psram_cfg_write(off, *v);
        else
            *v = 0;
        charge(C_PERIPH, COST_BUS);
        return true;
    }
    if (pc_enter || pc_exit) {
        psram_short_cmd();
        if (!write)
            *v = GARBAGE;
        return true;
    }
    if (off >= PSRAM_SIZE && off > st_psram_hi)
        st_psram_hi = off;
    if (!psram_cfg_ok(write)) {
        if (!st_psram_bad++)
            warn("psram: access with bad mode (ctrl mode %u rd %02X wr %02X wait %u, chip %s) at pc %08X",
                 pc_mode, pc_rd, pc_wr, pc_wait, chip_qpi ? "QPI" : "SPI", pc);
        if (!write)
            *v = GARBAGE;
        return true;
    }
    uint32_t m = off & (PSRAM_SIZE - 1u);
    uint32_t c;
    if (fram_serves(m)) {
        charge(C_FRAM, fram_cost);
        c = fram_cost;
    } else
        c = dc_on && !fdw_size ? dc_access(m, write, size) : psram_cost(write, size);
    dhist_add(PSRAM_BASE + m, write, c);
    if (write) {
        st_psram_wr++;
        for (unsigned i = 0; i < size; i++)
            psram[(m + i) & (PSRAM_SIZE - 1u)] = (uint8_t)(*v >> (8u * i));
    } else {
        st_psram_rd++;
        uint32_t r = 0;
        for (unsigned i = 0; i < size; i++)
            r |= (uint32_t)psram[(m + i) & (PSRAM_SIZE - 1u)] << (8u * i);
        *v = r;
    }
    return true;
}

// ── lcd_fifo (-l, bringup designs/greyhound/lcd_fifo) ───────────────
// fb-less ILI9341 streamer: the CPU pushes 160-px rows of palette indices (4 per word) into a row
// FIFO (16 slots per SRAM); each row goes out twice, each pixel twice, as RGB565 at 2*(DIV+1)
// clocks per SPI bit (DIV 0: 20480 clocks per row). Frames = 120 rows after START or AUTO.
// Registers (word offsets in the ctrl block): 2 CTRL, 3 CMD, 4 FIFO push, 5 IRQ, 128..255 palette;
// reads return STATUS. Modelled lazily on the cycle count.
#define LCD_W            160u
#define LCD_H            120u
#define LCD_PX_PER_WORD  4u
#define LCD_ROW_WORDS    (LCD_W / LCD_PX_PER_WORD)
#define LCD_SLOTS_SRAM   16u
#define LCD_SRAMS_MAX    2u
#define LCD_SLOTS_MAX    (LCD_SLOTS_SRAM * LCD_SRAMS_MAX)
#define LCD_PAL_N        256u
#define LCD_UNIT_BITS    16u           // RGB565 per panel pixel
#define LCD_REPEAT       2u            // each pixel twice per row, each row twice
#define LCD_CMD_BITS     8u
#define LCD_SESSION_OVH  4u            // CS idle, SETUP, END clocks per session
#define LCD_XFER         3u            // lcd_fifo alone: RVALID 2 clocks after REQ
#define LCD_SEL_CTRL     2u
#define LCD_SEL_CMD      3u
#define LCD_SEL_FIFO     4u
#define LCD_SEL_PAL      128u
#define LCD_SEL_MASK     0xFFu
#define LCD_CTRL_AUTO    (1u << 2)
#define LCD_CTRL_START   (1u << 3)
#define LCD_CTRL_DIV_SH  4u
#define LCD_CTRL_DIV_M   0x3u
#define LCD_CTRL_CLR_OVF (1u << 6)
#define LCD_SEL_IRQ      5u            // IRQ: [0] enable [13:8] QMAX (level while queued rows <= QMAX)
#define LCD_IRQ_EN       0x1u
#define LCD_IRQ_QMAX_SH  8u
#define LCD_IRQ_QMAX_M   0x3Fu
#define LCD_ST_BUSY      (1u << 0)
#define LCD_ST_FRAME     (1u << 1)
#define LCD_ST_START     (1u << 2)
#define LCD_ST_CMD       (1u << 3)
#define LCD_ST_OVF       (1u << 4)
#define LCD_ST_WAIT      (1u << 5)
#define LCD_ST_IRQ       (1u << 6)
#define LCD_ST_LVL_SH    8u
#define LCD_ST_WWORD_SH  16u
#define LCD_ST_SLOTS_SH  24u
#define LCD_PAL_HALF     16u           // palette word = entries 2k [15:0], 2k+1 [31:16]
#define LCD_R_SH         11u           // RGB565
#define LCD_R_BITS       5u
#define LCD_G_SH         5u
#define LCD_G_BITS       6u
#define LCD_B_BITS       5u
static bool lcd_on, lcd_auto, lcd_start, lcd_frame, lcd_showing, lcd_cmd, lcd_ovf, lcd_img_dirty;
static bool lcd_irq_en;
static uint32_t lcd_qmax, lcd_slots, lcd_div, lcd_level, lcd_wword, lcd_wslot, lcd_rslot, lcd_row, lcd_frames;
static uint64_t lcd_t, lcd_row_end, lcd_cmd_done, st_lcd_rows, st_lcd_wait;
static uint8_t lcd_q[LCD_SLOTS_MAX][LCD_W], lcd_img[LCD_H][LCD_W];
static uint16_t lcd_pal[LCD_PAL_N];

static uint64_t lcd_bit(void)
{
    return 2u * (lcd_div + 1u);
}

static uint64_t lcd_row_cyc(void)
{
    return (uint64_t)LCD_W * LCD_REPEAT * LCD_REPEAT * LCD_UNIT_BITS * lcd_bit();
}

// Advance the streamer to now; it waits (time passes) only for CPU input.
static void lcd_update(void)
{
    for (;;) {
        if (lcd_showing) {
            if (lcd_row_end > cycles)
                return;
            memcpy(lcd_img[lcd_row], lcd_q[lcd_rslot], LCD_W);
            lcd_img_dirty = true;
            lcd_rslot = (lcd_rslot + 1u) % lcd_slots;
            lcd_level--;
            st_lcd_rows++;
            lcd_showing = false;
            lcd_t = lcd_row_end;
            if (++lcd_row == LCD_H) {
                lcd_frame = false;
                lcd_frames++;
                lcd_t += LCD_SESSION_OVH;
            }
            continue;
        }
        if (lcd_frame) {
            if (!lcd_level) {   // SPI paused until a row is complete
                if (cycles > lcd_t)
                    st_lcd_wait += cycles - lcd_t;
                lcd_t = cycles;
                return;
            }
            lcd_showing = true;
            lcd_row_end = lcd_t + lcd_row_cyc();
            continue;
        }
        if (lcd_cmd) {
            if (!lcd_cmd_done)
                lcd_cmd_done = (lcd_t > cycles ? lcd_t : cycles) + LCD_SESSION_OVH + LCD_CMD_BITS * lcd_bit();
            if (lcd_cmd_done > cycles)
                return;
            lcd_t = lcd_cmd_done;
            lcd_cmd = false;
            lcd_cmd_done = 0;
            continue;
        }
        if (lcd_start || lcd_auto) {   // RAMWR session
            if (lcd_t < cycles)
                lcd_t = cycles;
            lcd_start = false;
            lcd_frame = true;
            lcd_row = 0;
            lcd_t += LCD_SESSION_OVH + LCD_CMD_BITS * lcd_bit();
            continue;
        }
        if (lcd_t < cycles)
            lcd_t = cycles;
        return;
    }
}

static uint32_t lcd_status(void)
{
    lcd_update();
    return (lcd_frame || lcd_cmd ? LCD_ST_BUSY : 0u) | (lcd_frame ? LCD_ST_FRAME : 0u) |
           (lcd_start ? LCD_ST_START : 0u) | (lcd_cmd ? LCD_ST_CMD : 0u) | (lcd_ovf ? LCD_ST_OVF : 0u) |
           (lcd_frame && !lcd_showing && !lcd_level ? LCD_ST_WAIT : 0u) | lcd_level << LCD_ST_LVL_SH |
           (lcd_irq_en && lcd_level <= lcd_qmax ? LCD_ST_IRQ : 0u) | lcd_wword << LCD_ST_WWORD_SH |
           lcd_slots << LCD_ST_SLOTS_SH;
}

static void lcd_write(uint32_t sel, uint32_t v)
{
    lcd_update();
    if (sel >= LCD_SEL_PAL) {
        uint32_t k = (sel - LCD_SEL_PAL) * 2u;
        lcd_pal[k] = (uint16_t)v;
        lcd_pal[k + 1u] = (uint16_t)(v >> LCD_PAL_HALF);
    } else if (sel == LCD_SEL_CTRL) {
        lcd_auto = v & LCD_CTRL_AUTO;
        lcd_div = (v >> LCD_CTRL_DIV_SH) & LCD_CTRL_DIV_M;
        lcd_start |= (v & LCD_CTRL_START) != 0;
        if (v & LCD_CTRL_CLR_OVF)
            lcd_ovf = false;
    } else if (sel == LCD_SEL_IRQ) {
        lcd_irq_en = v & LCD_IRQ_EN;
        lcd_qmax = (v >> LCD_IRQ_QMAX_SH) & LCD_IRQ_QMAX_M;
    } else if (sel == LCD_SEL_CMD)
        lcd_cmd = true;   // byte content not modelled (init commands)
    else if (sel == LCD_SEL_FIFO) {
        if (!lcd_wword && lcd_level == lcd_slots) {
            lcd_ovf = true;
            return;
        }
        for (uint32_t k = 0; k < LCD_PX_PER_WORD; k++)
            lcd_q[lcd_wslot][lcd_wword * LCD_PX_PER_WORD + k] = (uint8_t)(v >> (BYTE_BITS * k));
        if (++lcd_wword == LCD_ROW_WORDS) {
            lcd_wword = 0;
            lcd_wslot = (lcd_wslot + 1u) % lcd_slots;
            lcd_level++;
        }
    }
    lcd_update();
}

// Level interrupt on fabric_irq[0]: IRQ_EN and queued rows <= QMAX (also when idle with room).
static uint32_t lcd_irq(void)
{
    if (!lcd_on || !lcd_irq_en)
        return 0;
    lcd_update();
    return lcd_level <= lcd_qmax;
}

static uint64_t lcd_next_event(void)
{
    if (!lcd_on)
        return NO_EVENT;
    lcd_update();
    return lcd_showing ? lcd_row_end : lcd_cmd && lcd_cmd_done ? lcd_cmd_done : NO_EVENT;
}

static uint32_t rgb565_ch(uint16_t c, unsigned sh, unsigned bits)
{
    return ((c >> sh) & ((1u << bits) - 1u)) * PPM_MAX / ((1u << bits) - 1u);
}

// ── Bus ─────────────────────────────────────────────────────────────
static bool bus(uint32_t a, unsigned size, uint32_t *v, bool write);

static void mis_count(uint32_t a, bool write)
{
    unsigned r = in(a, FLASH_BASE, FLASH_WINDOW) ? MIS_FLASH : in(a, SRAM_BASE, SRAM_SIZE) ? MIS_SRAM
               : in(a, PSRAM_BASE, PSRAM_WINDOW) ? (write ? MIS_PSRAM_ST : MIS_PSRAM_LD) : MIS_OTHER;
    st_mis[r]++;
    if (!mis_f)
        return;
    for (uint32_t h = (pc >> 1) & (MIS_PC_SLOTS - 1u), k = 0; k < MIS_PC_SLOTS; k++, h = (h + 1u) & (MIS_PC_SLOTS - 1u))
        if (!mis_pc_n[h] || mis_pc[h] == pc) {
            mis_pc[h] = pc;
            mis_pc_n[h]++;
            return;
        }
}

// Data access as the core issues it: a word-crossing misaligned access is two transactions (low part first).
// ── -xm map: FazyRV ExoTiny address map (exotiny.sv, wb_regs.sv, wb_spi.sv) ──
// adr[31] WDG, adr[30] SPI, adr[29] regs, else QSPI memory: adr[28] = RAM (PSRAM) / ROM (flash), adr[23:2] word.
// Implies -x. LCD = ILI9341 on the SPI master, D/C = the GPO pin (gpo[1] = 1: pin = gpo[0]).
#define EXO_SEL_WDG      0x80000000u
#define EXO_SEL_SPI      0x40000000u
#define EXO_SEL_REGS     0x20000000u
#define EXO_SEL_RAM      0x10000000u
#define EXO_MEM_MASK     0x00FFFFFFu   // adr[23:0]
#define EXO_RAM_SIZE     (8u << 20)    // APS6404L
#define EXO_REG_MASK     0x1Cu         // wb_regs adr[4:2]
#define EXO_REG_GPO      0x00u
#define EXO_REG_GPI      0x04u
#define EXO_REG_CTRL     0x08u
#define EXO_REG_SIMCHAR  0x0Cu         // unmapped in RTL (write ignored); testbench char-out snoop
#define EXO_REG_STAT     0x10u
#define EXO_GPO_BITS     0x7u
#define EXO_GPO_PIN      0x1u          // gpo[0]
#define EXO_GPO_SOFTCS   0x2u          // gpo[1]: pin = gpo[0] (else gpo[0] & spi_cs)
#define EXO_CTRL_PRESC   0xFu
#define EXO_CTRL_SIZE_SH 16u
#define EXO_CTRL_SIZE_M  0x3u
#define EXO_PRESC_SH     3u            // tick period = (presc << 3) + 1
#define EXO_SPI_HB_BYTE  16u           // half-bit ticks per byte
#define EXO_PRESC_RESET  11u
#define EXO_T_LOAD       31u           // load strobe offset from the insn's fetch strobe (RTL trace)
#define EXO_T_STORE      39u
#define EXO_LCD_W        320u
#define EXO_LCD_H        240u
#define EXO_LCD_CASET    0x2Au
#define EXO_LCD_PASET    0x2Bu
#define EXO_LCD_RAMWR    0x2Cu
#define EXO_LCD_ARG_MAX  4u
#define EXO_R_SH         11u
#define EXO_G_SH         5u
#define EXO_R_MAX        31u
#define EXO_G_MAX        63u
#define EXO_B_MAX        31u
#define EXO_RGB_BYTES    3u
#define EXO_ROM_WR_WARN  16u
#define EXO_BOOTADR      0x0u          // fazyrv_top BOOTADR
#define EXO_TIC_CLK_HZ   50000000u     // tic_counter CLK_HZ (fabric build constant, not -f)
#define EXO_TIC_HZ       35u
#define EXO_TIC_DIV      (EXO_TIC_CLK_HZ / EXO_TIC_HZ)
#define EXO_TIC_MASK     0x3Fu         // TICW = 6
static bool exo_trapped;
static uint8_t *exo_ram;
static uint64_t exo_t0, exo_spi_free, st_exo_spi_drop, st_exo_spi_words, st_exo_rom_wr;
static uint32_t exo_gpo, exo_ctrl = EXO_PRESC_RESET, exo_gpi;
static uint16_t exo_lcd[EXO_LCD_H][EXO_LCD_W];
static unsigned exo_lcd_cmd, exo_lcd_nargs, exo_lcd_px_byte;
static uint8_t exo_lcd_args[EXO_LCD_ARG_MAX];
static uint16_t exo_lcd_xs, exo_lcd_xe, exo_lcd_ys, exo_lcd_ye, exo_lcd_x, exo_lcd_y, exo_lcd_px;
static uint64_t st_exo_lcd_px;

static void exo_lcd_byte(uint8_t b, bool data)
{
    if (!data) {
        exo_lcd_cmd = b;
        exo_lcd_nargs = 0;
        exo_lcd_px_byte = 0;
        if (b == EXO_LCD_RAMWR) {
            exo_lcd_x = exo_lcd_xs;
            exo_lcd_y = exo_lcd_ys;
        }
        return;
    }
    if (exo_lcd_cmd == EXO_LCD_CASET || exo_lcd_cmd == EXO_LCD_PASET) {
        if (exo_lcd_nargs < EXO_LCD_ARG_MAX)
            exo_lcd_args[exo_lcd_nargs++] = b;
        if (exo_lcd_nargs == EXO_LCD_ARG_MAX) {
            uint16_t s = (uint16_t)(exo_lcd_args[0] << 8 | exo_lcd_args[1]);
            uint16_t e = (uint16_t)(exo_lcd_args[2] << 8 | exo_lcd_args[3]);
            if (exo_lcd_cmd == EXO_LCD_CASET) { exo_lcd_xs = s; exo_lcd_xe = e; }
            else { exo_lcd_ys = s; exo_lcd_ye = e; }
        }
        return;
    }
    if (exo_lcd_cmd != EXO_LCD_RAMWR)
        return;
    exo_lcd_px = (uint16_t)(exo_lcd_px << 8 | b);
    if (++exo_lcd_px_byte < 2u)
        return;
    exo_lcd_px_byte = 0;
    if (exo_lcd_x < EXO_LCD_W && exo_lcd_y < EXO_LCD_H)
        exo_lcd[exo_lcd_y][exo_lcd_x] = exo_lcd_px;
    st_exo_lcd_px++;
    fab_dirty = true;
    if (++exo_lcd_x > exo_lcd_xe) {
        exo_lcd_x = exo_lcd_xs;
        if (++exo_lcd_y > exo_lcd_ye)
            exo_lcd_y = exo_lcd_ys;
    }
}

static uint64_t exo_now(bool write)
{
    return exo_t0 + (write ? EXO_T_STORE : EXO_T_LOAD);
}

// tic_counter: first tic one clock after reset, then every EXO_TIC_DIV clocks
static uint32_t exo_gpi_read(void)
{
    if (!exo_tic)
        return exo_gpi;
    uint64_t now = exo_now(false);
    uint64_t tics = now ? (now - 1) / EXO_TIC_DIV + 1 : 0;
    return (exo_gpi & ~EXO_TIC_MASK) | (uint32_t)(tics & EXO_TIC_MASK);
}

static void exo_spi_write(uint32_t v)
{
    uint64_t now = exo_now(true);
    if (now < exo_spi_free) {   // wb_spi takes a write only in IDLE: dropped
        st_exo_spi_drop++;
        return;
    }
    unsigned bytes = ((exo_ctrl >> EXO_CTRL_SIZE_SH) & EXO_CTRL_SIZE_M) + 1u;
    uint32_t tick = ((exo_ctrl & EXO_CTRL_PRESC) << EXO_PRESC_SH) + 1u;
    exo_spi_free = now + 1u + (uint64_t)(bytes * EXO_SPI_HB_BYTE + 1u) * tick;
    st_exo_spi_words++;
    bool pin = (exo_gpo & EXO_GPO_SOFTCS) ? (exo_gpo & EXO_GPO_PIN) : 0;
    for (unsigned k = 0; k < bytes; k++)
        exo_lcd_byte((uint8_t)(v >> (24u - 8u * k)), pin);
}

// ── -xg: gf180 lean SoC periph (bitstreams/gf180/doom_dec-*/rtl/gf_periph.sv, PAL=1), memory as -xm ──
// adr[31] pal, adr[30] spi, adr[29] gpo; writes use byte lane 0. gpo: bit0 = LCD D/C, bit1 = dbg_sel (LCD
// deselected: the SPI bytes go to the RP2040 = console here). raw spi = 1 byte; pal & ~gpo = pixel: palette
// entry (index) as 2 bytes hi, lo; pal & gpo & ~spi = palette data byte at pa, pa[0] toggles; pal & gpo & spi =
// set pa = {index, 0}. Reads: buttons (none pressed) = 0. Functional only: the SoC holds a periph write while
// the SPI is busy (no drops), the hold time is not charged (no gf180 cycle timing in this rvsim).
#define GF_SEL_PAL      0x80000000u
#define GF_SEL_SPI      0x40000000u
#define GF_SEL_GPO      0x20000000u
#define GF_GPO_DC       0x1u
#define GF_GPO_DBG      0x2u
#define GF_GPO_BITS     0x3u
#define GF_PAL_BYTES    512u
#define GF_BYTE         0xFFu
static bool gf_map;
static uint8_t gf_gpo, gf_pal[GF_PAL_BYTES];
static unsigned gf_pa;
static uint64_t st_gf_px;

static void gf_spi_byte(uint8_t b)
{
    if (gf_gpo & GF_GPO_DBG) {
        st_uart_chars++;
        exo_uart_last = b;
        if (!quiet) {
            putchar(b);
            fflush(stdout);
        }
        return;
    }
    exo_lcd_byte(b, gf_gpo & GF_GPO_DC);
}

static bool gf_periph(uint32_t a, uint32_t *v, bool write)
{
    if (!write) {
        *v = 0;
        return true;
    }
    uint8_t b = (uint8_t)(*v & GF_BYTE);
    bool pal = a & GF_SEL_PAL, spi = a & GF_SEL_SPI, gpo = a & GF_SEL_GPO;
    if (gpo && !pal)
        gf_gpo = b & GF_GPO_BITS;
    if (spi && !pal)
        gf_spi_byte(b);
    if (pal && !gpo) {
        gf_pa = (unsigned)b << 1;
        gf_spi_byte(gf_pal[gf_pa]);
        gf_spi_byte(gf_pal[gf_pa | 1u]);
        gf_pa |= 1u;
        st_gf_px++;
    }
    if (pal && gpo && !spi) {
        gf_pal[gf_pa] = b;
        gf_pa ^= 1u;
    }
    if (pal && gpo && spi)
        gf_pa = (unsigned)b << 1;
    return true;
}

static bool exo_bus(uint32_t a, unsigned size, uint32_t *v, bool write)
{
    if (gf_map && (a & (GF_SEL_PAL | GF_SEL_SPI | GF_SEL_GPO)))
        return gf_periph(a, v, write);
    if (a & EXO_SEL_WDG) {
        if (!write)
            *v = 0;
        return true;
    }
    if (a & EXO_SEL_SPI) {
        if (write)
            exo_spi_write(*v);
        else
            *v = 0;
        return true;
    }
    if (a & EXO_SEL_REGS) {
        uint32_t r = a & EXO_REG_MASK;
        if (write) {
            if (r == EXO_REG_GPO) exo_gpo = *v & EXO_GPO_BITS;
            else if (r == EXO_REG_CTRL) exo_ctrl = *v;
            else if (r == EXO_REG_SIMCHAR) {
                st_uart_chars++;
                exo_uart_last = (int)(*v & 0xFFu);
                if (!quiet) {
                    putchar(exo_uart_last);
                    fflush(stdout);
                }
            }
        } else
            *v = r == EXO_REG_GPI ? exo_gpi_read() : r == EXO_REG_CTRL ? exo_ctrl
               : r == EXO_REG_STAT ? (exo_now(false) >= exo_spi_free) : exo_gpo;
        return true;
    }
    uint32_t o = a & EXO_MEM_MASK;
    if (write && !(a & EXO_SEL_RAM))
    {
        if (st_exo_rom_wr++ < EXO_ROM_WR_WARN)   // RTL: a ROM write goes to the same RAM address
            warn("ROM write %08X <- %08X (size %u) at pc %08X", a, *v, size, pc);
    }
    uint8_t *m;
    if ((a & EXO_SEL_RAM) || write) {
        o &= EXO_RAM_SIZE - 1u;
        m = exo_ram;
    } else {
        o &= FLASH_SIZE - 1u;
        m = flash;
    }
    if (write)
        for (unsigned i = 0; i < size; i++) m[o + i] = (uint8_t)(*v >> (8u * i));
    else {
        uint32_t r = 0;
        for (unsigned i = 0; i < size; i++) r |= (uint32_t)m[o + i] << (8u * i);
        *v = r;
    }
    return true;
}

static void exo_lcd_dump(FILE *f)
{
    fprintf(f, "P6\n%u %u\n%u\n", EXO_LCD_W, EXO_LCD_H, PPM_MAX);
    for (uint32_t y = 0; y < EXO_LCD_H; y++)
        for (uint32_t x = 0; x < EXO_LCD_W; x++) {
            uint16_t c = exo_lcd[y][x];
            uint8_t rgb[EXO_RGB_BYTES] = {(uint8_t)((c >> EXO_R_SH) * PPM_MAX / EXO_R_MAX),
                                          (uint8_t)(((c >> EXO_G_SH) & EXO_G_MAX) * PPM_MAX / EXO_G_MAX),
                                          (uint8_t)((c & EXO_B_MAX) * PPM_MAX / EXO_B_MAX)};
            fwrite(rgb, sizeof rgb, 1, f);
        }
}

static bool bus_data(uint32_t a, unsigned size, uint32_t *v, bool write)
{
    unsigned off = a & (WORD_BYTES - 1u);
    if (off + size <= WORD_BYTES)
        return bus(a, size, v, write);
    mis_count(a, write);
    if (mis_single)
        return bus(a, size, v, write);
    unsigned lo = WORD_BYTES - off, hi = size - lo;
    uint32_t vl = *v, vh = *v >> (8u * lo);
    uint64_t c0 = cycles;
    if (!bus(a, lo, &vl, write))
        return false;
    uint64_t c1 = cycles;
    if (!bus(a + lo, hi, &vh, write))
        return false;
    // Plain PSRAM (no D-cache model): give back the overlapped handshake, at most what the 1st part cost.
    if (in(a, PSRAM_BASE, PSRAM_WINDOW) && !dc_on && cycles - c1 > MIS_PSRAM_OVERLAP && c1 - c0 > MIS_PSRAM_OVERLAP) {
        cycles -= MIS_PSRAM_OVERLAP;
        cause_cyc[C_PSRAM] -= MIS_PSRAM_OVERLAP;
        st_psram_cycles -= MIS_PSRAM_OVERLAP;
    }
    if (!write)
        *v = (vl & ((1u << (8u * lo)) - 1u)) | vh << (8u * lo);
    return true;
}

static bool bus(uint32_t a, unsigned size, uint32_t *v, bool write)
{
    st_dbus++;
    if (exo_map)
        return exo_bus(a, size, v, write);
    if (in(a, FLASH_BASE, FLASH_WINDOW)) {
        if (write)
            return false;
        charge(C_FLASHD, COST_BUS);
        uint32_t r = 0;
        for (unsigned i = 0; i < size; i++) {
            uint32_t b = (a + i) & (FLASH_SIZE - 1u);
            xip_touch(b);
            r |= (uint32_t)flash[b] << (8u * i);
        }
        *v = r;
        return true;
    }
    if (in(a, SRAM_BASE, SRAM_SIZE)) {
        uint32_t o = a - SRAM_BASE;
        if (o + size > SRAM_SIZE)
            return false;
        charge(C_SRAM, COST_BUS);
        if (write)
            for (unsigned i = 0; i < size; i++) sram[o + i] = (uint8_t)(*v >> (8u * i));
        else {
            uint32_t r = 0;
            for (unsigned i = 0; i < size; i++) r |= (uint32_t)sram[o + i] << (8u * i);
            *v = r;
        }
        return true;
    }
    if (in(a, PSRAM_BASE, PSRAM_WINDOW))
        return psram_access(a, size, v, write);
    if (in(a, UART_BASE, UART_WINDOW)) {
        uint32_t o = a - UART_BASE;
        charge(C_PERIPH, COST_BUS);
        if (write && o == UART_TXDATA) {
            st_uart_chars++;
            exo_uart_last = (int)(*v & 0xFFu);
            if (!quiet) {
                putchar((int)(*v & 0xFFu));
                fflush(stdout);
            }
        } else if (!write)
            *v = o == UART_RIS ? UART_RIS_TX_OK : 0;
        return true;
    }
    if (in(a, FCFG_BASE, FCFG_WINDOW)) {
        uint32_t o = a - FCFG_BASE;
        charge(C_PERIPH, COST_BUS);
        if (write) {
            if (o == FCFG_XIF_OR_PERIPH) fab_periph = *v & 1u;
            if (o == FCFG_BITSTREAM) bitstream_words++;
        } else
            *v = 0;
        (void)FCFG_BUSY;
        return true;
    }
    if (in(a, FABRIC_BASE, FABRIC_WINDOW)) {
        uint32_t o;
        if (fdw_size && in(a, fdw_base, fdw_size)) {   // -V data window through the fabric D-cache
            o = a - fdw_base;
            if (o + size > fdw_size)
                return false;
            dhist_add(a, write, dc_access(o, write, size));
            if (write)
                for (unsigned i = 0; i < size; i++) fdw_store[o + i] = (uint8_t)(*v >> (8u * i));
            else {
                uint32_t r = 0;
                for (unsigned i = 0; i < size; i++) r |= (uint32_t)fdw_store[o + i] << (8u * i);
                *v = r;
            }
            return true;
        }
        if (icf_serves(a, &o)) {
            if (o + size > ICF_CODE_SIZE)
                return false;
            if (write) {   // PSRAM store: goes to the store, not the cache (write cost = hit)
                charge(C_PERIPH, icf_hit);
                for (unsigned i = 0; i < size; i++) icf_store[o + i] = (uint8_t)(*v >> (8u * i));
            } else {
                icf_xfer(o, C_PERIPH);
                uint32_t r = 0;
                for (unsigned i = 0; i < size; i++) r |= (uint32_t)icf_store[o + i] << (8u * i);
                *v = r;
            }
            return true;
        }
        charge(C_PERIPH, icf_on ? icf_hit : fdw_size ? dc_hit : lcd_on ? LCD_XFER : COST_BUS);
        if (write && mark_f && a == FABRIC_BASE + ICF_CTRL_BIT + ICF_REG_MARK)
            mark_log();
        bool standalone_lcd = lcd_on && !icf_on && !fdw_size;   // lcd_fifo design: ADDR[9:2] everywhere
        if (standalone_lcd || ((icf_on || fdw_size) && (a & ICF_CTRL_BIT))) {
            uint32_t reg = a & ICF_REG_MASK;
            if (standalone_lcd || reg != ICF_REG_CTRL) {   // FRAME_MARK, LCD registers
                uint32_t sel = (reg / INSN_LEN) & LCD_SEL_MASK;
                if (!write)
                    *v = lcd_on ? lcd_status() : 0;
                else if (reg == ICF_REG_MARK)
                    st_frame_marks++;
                else if (lcd_on)
                    lcd_write(sel, *v);
                return true;
            }
            if (!write)
                *v = ICF_READY | (fab_busy > cycles ? ICF_BUSY : 0u) | (wbuf_drained() ? ICF_WBUF_EMPTY : 0u);
            else {
                if ((*v & ICF_INVAL) && icf_on)
                    cache_invalidate(&icf);
                if ((*v & ICF_DINVAL) && fdw_size)
                    cache_invalidate(&dc);
            }
            return true;
        }
        o = (a - FABRIC_BASE) & FAB_ADDR_MASK;
        if (!fab_periph || !fab_configured() || o + size > FAB_MEM_SIZE) {
            // XIF mode / no design / 8th SRAM select: writes vanish, reads constant.
            if (write)
                st_fab_drop++;
            else
                *v = GARBAGE;
            return true;
        }
        if (write) {
            st_fab_wr++;
            fab_dirty = true;
            for (unsigned i = 0; i < size; i++) fab[o + i] = (uint8_t)(*v >> (8u * i));
        } else {
            uint32_t r = 0;
            for (unsigned i = 0; i < size; i++) r |= (uint32_t)fab[o + i] << (8u * i);
            *v = r;
        }
        return true;
    }
    return false;
}

// ── Framebuffer dump (same 4x4 + checkerboard dither as the fabric) ─
static uint8_t ppm_ch(unsigned level, unsigned lsb, unsigned dither)
{
    if (!lsb && dither && level)
        level--;
    return (uint8_t)(level * PPM_MAX / FB_CH_MASK);
}

static void fb_dump(const char *path)
{
    FILE *f = fopen(path, "wb");
    if (!f) {
        warn("cannot write %s", path);
        return;
    }
    if (exo_map) {
        exo_lcd_dump(f);
        fclose(f);
        return;
    }
    if (lcd_on) {   // panel 320x240 = each fb pixel 2x2; RGB565 -> PPM
        fprintf(f, "P6\n%u %u\n%u\n", LCD_W * LCD_REPEAT, LCD_H * LCD_REPEAT, PPM_MAX);
        for (uint32_t y = 0; y < LCD_H * LCD_REPEAT; y++)
            for (uint32_t x = 0; x < LCD_W * LCD_REPEAT; x++) {
                uint16_t c = lcd_pal[lcd_img[y / LCD_REPEAT][x / LCD_REPEAT]];
                uint8_t rgb[3] = {(uint8_t)rgb565_ch(c, LCD_R_SH, LCD_R_BITS), (uint8_t)rgb565_ch(c, LCD_G_SH, LCD_G_BITS),
                                  (uint8_t)rgb565_ch(c, 0, LCD_B_BITS)};
                fwrite(rgb, sizeof rgb, 1, f);
            }
        fclose(f);
        return;
    }
    fprintf(f, "P6\n%d %d\n%u\n", FB_W * FB_SCALE, FB_H * FB_SCALE, PPM_MAX);
    for (int vy = 0; vy < FB_H * FB_SCALE; vy++)
        for (int vx = 0; vx < FB_W * FB_SCALE; vx++) {
            uint8_t p = fab[(vy / FB_SCALE) * FB_W + vx / FB_SCALE];
            unsigned d = (unsigned)(vx ^ vy) & 1u;
            uint8_t rgb[3] = {
                ppm_ch((p >> FB_RED_SH) & FB_CH_MASK, (p >> FB_RED_LSB) & 1u, d),
                ppm_ch((p >> FB_GREEN_SH) & FB_CH_MASK, (p >> FB_GREEN_LSB) & 1u, d),
                ppm_ch(p & FB_CH_MASK, 1u, d),
            };
            fwrite(rgb, sizeof rgb, 1, f);
        }
    fclose(f);
}

// ── CPU ─────────────────────────────────────────────────────────────
static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

// One fetch transfer of word w (also a wasted one): fabric I-cache, hard I-cache, else bus (+ XIP fill).
static void fetch_xfer_serial(uint32_t w)
{
    uint32_t o;
    if (icf_serves(w, &o))
        icf_xfer(o, C_FETCH);
    else if (hic_on && in(w, FLASH_BASE, FLASH_WINDOW)) {
        charge(C_FETCH, hic_hit);
        if (!cache_access(&hic, w & (FLASH_SIZE - 1u)))
            charge(C_XIP, hic_miss - hic_hit);
    } else {
        if (in(w, FLASH_BASE, FLASH_WINDOW))
            xip_touch(w & (FLASH_SIZE - 1u));
        charge(C_FETCH, in(w, FABRIC_BASE, FABRIC_WINDOW) && icf_on ? icf_hit : COST_BUS);
    }
    st_ibus++;
}

// -M line: cycles, then counters (README: insns xip_miss xip_miss_wasted psram_rd psram_wr fetch_words
// sram_insns ibus dbus fab_wr, misaligned flash sram psram_ld psram_st other, then cycles per cause in cause
// order, then the pc of the strobe store).
static void mark_log(void)
{
    fprintf(mark_f, "%" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64 " %" PRIu64
            " %" PRIu64 " %" PRIu64 " %" PRIu64, cycles, insns, st_xip_miss, st_xip_miss_wasted, st_psram_rd,
            st_psram_wr, st_fetch_words, st_sram_insns, st_ibus, st_dbus, st_fab_wr);
    for (unsigned k = 0; k < MIS_N; k++)
        fprintf(mark_f, " %" PRIu64, st_mis[k]);
    for (unsigned k = 0; k < CAUSE_N; k++)
        fprintf(mark_f, " %" PRIu64, cause_cyc[k]);
    fprintf(mark_f, " 0x%08X\n", pc);
}

// -2: the fetch port runs ahead (sequential words, PF_WORDS ahead of the core) and overlaps
// data/exec; the core stalls only until the word arrives. Wasted fetches occupy the port only.
static void fetch_xfer(uint32_t w, bool wasted)
{
    if (!par_ports) {
        fetch_xfer_serial(w);
        return;
    }
    static const cause_t miss_first[] = {C_XIP, C_ICF};
    uint64_t c0 = cycles, part[CAUSE_N];
    for (unsigned k = 0; k < CAUSE_N; k++)
        part[k] = cause_cyc[k];
    fetch_xfer_serial(w);
    uint64_t cost = cycles - c0;
    for (unsigned k = 0; k < CAUSE_N; k++) {
        uint64_t d = cause_cyc[k] - part[k];
        cause_cyc[k] = part[k];
        part[k] = d;
    }
    cycles = c0;
    uint64_t issue = if_free > seq_from ? if_free : seq_from;
    if (pf_used[pf_i] > issue)
        issue = pf_used[pf_i];
    if_free = issue + cost;
    if (wasted)
        return;
    uint64_t stall = if_free > cycles ? if_free - cycles : 0;
    for (unsigned k = 0; k < sizeof miss_first / sizeof *miss_first && stall; k++) {
        uint64_t n = part[miss_first[k]] < stall ? part[miss_first[k]] : stall;
        charge(miss_first[k], (uint32_t)n);
        stall -= n;
    }
    charge(C_FETCH, (uint32_t)stall);
    pf_used[pf_i] = cycles;
    pf_i = (pf_i + 1u) % PF_WORDS;
}

// Instruction word w from flash, SRAM, the fabric code window or the fabric fb SRAMs.
static bool fetch_word(uint32_t w, uint32_t *v)
{
    uint32_t o;
    if (in(w, FLASH_BASE, FLASH_WINDOW))
        *v = rd32(&flash[w & (FLASH_SIZE - 1u)]);
    else if (in(w, SRAM_BASE, SRAM_SIZE))
        *v = rd32(&sram[w - SRAM_BASE]);
    else if (icf_serves(w, &o))
        *v = rd32(&icf_store[o]);
    else if (in(w, FABRIC_BASE, FABRIC_WINDOW) && fab_periph && fab_configured() &&
             (o = (w - FABRIC_BASE) & FAB_ADDR_MASK) < FAB_MEM_SIZE)
        *v = rd32(&fab[o]);
    else
        return false;
    return true;
}

// Aligned instruction word w: bus cost unless the prefetch buffer holds it.
static bool ifetch(uint32_t w, uint32_t *v)
{
    bool hit = fbuf_valid && fbuf_word == w;
    if (!fetch_word(w, v))
        return false;
    if (!hit) {
        fetch_xfer(w, false);
        st_fetch_words++;
    }
    fbuf_word = w;
    fbuf_valid = true;
    return true;
}

// Taken branch/jump/trap: the prefetcher already fetched the word(s) after this insn.
static void wasted_fetch_n(unsigned words)
{
    uint32_t at = ((pc + cur_len - 1u) & ~WORD_MASK) + INSN_LEN;
    in_wasted = true;
    for (unsigned k = 0; k < words; k++, at += INSN_LEN)
        fetch_xfer(at, true);
    in_wasted = false;
    fbuf_valid = false;
    seq_from = cycles;   // -2: the target is known now; prefetched words are dropped
    memset(pf_used, 0, sizeof pf_used);
}

static void wasted_fetch(void)
{
    wasted_fetch_n(1);
}

// cv32e40x_div.sv: the divider runs clz(divisor) + 1 steps (negative signed divisor:
// clz of {~b[30:0], 1}); b = 0 gives the 35-cycle maximum.
static uint32_t div_cost(uint32_t b, bool sgn)
{
    uint32_t v = (sgn && (b >> (XLEN - 1u))) ? (~b << 1) | 1u : b;
    return (v ? (uint32_t)__builtin_clz(v) : XLEN) + COST_DIV_BASE;
}

// ── Interrupts (fabric_irq_i from device models) ────────────────────
static uint32_t irq_mip(void)
{
    return lcd_irq() << IRQ_FABRIC_LSB;
}

static void trap(uint32_t cause, uint32_t tval)
{
    if (exo_map) {   // CONF MIN: no trap support; stop with the cause
        exo_trapped = true;
        csr_mcause = cause;
        csr_mepc = pc;
        csr_mtval = tval;
        return;
    }
    csr_mepc = pc;
    csr_mcause = cause;
    csr_mtval = tval;
    csr_mstatus = (csr_mstatus & ~MSTATUS_MPIE) | ((csr_mstatus & MSTATUS_MIE) ? MSTATUS_MPIE : 0);
    csr_mstatus &= ~MSTATUS_MIE;
    wasted_fetch();
    pc = csr_mtvec & ~MTVEC_MODE_MASK;   // exceptions: vector 0 in both modes
}

// mcycle as the core reads it in EX: includes this insn's fetch (RTL: a timed window starting with
// rdcycle does not see that rdcycle's own XIP miss).
static uint64_t mcycle_now(void)
{
    return mcycle + (csr_mcountinhibit & MCOUNTINHIBIT_CY ? 0u : cycles - step_start);
}

static bool csr_rw(uint32_t n, uint32_t *old, uint32_t v, bool wr)
{
    uint32_t *r = NULL;
    switch (n) {
    case CSR_MSTATUS: r = &csr_mstatus; break;
    case CSR_MIE: r = &csr_mie; v &= IRQ_MASK; break;
    case CSR_MTVEC: r = &csr_mtvec; break;
    case CSR_MCOUNTINHIBIT: r = &csr_mcountinhibit; break;
    case CSR_MSCRATCH: r = &csr_mscratch; break;
    case CSR_MEPC: r = &csr_mepc; break;
    case CSR_MCAUSE: r = &csr_mcause; break;
    case CSR_MTVAL: r = &csr_mtval; break;
    case CSR_MCYCLE: case CSR_CYCLE: *old = (uint32_t)mcycle_now(); break;
    case CSR_MCYCLEH: case CSR_CYCLEH: *old = (uint32_t)(mcycle_now() >> 32); break;
    case CSR_MINSTRET: case CSR_INSTRET: *old = (uint32_t)minstret; break;
    case CSR_MINSTRETH: case CSR_INSTRETH: *old = (uint32_t)(minstret >> 32); break;
    case CSR_MIP: *old = irq_mip(); break;
    case CSR_MISA: case CSR_MHARTID: *old = 0; break;
    default:
        warn("unknown csr %03X at pc %08X", n, pc);
        *old = 0;
        return true;
    }
    if (r) {
        *old = *r;
        if (wr)
            *r = v;
    } else if (wr && n == CSR_MCYCLE)
        mcycle = (mcycle & ~(uint64_t)UINT32_MAX) | v;
    return true;
}

static int32_t sx(uint32_t v, unsigned bits)
{
    return (int32_t)(v << (32u - bits)) >> (32u - bits);
}

// ── Compressed (Zca/Zcb/Zcmp) → 32-bit expansion ────────────────────
// Expansions run through the normal 32-bit path; Zcmp push/pop/mv are micro-op sequences.
#define C_ILLEGAL   0u   // never a valid 32-bit insn (low bits != 11)
#define C_ZCMP      1u
#define C_REG_BASE  8u   // rd'/rs1'/rs2' = x8..x15
enum { CQ0 = 0, CQ1 = 1, CQ2 = 2 };
enum { C0_ADDI4SPN = 0, C0_LW = 2, C0_ZCB = 4, C0_SW = 6 };
enum { C1_ADDI = 0, C1_JAL = 1, C1_LI = 2, C1_LUI = 3, C1_ARITH = 4, C1_J = 5, C1_BEQZ = 6, C1_BNEZ = 7 };
enum { C2_SLLI = 0, C2_LWSP = 2, C2_JR_MV_ADD = 4, C2_ZCMP = 5, C2_SWSP = 6 };
// Zcb loads/stores (quadrant 0, funct6) and unary ops (quadrant 1, rs2' field).
enum { ZCB_LBU = 0x20, ZCB_LH = 0x21, ZCB_SB = 0x22, ZCB_SH = 0x23 };
enum { ZCB_ZEXTB = 0, ZCB_SEXTB = 1, ZCB_ZEXTH = 2, ZCB_SEXTH = 3, ZCB_NOT = 5 };
enum { CA_SRLI = 0, CA_SRAI = 1, CA_ANDI = 2, CA_REG = 3 };
enum { CR_SUB = 0, CR_XOR = 1, CR_OR = 2, CR_AND = 3, CR_MUL = 2, CR_UNARY = 3 };
// Zcmp: inst[12:8] for push/pop, inst[12:10] + inst[6:5] for the moves.
enum { ZCMP_PUSH = 0x18, ZCMP_POP = 0x1A, ZCMP_POPRETZ = 0x1C, ZCMP_POPRET = 0x1E };
#define ZCMP_MV      3u
#define ZCMP_MVSA01  1u
#define ZCMP_MVA01S  3u
#define ZCMP_RLIST_MIN 4u    // {ra}
#define ZCMP_RLIST_ALL 15u   // {ra, s0-s11}
#define ZCMP_ALL_REGS  13u
#define ZCMP_RLIST_OFS 3u    // regs = rlist - 3 below ZCMP_RLIST_ALL
#define STACK_ALIGN    16u
#define FIRST_HI_SREG  18u   // s2 = x18
#define ZCB_RS1_IMM    0x604u   // sext.b imm field (sext.h = +1)
#define ZCB_SEXTH_IMM  0x605u
#define SRAI_IMM       0x400u   // f7 F7_ALT in imm[11:5]

static uint32_t bit(uint32_t v, unsigned b)
{
    return (v >> b) & 1u;
}

static uint32_t bits(uint32_t v, unsigned hi, unsigned lo)
{
    return (v >> lo) & ((1u << (hi - lo + 1u)) - 1u);
}

static uint32_t enc_i(uint32_t op, uint32_t f3, uint32_t rd, uint32_t rs1, int32_t imm)
{
    return ((uint32_t)imm << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op;
}

static uint32_t enc_r(uint32_t f3, uint32_t f7, uint32_t rd, uint32_t rs1, uint32_t rs2)
{
    return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | OP_OP;
}

static uint32_t enc_s(uint32_t f3, uint32_t rs1, uint32_t rs2, uint32_t imm)
{
    return (bits(imm, 11, 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (bits(imm, 4, 0) << 7) | OP_STORE;
}

static uint32_t enc_b(uint32_t f3, uint32_t rs1, int32_t off)
{
    uint32_t o = (uint32_t)off;
    return (bit(o, 12) << 31) | (bits(o, 10, 5) << 25) | (rs1 << 15) | (f3 << 12) | (bits(o, 4, 1) << 8) |
           (bit(o, 11) << 7) | OP_BRANCH;
}

static uint32_t enc_j(uint32_t rd, int32_t off)
{
    uint32_t o = (uint32_t)off;
    return (bit(o, 20) << 31) | (bits(o, 10, 1) << 21) | (bit(o, 11) << 20) | (bits(o, 19, 12) << 12) |
           (rd << 7) | OP_JAL;
}

static int32_t cj_off(uint32_t h)
{
    return sx((bit(h, 12) << 11) | (bit(h, 11) << 4) | (bits(h, 10, 9) << 8) | (bit(h, 8) << 10) |
              (bit(h, 7) << 6) | (bit(h, 6) << 7) | (bits(h, 5, 3) << 1) | (bit(h, 2) << 5), 12);
}

static int32_t cb_off(uint32_t h)
{
    return sx((bit(h, 12) << 8) | (bits(h, 11, 10) << 3) | (bits(h, 6, 5) << 6) | (bits(h, 4, 3) << 1) |
              (bit(h, 2) << 5), 9);
}

static uint32_t expand_q0(uint32_t h)
{
    uint32_t rdp = C_REG_BASE + bits(h, 4, 2), rs1p = C_REG_BASE + bits(h, 9, 7);
    uint32_t wimm = (bits(h, 12, 10) << 3) | (bit(h, 6) << 2) | (bit(h, 5) << 6);
    switch (bits(h, 15, 13)) {
    case C0_ADDI4SPN: {
        uint32_t imm = (bits(h, 12, 11) << 4) | (bits(h, 10, 7) << 6) | (bit(h, 6) << 2) | (bit(h, 5) << 3);
        return imm ? enc_i(OP_IMM, 0, rdp, REG_SP, (int32_t)imm) : C_ILLEGAL;
    }
    case C0_LW: return enc_i(OP_LOAD, 2, rdp, rs1p, (int32_t)wimm);
    case C0_SW: return enc_s(2, rs1p, rdp, wimm);
    case C0_ZCB: {
        uint32_t bimm = bit(h, 6) | (bit(h, 5) << 1), himm = bit(h, 5) << 1;
        switch (bits(h, 15, 10)) {
        case ZCB_LBU: return enc_i(OP_LOAD, 4, rdp, rs1p, (int32_t)bimm);
        case ZCB_LH: return enc_i(OP_LOAD, bit(h, 6) ? 1 : 5, rdp, rs1p, (int32_t)himm);
        case ZCB_SB: return enc_s(0, rs1p, rdp, bimm);
        case ZCB_SH: return bit(h, 6) ? C_ILLEGAL : enc_s(1, rs1p, rdp, himm);
        }
        return C_ILLEGAL;
    }
    }
    return C_ILLEGAL;
}

static uint32_t expand_q1(uint32_t h)
{
    uint32_t rd = bits(h, 11, 7), rdp = C_REG_BASE + bits(h, 9, 7), rs2p = C_REG_BASE + bits(h, 4, 2);
    int32_t imm6 = sx((bit(h, 12) << 5) | bits(h, 6, 2), 6);
    switch (bits(h, 15, 13)) {
    case C1_ADDI: return enc_i(OP_IMM, 0, rd, rd, imm6);
    case C1_JAL: return enc_j(REG_RA, cj_off(h));
    case C1_LI: return enc_i(OP_IMM, 0, rd, 0, imm6);
    case C1_LUI:
        if (rd == REG_SP) {
            int32_t imm = sx((bit(h, 12) << 9) | (bit(h, 6) << 4) | (bit(h, 5) << 6) | (bits(h, 4, 3) << 7) |
                             (bit(h, 2) << 5), 10);
            return imm ? enc_i(OP_IMM, 0, REG_SP, REG_SP, imm) : C_ILLEGAL;
        }
        return imm6 ? (((uint32_t)imm6 << 12) | (rd << 7) | OP_LUI) : C_ILLEGAL;
    case C1_ARITH:
        switch (bits(h, 11, 10)) {
        case CA_SRLI: return bit(h, 12) ? C_ILLEGAL : enc_i(OP_IMM, 5, rdp, rdp, (int32_t)bits(h, 6, 2));
        case CA_SRAI: return bit(h, 12) ? C_ILLEGAL : enc_i(OP_IMM, 5, rdp, rdp, (int32_t)(SRAI_IMM | bits(h, 6, 2)));
        case CA_ANDI: return enc_i(OP_IMM, 7, rdp, rdp, imm6);
        }
        if (!bit(h, 12))
            switch (bits(h, 6, 5)) {
            case CR_SUB: return enc_r(0, F7_ALT, rdp, rdp, rs2p);
            case CR_XOR: return enc_r(4, F7_BASE, rdp, rdp, rs2p);
            case CR_OR: return enc_r(6, F7_BASE, rdp, rdp, rs2p);
            case CR_AND: return enc_r(7, F7_BASE, rdp, rdp, rs2p);
            }
        if (bits(h, 6, 5) == CR_MUL)
            return enc_r(0, F7_MULDIV, rdp, rdp, rs2p);
        if (bits(h, 6, 5) == CR_UNARY)
            switch (bits(h, 4, 2)) {
            case ZCB_ZEXTB: return enc_i(OP_IMM, 7, rdp, rdp, (int32_t)BYTE_MASK);
            case ZCB_SEXTB: return enc_i(OP_IMM, 1, rdp, rdp, (int32_t)ZCB_RS1_IMM);
            case ZCB_ZEXTH: return enc_r(4, F7_ZEXTH, rdp, rdp, 0);
            case ZCB_SEXTH: return enc_i(OP_IMM, 1, rdp, rdp, (int32_t)ZCB_SEXTH_IMM);
            case ZCB_NOT: return enc_i(OP_IMM, 4, rdp, rdp, -1);
            }
        return C_ILLEGAL;
    case C1_J: return enc_j(0, cj_off(h));
    case C1_BEQZ: return enc_b(0, rdp, cb_off(h));
    case C1_BNEZ: return enc_b(1, rdp, cb_off(h));
    }
    return C_ILLEGAL;
}

static uint32_t expand_q2(uint32_t h)
{
    uint32_t rd = bits(h, 11, 7), rs2 = bits(h, 6, 2);
    switch (bits(h, 15, 13)) {
    case C2_SLLI: return bit(h, 12) ? C_ILLEGAL : enc_i(OP_IMM, 1, rd, rd, (int32_t)rs2);
    case C2_LWSP: {
        uint32_t imm = (bit(h, 12) << 5) | (bits(h, 6, 4) << 2) | (bits(h, 3, 2) << 6);
        return rd ? enc_i(OP_LOAD, 2, rd, REG_SP, (int32_t)imm) : C_ILLEGAL;
    }
    case C2_JR_MV_ADD:
        if (!bit(h, 12)) {
            if (rs2)
                return enc_r(0, F7_BASE, rd, 0, rs2);                      // c.mv
            return rd ? enc_i(OP_JALR, 0, 0, rd, 0) : C_ILLEGAL;          // c.jr
        }
        if (!rs2)
            return rd ? enc_i(OP_JALR, 0, REG_RA, rd, 0) : INSN_EBREAK;  // c.jalr / c.ebreak
        return enc_r(0, F7_BASE, rd, rd, rs2);                             // c.add
    case C2_SWSP: return enc_s(2, REG_SP, rs2, (bits(h, 12, 9) << 2) | (bits(h, 8, 7) << 6));
    case C2_ZCMP:
        switch (bits(h, 12, 8)) {
        case ZCMP_PUSH: case ZCMP_POP: case ZCMP_POPRETZ: case ZCMP_POPRET:
            return bits(h, 7, 4) >= ZCMP_RLIST_MIN ? C_ZCMP : C_ILLEGAL;
        }
        if (bits(h, 12, 10) == ZCMP_MV && (bits(h, 6, 5) == ZCMP_MVA01S ||
                                            (bits(h, 6, 5) == ZCMP_MVSA01 && bits(h, 9, 7) != bits(h, 4, 2))))
            return C_ZCMP;
        return C_ILLEGAL;
    }
    return C_ILLEGAL;
}

static uint32_t expand_c(uint32_t h)
{
    switch (h & INSN_LEN_MASK) {
    case CQ0: return expand_q0(h);
    case CQ1: return expand_q1(h);
    case CQ2: return expand_q2(h);
    }
    return C_ILLEGAL;
}

// Zcmp register list: index k -> ra, s0, s1, s2..s11.
static uint32_t zcmp_reg(unsigned k)
{
    static const uint8_t first[] = {REG_RA, REG_S0, REG_S1};
    return k < sizeof first ? first[k] : FIRST_HI_SREG + k - sizeof first;
}

// s-register for the 3-bit Zcmp move fields: s0, s1, s2..s7.
static uint32_t zcmp_sreg(uint32_t f)
{
    return zcmp_reg(f + 1u);
}

static unsigned zcmp_nregs(uint32_t h)
{
    uint32_t rlist = bits(h, 7, 4);
    return rlist == ZCMP_RLIST_ALL ? ZCMP_ALL_REGS : rlist - ZCMP_RLIST_OFS;
}

// Text as objdump prints it (decoder check, -X).
static void zcmp_text(uint32_t h, char *s, size_t n)
{
    static const char *const names[] = {"cm.push", "cm.pop", "cm.popretz", "cm.popret"};
    uint32_t op = bits(h, 12, 8);
    if (bits(h, 12, 10) == ZCMP_MV) {
        snprintf(s, n, "%s s%u,s%u", bits(h, 6, 5) == ZCMP_MVSA01 ? "cm.mvsa01" : "cm.mva01s",
                 bits(h, 9, 7), bits(h, 4, 2));
        return;
    }
    unsigned nr = zcmp_nregs(h);
    uint32_t adj = (nr * 4u + STACK_ALIGN - 1u) / STACK_ALIGN * STACK_ALIGN + bits(h, 3, 2) * STACK_ALIGN;
    char rl[32];
    if (nr == 1) snprintf(rl, sizeof rl, "{ra}");
    else if (nr == 2) snprintf(rl, sizeof rl, "{ra,s0}");
    else snprintf(rl, sizeof rl, "{ra,s0-s%u}", nr - 2u);
    snprintf(s, n, "%s %s,%s%u", names[(op - ZCMP_PUSH) / 2u], rl, op == ZCMP_PUSH ? "-" : "", adj);
}

// Zcmp micro-op sequence; false = trapped.
static bool exec_zcmp(uint32_t h, uint32_t *next)
{
    if (bits(h, 12, 10) == ZCMP_MV) {
        uint32_t r1 = zcmp_sreg(bits(h, 9, 7)), r2 = zcmp_sreg(bits(h, 4, 2));
        charge(C_EXEC, COST_ZCMP_MV);
        if (bits(h, 6, 5) == ZCMP_MVSA01) {
            uint32_t a0 = x[REG_A0], a1 = x[REG_A1];
            x[r1] = a0;
            x[r2] = a1;
        } else {
            uint32_t s1 = x[r1], s2 = x[r2];
            x[REG_A0] = s1;
            x[REG_A1] = s2;
        }
        return true;
    }
    uint32_t op = bits(h, 12, 8);
    unsigned nr = zcmp_nregs(h);
    uint32_t adj = (nr * 4u + STACK_ALIGN - 1u) / STACK_ALIGN * STACK_ALIGN + bits(h, 3, 2) * STACK_ALIGN;
    uint32_t sp = x[REG_SP];
    uint32_t addr = op == ZCMP_PUSH ? sp - 4u : sp + adj - 4u;
    // Highest register at the highest address.
    for (unsigned k = nr; k-- > 0; addr -= 4u) {
        uint32_t r = zcmp_reg(k), v = x[r];
        if (!bus(addr, 4, &v, op == ZCMP_PUSH)) {
            trap(op == ZCMP_PUSH ? EXC_STORE_FAULT : EXC_LOAD_FAULT, addr);
            return false;
        }
        if (op != ZCMP_PUSH)
            x[r] = v;
    }
    x[REG_SP] = op == ZCMP_PUSH ? sp - adj : sp + adj;
    if (op == ZCMP_POPRETZ)
        x[REG_A0] = 0;
    if (op == ZCMP_POPRETZ || op == ZCMP_POPRET) {
        *next = x[REG_RA] & ~1u;
        wasted_fetch();
    }
    return true;
}

// ── Zba/Zbb/Zbs ─────────────────────────────────────────────────────
static uint32_t rol32(uint32_t a, uint32_t s)
{
    s &= SHAMT_MASK;
    return s ? (a << s) | (a >> (XLEN - s)) : a;
}

static uint32_t ror32(uint32_t a, uint32_t s)
{
    s &= SHAMT_MASK;
    return s ? (a >> s) | (a << (XLEN - s)) : a;
}

static uint32_t orc_b(uint32_t a)
{
    uint32_t r = 0;
    for (unsigned i = 0; i < XLEN; i += BYTE_BITS)
        if ((a >> i) & BYTE_MASK)
            r |= BYTE_MASK << i;
    return r;
}

// OP register-register ops (base, M, Zba/Zbb/Zbs); false = illegal.
static bool exec_op(uint32_t f7, uint32_t f3, uint32_t rs2, uint32_t a, uint32_t b, uint32_t *res)
{
    uint32_t sh = b & SHAMT_MASK;
    switch (ZKEY(f7, f3)) {
    case ZKEY(F7_BASE, 0): *res = a + b; break;
    case ZKEY(F7_BASE, 1): *res = a << sh; break;
    case ZKEY(F7_BASE, 2): *res = (int32_t)a < (int32_t)b; break;
    case ZKEY(F7_BASE, 3): *res = a < b; break;
    case ZKEY(F7_BASE, 4): *res = a ^ b; break;
    case ZKEY(F7_BASE, 5): *res = a >> sh; break;
    case ZKEY(F7_BASE, 6): *res = a | b; break;
    case ZKEY(F7_BASE, 7): *res = a & b; break;
    case ZKEY(F7_ALT, 0): *res = a - b; break;
    case ZKEY(F7_ALT, 4): *res = ~(a ^ b); break;   // xnor
    case ZKEY(F7_ALT, 5): *res = (uint32_t)((int32_t)a >> sh); break;
    case ZKEY(F7_ALT, 6): *res = a | ~b; break;     // orn
    case ZKEY(F7_ALT, 7): *res = a & ~b; break;     // andn
    case ZKEY(F7_MULDIV, 0): *res = a * b; break;
    case ZKEY(F7_MULDIV, 1): *res = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(int32_t)b) >> 32); charge(C_EXEC, COST_MULH); break;
    case ZKEY(F7_MULDIV, 2): *res = (uint32_t)(((int64_t)(int32_t)a * (int64_t)(uint64_t)b) >> 32); charge(C_EXEC, COST_MULH); break;
    case ZKEY(F7_MULDIV, 3): *res = (uint32_t)(((uint64_t)a * (uint64_t)b) >> 32); charge(C_EXEC, COST_MULH); break;
    case ZKEY(F7_MULDIV, 4): *res = b == 0 ? UINT32_MAX : ((int32_t)a == INT32_MIN && (int32_t)b == -1) ? a
                                   : (uint32_t)((int32_t)a / (int32_t)b); charge(C_EXEC, div_cost(b, true)); break;
    case ZKEY(F7_MULDIV, 5): *res = b == 0 ? UINT32_MAX : a / b; charge(C_EXEC, div_cost(b, false)); break;
    case ZKEY(F7_MULDIV, 6): *res = b == 0 ? a : ((int32_t)a == INT32_MIN && (int32_t)b == -1) ? 0
                                   : (uint32_t)((int32_t)a % (int32_t)b); charge(C_EXEC, div_cost(b, true)); break;
    case ZKEY(F7_MULDIV, 7): *res = b == 0 ? a : a % b; charge(C_EXEC, div_cost(b, false)); break;
    case ZKEY(F7_SHADD, 2): *res = (a << 1) + b; break;
    case ZKEY(F7_SHADD, 4): *res = (a << 2) + b; break;
    case ZKEY(F7_SHADD, 6): *res = (a << 3) + b; break;
    case ZKEY(F7_MINMAX, 4): *res = (int32_t)a < (int32_t)b ? a : b; break;
    case ZKEY(F7_MINMAX, 5): *res = a < b ? a : b; break;
    case ZKEY(F7_MINMAX, 6): *res = (int32_t)a > (int32_t)b ? a : b; break;
    case ZKEY(F7_MINMAX, 7): *res = a > b ? a : b; break;
    case ZKEY(F7_ROT, 1): *res = rol32(a, b); break;
    case ZKEY(F7_ROT, 5): *res = ror32(a, b); break;
    case ZKEY(F7_ZEXTH, 4): if (rs2) return false; *res = a & HALF_MASK; break;
    case ZKEY(F7_BCLR, 1): *res = a & ~(1u << sh); break;
    case ZKEY(F7_BCLR, 5): *res = (a >> sh) & 1u; break;   // bext
    case ZKEY(F7_BSET, 1): *res = a | (1u << sh); break;
    case ZKEY(F7_BINV, 1): *res = a ^ (1u << sh); break;
    default: return false;
    }
    return true;
}

// OP-IMM shifts and Zbb/Zbs immediate ops (f3 1 and 5); false = illegal.
static bool exec_imm_shift(uint32_t f7, uint32_t f3, uint32_t sh, uint32_t a, uint32_t *res)
{
    switch (ZKEY(f7, f3)) {
    case ZKEY(F7_BASE, 1): *res = a << sh; break;
    case ZKEY(F7_BASE, 5): *res = a >> sh; break;
    case ZKEY(F7_ALT, 5): *res = (uint32_t)((int32_t)a >> sh); break;
    case ZKEY(F7_ROT, 5): *res = ror32(a, sh); break;
    case ZKEY(F7_BCLR, 1): *res = a & ~(1u << sh); break;
    case ZKEY(F7_BCLR, 5): *res = (a >> sh) & 1u; break;   // bexti
    case ZKEY(F7_BSET, 1): *res = a | (1u << sh); break;
    case ZKEY(F7_BINV, 1): *res = a ^ (1u << sh); break;
    case ZKEY(F7_BSET, 5): if (sh != ORCB_SHAMT) return false; *res = orc_b(a); break;
    case ZKEY(F7_BINV, 5): if (sh != REV8_SHAMT) return false; *res = __builtin_bswap32(a); break;
    case ZKEY(F7_ROT, 1):
        switch (sh) {
        case UN_CLZ: *res = a ? (uint32_t)__builtin_clz(a) : XLEN; break;
        case UN_CTZ: *res = a ? (uint32_t)__builtin_ctz(a) : XLEN; break;
        case UN_CPOP: *res = (uint32_t)__builtin_popcount(a); break;
        case UN_SEXTB: *res = (uint32_t)sx(a, BYTE_BITS); break;
        case UN_SEXTH: *res = (uint32_t)sx(a, HALF_BITS); break;
        default: return false;
        }
        break;
    default: return false;
    }
    return true;
}

static void track_sp(void)
{
    if (x[REG_SP] < st_min_sp && in(x[REG_SP], SRAM_BASE, SRAM_SIZE + 1u))
        st_min_sp = x[REG_SP];
    // Two consecutive insns outside SRAM (la sp = auipc+addi passes through one).
    static unsigned sp_out;
    if (!in(x[REG_SP], SRAM_BASE, SRAM_SIZE + 1u) && x[REG_SP] != 0) {
        if (++sp_out == 2)
            warn("sp %08X left SRAM at pc %08X (stack overflow?)", x[REG_SP], pc);
    } else
        sp_out = 0;
}

static uint32_t fab_hash(void)
{
    uint32_t hsh = FNV_OFFSET;
    if (exo_map) {
        for (uint32_t y = 0; y < EXO_LCD_H; y++)
            for (uint32_t x = 0; x < EXO_LCD_W; x++)
                hsh = (hsh ^ exo_lcd[y][x]) * FNV_PRIME;
        return hsh;
    }
    if (lcd_on) {   // panel content: RGB565 of the rows shown so far
        for (uint32_t y = 0; y < LCD_H; y++)
            for (uint32_t x = 0; x < LCD_W; x++)
                hsh = (hsh ^ lcd_pal[lcd_img[y][x]]) * FNV_PRIME;
        return hsh;
    }
    for (uint32_t i = 0; i < FAB_MEM_SIZE; i++)
        hsh = (hsh ^ fab[i]) * FNV_PRIME;
    return hsh;
}

static bool dump_key_wanted(uint32_t key)
{
    for (unsigned i = 0; i < dump_keys_n; i++)
        if (dump_keys[i] == key)
            return true;
    return false;
}

static void load_dump_keys(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) {
        perror(path);
        exit(2);
    }
    char line[KEY_PATH_LEN];
    while (fgets(line, sizeof line, f) && dump_keys_n < DUMP_KEYS_MAX) {
        char *end;
        unsigned long k = strtoul(line, &end, 0);
        if (end != line)
            dump_keys[dump_keys_n++] = (uint32_t)k;
    }
    fclose(f);
}

// -m marker hit: timestamp; with -K/-H the frame hash, with -K/-k the frame PPM, keyed by the
// previous hit's key.
static void mark_hit(void)
{
    uint64_t t = exo_on ? exo_t0 : cycles;   // -x: the marker insn's fetch strobe (RTL harness: same)
    if (mark_n < MARK_MAX)
        mark_at[mark_n++] = t;
    if (!hash_f && !dump_dir)
        return;
    if (prev_key_valid && hash_f) {
        if (exo_map)   // -xm: + cycle of the marker fetch (exo_vsim prints the same columns)
            fprintf(hash_f, "%u %08X %" PRIu64 "\n", prev_key, fab_hash(), t);
        else
            fprintf(hash_f, "%u %08X\n", prev_key, fab_hash());
    }
    if (prev_key_valid && dump_dir && dump_key_wanted(prev_key)) {
        char path[KEY_PATH_LEN];
        snprintf(path, sizeof path, "%s/key_%u.ppm", dump_dir, prev_key);
        fb_dump(path);
    }
    // Free peek (no bus cost).
    prev_key_valid = true;
    if (exo_map && (key_addr & ~EXO_MEM_MASK) == EXO_SEL_RAM)
        prev_key = rd32(&exo_ram[key_addr & (EXO_RAM_SIZE - 1u)]);
    else if (in(key_addr, PSRAM_BASE, PSRAM_SIZE))
        prev_key = rd32(&psram[key_addr - PSRAM_BASE]);
    else if (in(key_addr, SRAM_BASE, SRAM_SIZE))
        prev_key = rd32(&sram[key_addr - SRAM_BASE]);
    else if (fdw_size && in(key_addr, fdw_base, fdw_size - INSN_LEN + 1u))
        prev_key = rd32(&fdw_store[key_addr - fdw_base]);
    else
        prev_key_valid = false;
}

static void busmon_store(uint32_t v)
{
    if (v >> WIN_MAGIC_SH != WIN_MAGIC)
        return;
    if ((v >> WIN_OPEN_BIT) & 1u) {
        win_open = true;
        win_id = v & WIN_ID_MASK;
        win_cyc = cycles;
        win_ibus = st_ibus;
        win_dbus = st_dbus;
        win_xip = st_xip_miss;
        win_psram = st_psram_rd + st_psram_wr;
    } else if (win_open) {
        win_open = false;
        printf("BUSMON win %u cycles %" PRIu64 " fetch %" PRIu64 " data %" PRIu64 " flash_fills %" PRIu64
               " psram_xfers %" PRIu64 "\n", win_id, cycles - win_cyc, st_ibus - win_ibus, st_dbus - win_dbus,
               st_xip_miss - win_xip, st_psram_rd + st_psram_wr - win_psram);
    }
}

typedef enum { RUN, STOP_WFI, STOP_LIMIT, STOP_HANG } stop_t;

// Pending enabled interrupt (MIE set): enter its handler before the next insn.
static bool take_irq(void)
{
    uint32_t q = csr_mie ? irq_mip() & csr_mie : 0;
    if (!q || !(csr_mstatus & MSTATUS_MIE))
        return false;
    uint32_t id = IRQ_ID_MAX - (uint32_t)__builtin_clz(q);
    trap(MCAUSE_IRQ | id, 0);
    if (csr_mtvec & MTVEC_VECTORED)
        pc += INSN_LEN * id;
    st_irqs++;
    return true;
}

// wfi: sleep until an enabled interrupt is pending (wakes even with MIE clear); false = never.
static bool wfi_sleep(void)
{
    while (!(irq_mip() & csr_mie)) {
        uint64_t t = csr_mie ? lcd_next_event() : NO_EVENT;
        if (t == NO_EVENT)
            return false;
        if (t > cycles)
            charge(C_SLEEP, (uint32_t)(t - cycles));
    }
    return true;
}

static stop_t step(void)
{
    uint32_t insn, w0, w1, half;
    cur_len = INSN_LEN;
    if (take_irq())
        return RUN;
    if ((pc & 1u) || !ifetch(pc & ~WORD_MASK, &w0)) {
        trap(EXC_INSN_FAULT, pc);
        return RUN;
    }
    half = (pc & INSN_C_LEN) ? w0 >> HALF_BITS : w0 & HALF_MASK;
    if ((half & INSN_LEN_MASK) != INSN_32BIT) {
        cur_len = INSN_C_LEN;
        insn = expand_c(half);
        st_c_insns++;
    } else if (pc & INSN_C_LEN) {
        if (!ifetch((pc & ~WORD_MASK) + INSN_LEN, &w1)) {
            trap(EXC_INSN_FAULT, pc);
            return RUN;
        }
        insn = half | (w1 << HALF_BITS);
    } else
        insn = w0;
    exec_start = cycles;
    if (pc == mark_pc)
        mark_hit();
    if (in(pc, SRAM_BASE, SRAM_SIZE))
        st_sram_insns++;
    insns++;
    uint32_t next = pc + cur_len;
    if (insn == C_ILLEGAL) {
        trap(EXC_ILLEGAL, half);
        return RUN;
    }
    if (insn == C_ZCMP) {
        if (exec_zcmp(half, &next)) {
            pc = next;
            track_sp();
        }
        return RUN;
    }
    uint32_t op = insn & 0x7Fu, rd = (insn >> 7) & 0x1Fu, f3 = (insn >> 12) & F3_MASK;
    uint32_t rs1 = (insn >> 15) & 0x1Fu, rs2 = (insn >> 20) & 0x1Fu, f7 = insn >> 25;
    uint32_t a = x[rs1], b = x[rs2], res = 0;
    bool wb = false;
    int32_t imm_i = sx(insn >> 20, 12);
    int32_t imm_s = sx(((insn >> 25) << 5) | ((insn >> 7) & 0x1Fu), 12);
    int32_t imm_b = sx(((insn >> 31) << 12) | (((insn >> 7) & 1u) << 11) | (((insn >> 25) & 0x3Fu) << 5) |
                       (((insn >> 8) & 0xFu) << 1), 13);
    int32_t imm_j = sx(((insn >> 31) << 20) | (((insn >> 12) & 0xFFu) << 12) | (((insn >> 20) & 1u) << 11) |
                       (((insn >> 21) & 0x3FFu) << 1), 21);

    switch (op) {
    case OP_LUI: res = insn & 0xFFFFF000u; wb = true; break;
    case OP_AUIPC: res = pc + (insn & 0xFFFFF000u); wb = true; break;
    case OP_JAL: res = next; wb = true; next = pc + (uint32_t)imm_j; wasted_fetch(); break;
    case OP_JALR: res = next; wb = true; next = (a + (uint32_t)imm_i) & ~1u; wasted_fetch(); break;
    case OP_BRANCH: {
        bool t;
        switch (f3) {
        case 0: t = a == b; break;
        case 1: t = a != b; break;
        case 4: t = (int32_t)a < (int32_t)b; break;
        case 5: t = (int32_t)a >= (int32_t)b; break;
        case 6: t = a < b; break;
        case 7: t = a >= b; break;
        default: trap(EXC_ILLEGAL, insn); return RUN;
        }
        if (t) {
            if (pc + (uint32_t)imm_b == pc)
                return STOP_HANG;
            next = pc + (uint32_t)imm_b;
            wasted_fetch_n(cur_len == INSN_C_LEN && (pc & INSN_C_LEN) ? BR_UPPER_WASTE : 1u);
        }
        break;
    }
    case OP_LOAD: {
        uint32_t ea = a + (uint32_t)imm_i, v;
        unsigned size = 1u << (f3 & 3u);
        if ((f3 & 3u) == 3u || !bus_data(ea, size, &v, false)) {
            trap((f3 & 3u) == 3u ? EXC_ILLEGAL : EXC_LOAD_FAULT, ea);
            return RUN;
        }
        switch (f3) {
        case 0: res = (uint32_t)sx(v, 8); break;
        case 1: res = (uint32_t)sx(v, 16); break;
        case 2: res = v; break;
        case 4: res = v & 0xFFu; break;
        case 5: res = v & 0xFFFFu; break;
        default: trap(EXC_ILLEGAL, insn); return RUN;
        }
        wb = true;
        break;
    }
    case OP_STORE: {
        uint32_t ea = a + (uint32_t)imm_s, v = b;
        if (f3 > 2 || !bus_data(ea, 1u << f3, &v, true)) {
            trap(f3 > 2 ? EXC_ILLEGAL : EXC_STORE_FAULT, ea);
            return RUN;
        }
        if (lr_valid && (ea & ~3u) == lr_addr)
            lr_valid = false;
        if (busmon)
            busmon_store(b);
        break;
    }
    case OP_IMM: {
        switch (f3) {
        case 0: res = a + (uint32_t)imm_i; break;
        case 2: res = (int32_t)a < imm_i; break;
        case 3: res = a < (uint32_t)imm_i; break;
        case 4: res = a ^ (uint32_t)imm_i; break;
        case 6: res = a | (uint32_t)imm_i; break;
        case 7: res = a & (uint32_t)imm_i; break;
        default:
            if (!exec_imm_shift(f7, f3, rs2, a, &res)) {
                trap(EXC_ILLEGAL, insn);
                return RUN;
            }
        }
        wb = true;
        break;
    }
    case OP_OP:
        if (!exec_op(f7, f3, rs2, a, b, &res)) {
            trap(EXC_ILLEGAL, insn);
            return RUN;
        }
        wb = true;
        break;
    case OP_AMO: {
        uint32_t f5 = insn >> AMO_F5_SHIFT, v, nv;
        if (f3 != 2 || !bus(a, 4, &v, false)) {
            trap(f3 != 2 ? EXC_ILLEGAL : EXC_LOAD_FAULT, a);
            return RUN;
        }
        res = v;
        wb = true;
        switch (f5) {
        case AMO_LR: lr_addr = a; lr_valid = true; goto amo_done;          // LR.W
        case AMO_SC:
            if (lr_valid && lr_addr == a) {
                nv = b;
                bus(a, 4, &nv, true);
                res = 0;
            } else
                res = 1;
            lr_valid = false;
            goto amo_done;
        case AMO_SWAP: nv = b; break;
        case AMO_ADD: nv = v + b; break;
        case AMO_XOR: nv = v ^ b; break;
        case AMO_AND: nv = v & b; break;
        case AMO_OR: nv = v | b; break;
        case AMO_MIN: nv = (int32_t)v < (int32_t)b ? v : b; break;
        case AMO_MAX: nv = (int32_t)v > (int32_t)b ? v : b; break;
        case AMO_MINU: nv = v < b ? v : b; break;
        case AMO_MAXU: nv = v > b ? v : b; break;
        default: trap(EXC_ILLEGAL, insn); return RUN;
        }
        bus(a, 4, &nv, true);
    amo_done:
        break;
    }
    case OP_MISC_MEM: break;   // fence / fence.i
    case OP_SYSTEM:
        if (f3 == 0) {
            if (insn == INSN_WFI) {
                pc = next;
                if (!wfi_sleep())
                    return STOP_WFI;
                break;
            }
            if (insn == INSN_MRET) {
                next = csr_mepc;
                csr_mstatus = (csr_mstatus & ~MSTATUS_MIE) | ((csr_mstatus & MSTATUS_MPIE) ? MSTATUS_MIE : 0);
                csr_mstatus |= MSTATUS_MPIE;
                wasted_fetch();
                break;
            }
            if (insn == INSN_ECALL || insn == INSN_EBREAK) {
                trap(EXC_ECALL_M, 0);
                return RUN;
            }
            trap(EXC_ILLEGAL, insn);
            return RUN;
        } else {
            uint32_t n = insn >> 20, old, src = (f3 & 4u) ? rs1 : a, nv;
            bool wr;
            switch (f3 & 3u) {
            case 1: nv = src; wr = true; break;
            case 2: csr_rw(n, &old, 0, false); nv = old | src; wr = rs1 != 0; break;
            case 3: csr_rw(n, &old, 0, false); nv = old & ~src; wr = rs1 != 0; break;
            default: trap(EXC_ILLEGAL, insn); return RUN;
            }
            csr_rw(n, &old, nv, wr);
            res = old;
            wb = true;
        }
        break;
    case OP_CCX:
        if (!exo_ccx) { trap(EXC_ILLEGAL, insn); return RUN; }
        res = (f3 & 1u) ? (uint32_t)(((int64_t)(int32_t)a * (int32_t)b) >> EXO_CCX_FIXSHIFT) : a * b;
        wb = true;
        break;
    default:
        trap(EXC_ILLEGAL, insn);
        return RUN;
    }
    if (wb && rd)
        x[rd] = res;
    pc = next;
    track_sp();
    return RUN;
}

// Would step() execute this 32-bit insn (not trap illegal)? Mirrors its decode.
static bool legal32(uint32_t insn)
{
    uint32_t f3 = (insn >> 12) & F3_MASK, rs2 = (insn >> 20) & REG_MASK, f7 = insn >> 25, res;
    switch (insn & OPCODE_MASK) {
    case OP_LUI: case OP_AUIPC: case OP_JAL: case OP_JALR: case OP_MISC_MEM: return true;
    case OP_CCX: return exo_ccx;
    case OP_BRANCH: return (BRANCH_F3_OK >> f3) & 1u;
    case OP_LOAD: return (LOAD_F3_OK >> f3) & 1u;
    case OP_STORE: return f3 <= STORE_F3_MAX;
    case OP_IMM: return (f3 != F3_SLL && f3 != F3_SRL) || exec_imm_shift(f7, f3, rs2, 0, &res);
    case OP_OP: return exec_op(f7, f3, rs2, 0, 1, &res);
    case OP_AMO:
        switch (insn >> AMO_F5_SHIFT) {
        case AMO_ADD: case AMO_SWAP: case AMO_LR: case AMO_SC: case AMO_XOR: case AMO_OR: case AMO_AND:
        case AMO_MIN: case AMO_MAX: case AMO_MINU: case AMO_MAXU: return f3 == F3_W;
        }
        return false;
    case OP_SYSTEM:
        if (f3)
            return (f3 & 3u) != 0;
        return insn == INSN_WFI || insn == INSN_MRET || insn == INSN_ECALL || insn == INSN_EBREAK;
    }
    return false;
}

// -X lo,hi: decode at EVERY halfword in [lo,hi) (no sync with objdump needed; the checker
// looks up only the addresses objdump decodes). Lines: "addr c hex32" expansion,
// "addr c zcmp text", "addr c illegal", "addr w ok|illegal" (32-bit insn starting there).
// Decoder check against objdump: tools/rvsim/check_decode.py.
static void dump_expansions(uint32_t lo, uint32_t hi)
{
    char t[64];
    for (uint32_t a = lo & ~1u; a < hi && a + INSN_LEN <= FLASH_SIZE; a += INSN_C_LEN) {
        uint32_t h = flash[a] | (uint32_t)flash[a + 1u] << BYTE_BITS;
        if ((h & INSN_LEN_MASK) == INSN_32BIT) {
            uint32_t w = h | (uint32_t)(flash[a + 2u] | (uint32_t)flash[a + 3u] << BYTE_BITS) << HALF_BITS;
            printf("%08X w %s\n", a, legal32(w) ? "ok" : "illegal");
            continue;
        }
        uint32_t e = expand_c(h);
        if (e == C_ZCMP) {
            zcmp_text(h, t, sizeof t);
            printf("%08X c zcmp %s\n", a, t);
        } else if (e == C_ILLEGAL)
            printf("%08X c illegal\n", a);
        else
            printf("%08X c %08X\n", a, e);
    }
}

// ── Main ────────────────────────────────────────────────────────────
#define DEFAULT_FCPU       25175000u
#define DEFAULT_MAX_MS     60000u
#define MS_PER_S           1000u
#define PATH_LEN           512
#define KIB                1024u
// Exit codes (emu.mk checks them).
#define EXIT_WFI   0
#define EXIT_LIMIT 1
#define EXIT_HANG  3

static void dhist_write(const char *path)
{
    FILE *f = fopen(path, "w");
    char img[PATH_LEN];
    if (!f) {
        warn("cannot write %s", path);
        return;
    }
    fprintf(f, "# pc addr reads writes cycles (granule %u B, from %" PRIu64 " cycles, lost %" PRIu64 ")\n",
            1u << dhist_gran_sh, prof_start, dhist_lost);
    for (uint32_t k = 0; k < DHIST_SIZE; k++) {
        const dhist_t *e = &dhist[k];
        if (e->rd || e->wr)
            fprintf(f, "%08X %08X %u %u %" PRIu64 "\n", e->pc, e->gran << dhist_gran_sh, e->rd, e->wr, e->cyc);
    }
    fclose(f);
    snprintf(img, sizeof img, "%s.psram", path);
    if (!(f = fopen(img, "wb"))) {
        warn("cannot write %s", img);
        return;
    }
    fwrite(psram, 1, PSRAM_SIZE, f);
    fclose(f);
    if (fdw_size) {   // -V window image, base in the name: dhist.txt.fdata.<base hex>
        snprintf(img, sizeof img, "%s.fdata.%08X", path, fdw_base);
        if (!(f = fopen(img, "wb"))) {
            warn("cannot write %s", img);
            return;
        }
        fwrite(fdw_store, 1, fdw_size, f);
        fclose(f);
    }
    if (dhist_lost)
        warn("dhist: %" PRIu64 " accesses lost (hash table full)", dhist_lost);
}

// "a,b,c..." -> up to max numbers; returns how many.
static unsigned parse_list(const char *arg, uint32_t *out, unsigned max)
{
    unsigned n = 0;
    char *end;
    while (n < max) {
        out[n++] = (uint32_t)strtoul(arg, &end, 0);
        if (end == arg || (*end && *end != ','))
            return 0;
        if (!*end)
            break;
        arg = end + 1;
    }
    return *end ? 0 : n;
}

// -d list: like parse_list, with a policy name (wb, wt, wbna) in the policy field.
static unsigned parse_dc(const char *arg, uint32_t *out)
{
    char buf[PATH_LEN], *f;
    unsigned n = 0;
    snprintf(buf, sizeof buf, "%s", arg);
    for (char *save = NULL, *p = buf; (f = strtok_r(p, ",", &save)) && n < DC_ARGS_MAX; p = NULL) {
        char *end;
        unsigned k = 0;
        while (n == DC_POLICY && k < DC_POLICY_N && strcmp(f, dc_policy_name[k]))
            k++;
        if (n == DC_POLICY && k < DC_POLICY_N)
            out[n++] = k;
        else {
            out[n++] = (uint32_t)strtoul(f, &end, 0);
            if (end == f || *end)
                return 0;
        }
    }
    return f ? 0 : n;
}

static void usage(void)
{
    fprintf(stderr,
            "usage: rvsim [-q] [-B] [-f fcpu_hz] [-t max_ms] [-F frame_dir] [-p frame_ms] [-m pc [-K key_addr -H hashes.txt] [-k keys.txt]]\n"
            "             [-P prof.txt] [-D dhist.txt [-g bytes]] [-R trace.bin [-E end_ms]] [-S start_ms] [-X lo,hi]\n"
            "             [-I size,line,ways,hit,miss[,code_base[,first]] [-Y lo,hi]] [-L xip_lines]\n"
            "             [-i size,line,ways,hit[,miss]] [-d size,line,ways,hit,wb|wt,wbuf[,fill,wline,wword,first,wc]]\n"
            "             [-2] [-J] [-A cost[,mode]] [-O step[,wrap]] [-Z] [-M marks.txt] [-N] [-U mis.txt] [-V base,size] [-W ranges.txt [-w cycles]] [-l fifo_srams]\n"
            "             image.bin\n"
            "  runs until wfi (exit 0), max_ms emulated time (exit 1) or a branch-to-self hang (exit 3);\n"
            "  -F dumps the framebuffer as PPM every frame_ms (if changed) + final.ppm\n"
            "  -m reports the interval between fetches of pc (e.g. I_FinishUpdate = frame time)\n"
            "  -K/-H write 'key hash' per -m hit: fabric framebuffer hash, keyed by the word at key_addr\n"
            "     (e.g. gametic) at the previous hit\n"
            "  -k (with -F -m -K) dumps frame_dir/key_<key>.ppm at hits whose key is listed in keys.txt\n"
            "  -P writes cycles per instruction address (from start_ms on) for tools/rvsim/profile.py\n"
            "  -D writes PSRAM data accesses per (pc, granule: -g bytes, default 16) from start_ms on\n"
            "     + dhist.txt.psram (+ dhist.txt.fdata.<base> with -V)\n"
            "     (PSRAM image at the end) for tools/rvsim/dhist.py\n"
            "  -R writes (start, end) pc pairs (uint32) of each sequential run ending in a taken transfer,\n"
            "     from start_ms to end_ms (code layout replay, common/tools/layout_eval.c)\n"
            "  -B prints tb-style BUSMON lines for WIN_MAGIC store windows (firmware/mem_bench)\n"
            "  -X decodes at every halfword in [lo,hi) and exits (decoder check, check_decode.py)\n"
            "  -I fabric I-cache (icache_fb): code window FABRIC_BASE+0x800000 = image[code_base + offset],\n"
            "     first: early restart = transfer cycles to the missed word, the line streams in behind it;\n"
            "     ctrl at +0x400000; hit/miss = cycles per transfer (fb/ctrl accesses cost hit);\n"
            "     icache_fb RTL: -I 8192,32,1,3,162\n"
            "  -Y (with -I) fetches from flash [lo,hi) go through the fabric I-cache instead of XIP\n"
            "     (what-if: that code linked into the code window)\n"
            "  -L XIP cache lines (direct mapped, 32 B; default 8, rev2 16)\n"
            "  chip-revision what-ifs (cycles per transfer; LRU):\n"
            "  -i hard I-cache in front of flash (miss default: hit + 28 + 4 * line)\n"
            "  -d PSRAM D-cache: wb = write-back + allocate, wt = write-through, wbna = write-back without\n"
            "     write-allocate; wbuf-entry posted write buffer; fill/wline/wword (cycles beyond the hit)\n"
            "     default (0) = priced in the current PSRAM mode; first: early restart (cycles to the word);\n"
            "     wc: write combining into the youngest unstarted posted write (same line), cycles per byte\n"
            "  -J the D-cache shares the fabric I-cache's memory engine (fabric D-cache what-if)\n"
            "  -A cost[,mode] a fill on the fabric engine aborts the streaming tail of the last early-restart\n"
            "     line (burst ends after cost cycles, that line is dropped); mode 1: only a D-cache fill aborts\n"
            "     an I-cache tail\n"
            "  -O step[,wrap] early restart words step cycles apart (I$/D$ first); without wrap the line streams\n"
            "     from word 0 (no critical-word-first: missed word k at first + k * step), wrap 1: from the missed word\n"
            "  -M write the cycle of every FRAME_MARK write (FABRIC_BASE+0x400004, any design) to marks.txt,\n"
            "     then counters (insns xip_miss xip_miss_wasted psram_rd psram_wr fetch_words sram_insns ibus\n"
            "     dbus fab_wr, cycles per cause, pc of the strobe store)\n"
            "  -N misaligned word-crossing data accesses as one transaction (old model; default: two, as the core)\n"
            "  -U write misaligned data accesses per pc (count, pc) to mis.txt\n"
            "  -Z (with -J) a D-cache store waits while an early-restart line stream runs on the engine, then posts\n"
            "  -V (with -d) fabric data window [base, base+size) backed by a Pmod PSRAM store, served by the\n"
            "     D-cache (cause fabric_data); SoC PSRAM is then uncached. Firmware fills it (copy/zero at boot)\n"
            "  -l lcd_fifo (fb-less SPI LCD, 1 or 2 FIFO SRAMs) at FABRIC_BASE+0x400000 (alone: ADDR[9:2]),\n"
            "     row FIFO + SPI timing + IRQ on fabric_irq[0] (mcause 16); -F/-H use the panel image\n"
            "  -W PSRAM ranges (\"lo hi\" per line, tools/rvsim/pick_fram.py) held in fabric RAM, -w cycles\n"
            "     per access (default 3)\n"
            "  -2 parallel I/D ports: fetch overlaps data/exec (2 words ahead), no shared-bus serialisation\n");
    exit(2);
}

int main(int argc, char **argv)
{
    uint32_t fcpu = DEFAULT_FCPU, max_ms = DEFAULT_MAX_MS, frame_ms = 0;
    const char *frame_dir = NULL, *image = NULL, *prof_path = NULL, *hash_path = NULL, *keys_path = NULL;
    const char *dhist_path = NULL, *trace_path = NULL;
    uint32_t prof_ms = 0, x_lo = 0, x_hi = 0, trace_ms = 0;
    uint32_t icf_arg[ICF_ARGS_MAX] = {ICF_SIZE, ICF_LINE, ICF_WAYS, ICF_HIT, ICF_MISS, 0}, yr[RANGE_ARGS];
    uint32_t hic_arg[HIC_ARGS_MAX] = {0}, dc_arg[DC_ARGS_MAX] = {0};
    unsigned hic_n = 0;
    char *end;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-q")) quiet = true;
        else if (!strcmp(argv[i], "-B")) busmon = true;
        else if (!strcmp(argv[i], "-f") && i + 1 < argc) fcpu = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-t") && i + 1 < argc) max_ms = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-F") && i + 1 < argc) frame_dir = argv[++i];
        else if (!strcmp(argv[i], "-p") && i + 1 < argc) frame_ms = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-m") && i + 1 < argc) mark_pc = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-P") && i + 1 < argc) prof_path = argv[++i];
        else if (!strcmp(argv[i], "-D") && i + 1 < argc) dhist_path = argv[++i];
        else if (!strcmp(argv[i], "-S") && i + 1 < argc) prof_ms = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-K") && i + 1 < argc) key_addr = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-H") && i + 1 < argc) hash_path = argv[++i];
        else if (!strcmp(argv[i], "-R") && i + 1 < argc) trace_path = argv[++i];
        else if (!strcmp(argv[i], "-E") && i + 1 < argc) trace_ms = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-k") && i + 1 < argc) keys_path = argv[++i];
        else if (!strcmp(argv[i], "-2")) par_ports = true;
        else if (!strcmp(argv[i], "-x")) exo_on = true;
        else if (!strcmp(argv[i], "-xm")) exo_on = exo_map = true;
        else if (!strcmp(argv[i], "-xg")) exo_on = exo_map = gf_map = true;
        else if (!strcmp(argv[i], "-C") && i + 1 < argc) {
            FILE *cf = fopen(argv[++i], "r");
            if (!cf) {
                perror(argv[i]);
                return 2;
            }
            while (calls_n < CALLS_MAX && fscanf(cf, "%" SCNx32 " %63s", &calls_pc[calls_n], calls_name[calls_n]) == 2)
                calls_n++;
            fclose(cf);
            calls_out = argv[i];
        }
        else if (!strcmp(argv[i], "-xu")) exo_on = exo_uart_log = true;
        else if (!strcmp(argv[i], "-xc")) exo_on = exo_ccx = true;
        else if (!strcmp(argv[i], "-xt")) exo_on = exo_tic = true;
        else if (!strcmp(argv[i], "-J")) dc_busy = &fab_busy;
        else if (!strcmp(argv[i], "-Z")) store_stream_stall = true;
        else if (!strcmp(argv[i], "-N")) mis_single = true;
        else if (!strcmp(argv[i], "-U") && i + 1 < argc) {
            if (!(mis_f = fopen(argv[++i], "w"))) {
                perror(argv[i]);
                return 2;
            }
        }
        else if (!strcmp(argv[i], "-M") && i + 1 < argc) {
            if (!(mark_f = fopen(argv[++i], "w"))) {
                perror(argv[i]);
                return 2;
            }
        }
        else if (!strcmp(argv[i], "-O") && i + 1 < argc) {
            uint32_t er[ER_ARGS_MAX] = {0};
            if (!parse_list(argv[++i], er, ER_ARGS_MAX) || !er[ER_STEP])
                usage();
            er_ordered_step = er[ER_STEP];
            er_wrap = er[ER_WRAP];
        }
        else if (!strcmp(argv[i], "-A") && i + 1 < argc) {
            uint32_t ab[ABORT_ARGS_MAX] = {0};
            if (!parse_list(argv[++i], ab, ABORT_ARGS_MAX) || ab[ABORT_MODE] >= ABORT_MODE_N)
                usage();
            abort_on = true;
            abort_cost = ab[ABORT_COST];
            abort_mode = ab[ABORT_MODE];
        }
        else if (!strcmp(argv[i], "-l") && i + 1 < argc) {
            uint32_t n = (uint32_t)strtoul(argv[++i], NULL, 0);
            if (!n || n > LCD_SRAMS_MAX)
                usage();
            lcd_on = true;
            lcd_slots = n * LCD_SLOTS_SRAM;
        }
        else if (!strcmp(argv[i], "-V") && i + 1 < argc) {
            uint32_t vr[RANGE_ARGS];
            if (parse_list(argv[++i], vr, RANGE_ARGS) != RANGE_ARGS || !vr[1] || !in(vr[0], FABRIC_BASE, FABRIC_WINDOW) ||
                vr[0] - FABRIC_BASE + vr[1] > FABRIC_WINDOW)
                usage();
            fdw_base = vr[0];
            fdw_size = vr[1];
        }
        else if (!strcmp(argv[i], "-g") && i + 1 < argc) {
            uint32_t g = (uint32_t)strtoul(argv[++i], NULL, 0);
            if (!g || (g & (g - 1u)) || g > (1u << DHIST_GRAN_MAX))
                usage();
            dhist_gran_sh = (unsigned)__builtin_ctz(g);
        }
        else if (!strcmp(argv[i], "-W") && i + 1 < argc) fram_load(argv[++i]);
        else if (!strcmp(argv[i], "-w") && i + 1 < argc) fram_cost = (uint32_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "-i") && i + 1 < argc) {
            if ((hic_n = parse_list(argv[++i], hic_arg, HIC_ARGS_MAX)) < HIC_ARGS_MIN)
                usage();
            hic_on = true;
        }
        else if (!strcmp(argv[i], "-d") && i + 1 < argc) {
            if (parse_dc(argv[++i], dc_arg) < DC_ARGS_MIN || dc_arg[DC_POLICY] >= DC_POLICY_N || dc_arg[DC_WBUF] > WBUF_MAX)
                usage();
            dc_on = true;
        }
        else if (!strcmp(argv[i], "-L") && i + 1 < argc) {
            xip_lines = (uint32_t)strtoul(argv[++i], NULL, 0);
            if (!xip_lines || xip_lines > XIP_LINES_MAX)
                usage();
        }
        else if (!strcmp(argv[i], "-I") && i + 1 < argc) {
            if (parse_list(argv[++i], icf_arg, ICF_ARGS_MAX) < ICF_ARGS_MIN)
                usage();
            icf_on = true;
        }
        else if (!strcmp(argv[i], "-Y") && i + 1 < argc) {
            if (parse_list(argv[++i], yr, RANGE_ARGS) != RANGE_ARGS)
                usage();
            icf_alias_lo = yr[0];
            icf_alias_hi = yr[1];
        }
        else if (!strcmp(argv[i], "-X") && i + 1 < argc) {
            x_lo = (uint32_t)strtoul(argv[++i], &end, 0);
            if (*end != ',')
                usage();
            x_hi = (uint32_t)strtoul(end + 1, NULL, 0);
        }
        else if (argv[i][0] != '-' && !image) image = argv[i];
        else usage();
    }
    if (!image)
        usage();
    if (exo_map && !(exo_ram = calloc(EXO_RAM_SIZE, 1))) {
        perror("exo ram");
        return 2;
    }
    FILE *f = fopen(image, "rb");
    if (!f) {
        perror(image);
        return 2;
    }
    size_t n = fread(flash, 1, FLASH_SIZE, f);
    fclose(f);
    memset(flash + n, 0xFF, FLASH_SIZE - n);   // erased flash
    pc = exo_map ? EXO_BOOTADR : 0x80;          // ExoTiny BOOTADR 0 / cv32e40x boot address
    if (icf_alias_hi && (!icf_on || !in(icf_alias_lo, FLASH_BASE, FLASH_SIZE) || icf_alias_hi > FLASH_SIZE))
        usage();
    if (icf_on) {
        icf_hit = icf_arg[COPT_HIT];
        icf_miss = icf_arg[COPT_MISS];
        icf_base = icf_arg[ICF_BASE];
        icf_first = icf_arg[ICF_FIRST];
        if (icf_miss < icf_hit || (icf_first && (icf_first < icf_hit || icf_first > icf_miss)))
            usage();
        cache_init(&icf, "fabric icache", icf_arg[COPT_SIZE], icf_arg[COPT_LINE], icf_arg[COPT_WAYS]);
        if (!(icf_store = malloc(ICF_CODE_SIZE))) {
            perror("icache store");
            return 2;
        }
        for (uint32_t k = 0; k < ICF_CODE_SIZE; k++)
            icf_store[k] = flash[(icf_base + k) & (FLASH_SIZE - 1u)];
    }
    if (hic_on) {
        cache_init(&hic, "hard icache", hic_arg[COPT_SIZE], hic_arg[COPT_LINE], hic_arg[COPT_WAYS]);
        hic_hit = hic_arg[COPT_HIT];
        hic_miss = hic_n == HIC_ARGS_MAX ? hic_arg[COPT_MISS]
                 : hic_hit + XIP_FILL_BASE + XIP_FILL_PER_B * hic_arg[COPT_LINE];
        if (hic_miss < hic_hit)
            usage();
    }
    if (fdw_size) {
        if (!dc_on)
            usage();
        if (!(fdw_store = calloc(fdw_size, 1))) {
            perror("data window store");
            return 2;
        }
        dc_cause = C_FDATA;
    }
    if (dc_on) {
        cache_init(&dc, "dcache", dc_arg[COPT_SIZE], dc_arg[COPT_LINE], dc_arg[COPT_WAYS]);
        dc_hit = dc_arg[COPT_HIT];
        dc_pol = dc_arg[DC_POLICY];
        dc_wbuf = dc_arg[DC_WBUF];
        dc_fill = dc_arg[DC_FILL];
        dc_wline = dc_arg[DC_WLINE];
        dc_wword = dc_arg[DC_WWORD];
        dc_first = dc_arg[DC_FIRST];
        dc_wc = dc_arg[DC_WC];
    }
    if (x_hi) {
        dump_expansions(x_lo, x_hi);
        return 0;
    }
    if (hash_path) {
        if (mark_pc == UINT32_MAX || key_addr == UINT32_MAX)
            usage();
        hash_f = fopen(hash_path, "w");
        if (!hash_f) {
            perror(hash_path);
            return 2;
        }
    }
    if (keys_path) {
        if (mark_pc == UINT32_MAX || key_addr == UINT32_MAX || !frame_dir)
            usage();
        load_dump_keys(keys_path);
        dump_dir = frame_dir;
    }

    uint64_t max_cycles = (uint64_t)fcpu * max_ms / MS_PER_S;
    prof_start = (uint64_t)fcpu * prof_ms / MS_PER_S;
    if (prof_path)
        prof = calloc((size_t)PROF_SLOTS * CAUSE_N, sizeof *prof);
    if (dhist_path && !(dhist = calloc(DHIST_SIZE, sizeof *dhist))) {
        perror("dhist");
        return 2;
    }
    if (trace_path) {
        trace_f = fopen(trace_path, "wb");
        if (!trace_f) {
            perror(trace_path);
            return 2;
        }
        trace_lo = (uint64_t)fcpu * prof_ms / MS_PER_S;
        if (trace_ms)
            trace_hi = (uint64_t)fcpu * trace_ms / MS_PER_S;
    }
    uint64_t frame_cycles = frame_ms ? (uint64_t)fcpu * frame_ms / MS_PER_S : 0, next_frame = frame_cycles;
    unsigned frame_no = 0;
    char path[PATH_LEN];
    stop_t why = RUN;
    while (why == RUN) {
        uint64_t c = step_start = cycles;
        uint64_t i = insns;
        uint64_t cc[CAUSE_N];
        uint32_t at = pc;
        memcpy(cc, cause_cyc, sizeof cc);
        uint32_t xi = 0, xa = 0, xb = 0;
        if (exo_on && fetch_word(at & ~WORD_MASK, &xi)) {
            if (at & INSN_C_LEN) xi >>= HALF_BITS;
            xa = x[(xi >> 15) & REG_MASK];
            xb = x[(xi >> 20) & REG_MASK];
        }
        exo_t0 = c;
        why = step();
        if (exo_trapped && why == RUN)
            why = STOP_HANG;
        if (exo_on && insns != i) {   // -x: drop the Greyhound charges, apply the ExoTiny cost
            cycles = c;
            memcpy(cause_cyc, cc, sizeof cc);
            exo_charge(xi, cur_len, xa, xb);
        }
        if (exo_uart_log && exo_uart_last) {
            fprintf(stderr, "rvsim: uart '%c' at cycle %" PRIu64 "\n", exo_uart_last, cycles);
            exo_uart_last = 0;
        }
        if (par_ports && cycles - exec_start < CORE_MIN_CYC && cycles >= exec_start)
            charge(C_EXEC, CORE_MIN_CYC - (uint32_t)(cycles - exec_start));
        if (trace_f && c >= trace_lo && c < trace_hi) {
            if (!run_valid) {
                run_start = at;
                run_valid = true;
            }
            if (pc != at + cur_len) {
                uint32_t rec[TRACE_REC_WORDS] = {run_start, at + cur_len};
                fwrite(rec, sizeof rec, 1, trace_f);
                run_start = pc;
            }
        }
        if (calls_n && c >= prof_start)
            for (unsigned k = 0; k < calls_n; k++)
                if (at == calls_pc[k]) {
                    calls_cnt[k]++;
                    caller_add(k, x[1]);
                }
        uint32_t o, slot;
        slot = in(at, FLASH_BASE, PROF_FLASH) ? at / PROF_GRAN
             : in(at, SRAM_BASE, SRAM_SIZE) ? PROF_SLOTS_FLASH + (at - SRAM_BASE) / PROF_GRAN
             : in(at, FABRIC_BASE, FABRIC_WINDOW) && icf_serves(at, &o)
               ? PROF_SLOTS_FLASH + PROF_SLOTS_SRAM + o / PROF_GRAN : PROF_NONE;
        if (prof && c >= prof_start && slot != PROF_NONE)
            for (unsigned k = 0; k < CAUSE_N; k++)
                prof[(size_t)slot * CAUSE_N + k] += cause_cyc[k] - cc[k];
        if (!(csr_mcountinhibit & MCOUNTINHIBIT_CY)) mcycle += cycles - c;
        if (!(csr_mcountinhibit & MCOUNTINHIBIT_IR)) minstret += insns - i;
        if (cycles >= max_cycles && why == RUN)
            why = STOP_LIMIT;
        if (frame_dir && frame_cycles && cycles >= next_frame) {
            next_frame += frame_cycles;
            if (fab_dirty) {
                fab_dirty = false;
                snprintf(path, sizeof path, "%s/frame_%05u.ppm", frame_dir, frame_no++);
                fb_dump(path);
            }
        }
    }
    if (trace_f)
        fclose(trace_f);
    if (mark_f)
        fclose(mark_f);
    if (mis_f) {
        for (uint32_t h = 0; h < MIS_PC_SLOTS; h++)
            if (mis_pc_n[h])
                fprintf(mis_f, "%" PRIu64 " 0x%08X\n", mis_pc_n[h], mis_pc[h]);
        fclose(mis_f);
    }
    if (frame_dir) {
        snprintf(path, sizeof path, "%s/final.ppm", frame_dir);
        fb_dump(path);
    }
    if (hash_f)
        fclose(hash_f);

    static const char *const why_s[] = {"run", "wfi (core_sleep=1)", "time limit", "branch-to-self hang"};
    double secs = (double)cycles / fcpu;
    fprintf(stderr, "\nrvsim: stop = %s at pc %08X after %.3f s emulated\n", why_s[why], pc, secs);
    fprintf(stderr, "rvsim: %" PRIu64 " insns, %" PRIu64 " cycles (CPI %.2f), mcause %X mepc %08X mtval %08X\n",
            insns, cycles, insns ? (double)cycles / insns : 0.0, csr_mcause, csr_mepc, csr_mtval);
    fprintf(stderr, "rvsim: xip misses %" PRIu64 " (%.1f%% of cycles), psram rd %" PRIu64 " wr %" PRIu64
            " (%.1f%% of cycles), psram short cmds %" PRIu64 ", bad-mode accesses %" PRIu64 "\n",
            st_xip_miss, cycles ? 100.0 * st_xip_miss * COST_XIP_MISS / cycles : 0.0, st_psram_rd, st_psram_wr,
            cycles ? 100.0 * st_psram_cycles / cycles : 0.0, st_psram_cmds, st_psram_bad);
    fprintf(stderr, "rvsim: fetch words %" PRIu64 " (%.2f insns/word), compressed %.1f%% of insns, from SRAM %.1f%%\n",
            st_fetch_words, st_fetch_words ? (double)insns / st_fetch_words : 0.0,
            insns ? 100.0 * st_c_insns / insns : 0.0, insns ? 100.0 * st_sram_insns / insns : 0.0);
    if (icf_on)
        fprintf(stderr, "rvsim: fabric icache %u B, %u B lines, %u ways, hit %u miss %u: %" PRIu64 " hits %"
                PRIu64 " misses (%.2f%% miss, %.1f%% of cycles)\n",
                icf.sets * icf.ways * icf.line, icf.line, icf.ways, icf_hit, icf_miss, icf.hits, icf.misses,
                icf.hits + icf.misses ? 100.0 * icf.misses / (icf.hits + icf.misses) : 0.0,
                cycles ? 100.0 * cause_cyc[C_ICF] / cycles : 0.0);
    if (hic_on)
        fprintf(stderr, "rvsim: hard icache %u B, %u B lines, %u ways, hit %u miss %u: %" PRIu64 " hits %" PRIu64
                " misses (%.2f%% miss)\n", hic.sets * hic.ways * hic.line, hic.line, hic.ways, hic_hit, hic_miss,
                hic.hits, hic.misses, hic.hits + hic.misses ? 100.0 * hic.misses / (hic.hits + hic.misses) : 0.0);
    if (dc_on)
        fprintf(stderr, "rvsim: dcache %u B, %u B lines, %u ways, hit %u, %s, wbuf %u: %" PRIu64 " hits %" PRIu64
                " misses (%.2f%% miss; reads %.2f%%), %" PRIu64 " write-backs, wbuf stall %" PRIu64 " cycles\n"
                "rvsim: dcache writes posted %" PRIu64 " merged %" PRIu64 " (wc %u), D$ fill waits for the engine %" PRIu64
                " cycles\n",
                dc.sets * dc.ways * dc.line, dc.line, dc.ways, dc_hit, dc_policy_name[dc_pol], dc_wbuf, dc.hits,
                dc.misses, dc.hits + dc.misses ? 100.0 * dc.misses / (dc.hits + dc.misses) : 0.0,
                st_dc_rd ? 100.0 * st_dc_rd_miss / st_dc_rd : 0.0, dc.writebacks,
                st_wbuf_stall, st_wbuf_posted, st_wbuf_merged, dc_wc, st_wbuf_drain);
    if (par_ports)
        fprintf(stderr, "rvsim: parallel I/D ports\n");
    if (exo_on)
        fprintf(stderr, "rvsim: ExoTiny timing: mem reads %" PRIu64 " writes %" PRIu64 " io %" PRIu64
                " non-RV32I insns %" PRIu64 "\n", st_exo_mem_rd, st_exo_mem_wr, st_exo_io, st_exo_bad);
    if (exo_map)
        fprintf(stderr, "rvsim: ExoTiny map: spi words %" PRIu64 " DROPPED %" PRIu64 ", lcd pixels %" PRIu64
                ", rom writes %" PRIu64 "%s\n", st_exo_spi_words, st_exo_spi_drop, st_exo_lcd_px, st_exo_rom_wr,
                exo_trapped ? ", TRAPPED (CONF MIN has no traps)" : "");
    if (gf_map)
        fprintf(stderr, "rvsim: gf180 periph: palette pixels %" PRIu64 "\n", st_gf_px);
    if (st_mis[MIS_FLASH] + st_mis[MIS_SRAM] + st_mis[MIS_PSRAM_LD] + st_mis[MIS_PSRAM_ST] + st_mis[MIS_OTHER])
        fprintf(stderr, "rvsim: misaligned word-crossing data accesses (%s): flash %" PRIu64 " sram %" PRIu64
                " psram ld %" PRIu64 " st %" PRIu64 " other %" PRIu64 "\n", mis_single ? "one transaction" :
                "two transactions", st_mis[MIS_FLASH], st_mis[MIS_SRAM], st_mis[MIS_PSRAM_LD], st_mis[MIS_PSRAM_ST],
                st_mis[MIS_OTHER]);
    if (store_stream_stall)
        fprintf(stderr, "rvsim: stores stalled by line streams %" PRIu64 " cycles\n", st_store_stream_stall);
    if (abort_on)
        fprintf(stderr, "rvsim: tail aborts %" PRIu64 " (cost %u, mode %u), engine cycles saved %" PRIu64 "\n",
                st_aborts, abort_cost, abort_mode, st_abort_saved);
    if (lcd_on) {
        lcd_update();
        fprintf(stderr, "rvsim: lcd_fifo %u slots: %" PRIu64 " rows shown, %u frames, SPI waiting %.1f%% of cycles%s\n",
                lcd_slots, st_lcd_rows, lcd_frames, cycles ? 100.0 * st_lcd_wait / cycles : 0.0,
                lcd_ovf ? ", OVERFLOW" : "");
    }
    if (st_irqs)
        fprintf(stderr, "rvsim: interrupts taken %" PRIu64 "\n", st_irqs);
    if (st_frame_marks)
        fprintf(stderr, "rvsim: icache_fb FRAME_MARK writes %" PRIu64 "\n", st_frame_marks);
    fprintf(stderr, "rvsim: cycles by cause:");
    for (unsigned c = 0; c < CAUSE_N; c++)
        if (c < C_ICF || (c == C_ICF && icf_on) || (c == C_FRAM && fram_n) || (c == C_FDATA && fdw_size) || (c == C_SLEEP && cause_cyc[c]))
        fprintf(stderr, " %s %.1f%%", cause_name[c], cycles ? 100.0 * cause_cyc[c] / cycles : 0.0);
    fputc('\n', stderr);
    fprintf(stderr, "rvsim: chip %s, ctrl mode %u; stack low-water %08X (%u B used of %u)\n",
            chip_qpi ? "QPI" : "SPI", pc_mode, st_min_sp,
            st_min_sp == UINT32_MAX ? 0u : SRAM_BASE + SRAM_SIZE - st_min_sp, SRAM_SIZE);
    if (st_psram_hi)
        fprintf(stderr, "rvsim: WARNING psram offsets up to %u KB used (chip is %u KB: aliasing)\n",
                st_psram_hi / KIB, PSRAM_SIZE / KIB);
    fprintf(stderr, "rvsim: bitstream words %u, fabric periph %u, fb writes %" PRIu64 " dropped %" PRIu64
            ", uart chars %" PRIu64 ", frames %u\n",
            bitstream_words, fab_periph, st_fab_wr, st_fab_drop, st_uart_chars, frame_no);
    if (prof) {
        FILE *pf = fopen(prof_path, "w");
        if (pf) {
            // addr total then one column per cause (header line names them).
            fprintf(pf, "# addr total");
            for (unsigned c = 0; c < CAUSE_N; c++)
                fprintf(pf, " %s", cause_name[c]);
            fputc('\n', pf);
            for (uint32_t k = 0; k < PROF_SLOTS; k++) {
                const uint64_t *p = &prof[(size_t)k * CAUSE_N];
                uint64_t t = 0;
                for (unsigned c = 0; c < CAUSE_N; c++)
                    t += p[c];
                if (!t)
                    continue;
                uint32_t addr = k < PROF_SLOTS_FLASH ? k * PROF_GRAN
                              : k < PROF_SLOTS_FLASH + PROF_SLOTS_SRAM ? SRAM_BASE + (k - PROF_SLOTS_FLASH) * PROF_GRAN
                              : PROF_CODE_WIN + (k - PROF_SLOTS_FLASH - PROF_SLOTS_SRAM) * PROF_GRAN;
                fprintf(pf, "%08X %" PRIu64, addr, t);
                for (unsigned c = 0; c < CAUSE_N; c++)
                    fprintf(pf, " %" PRIu64, p[c]);
                fputc('\n', pf);
            }
            fclose(pf);
        } else
            warn("cannot write %s", prof_path);
    }
    if (dhist)
        dhist_write(dhist_path);
    if (calls_n) {
        unsigned hits = 0;
        for (unsigned k = 0; k < mark_n; k++)
            hits += mark_at[k] >= prof_start;
        for (unsigned k = 0; k < calls_n; k++)
            fprintf(stderr, "rvsim: calls %-24s %10" PRIu64 " (%.1f per marker hit, %u hits)\n", calls_name[k],
                    calls_cnt[k], hits ? (double)calls_cnt[k] / hits : 0.0, hits);
        char cpath[PATH_LEN];
        snprintf(cpath, sizeof cpath, "%s.callers", calls_out);
        FILE *co = fopen(cpath, "w");
        if (co) {
            fprintf(co, "# name ra count (marker hits %u)\n", hits);
            for (unsigned h = 0; h < CALLER_SLOTS; h++)
                if (caller_cnt[h])
                    fprintf(co, "%s %08X %" PRIu64 "\n", calls_name[caller_fn[h]], caller_ra[h], caller_cnt[h]);
            fclose(co);
        }
    }
    if (mark_pc != UINT32_MAX && mark_n > 1) {
        // Second half of the run = past boot/level load.
        unsigned from = mark_n / 2;
        double span = (double)(mark_at[mark_n - 1] - mark_at[from]) / fcpu;
        fprintf(stderr, "rvsim: marker %08X hit %u times; last %u intervals: %.3f s/hit (%.2f per s)\n",
                mark_pc, mark_n, mark_n - 1 - from, span / (mark_n - 1 - from),
                (mark_n - 1 - from) / span);
    }
    return why == STOP_WFI ? EXIT_WFI : why == STOP_LIMIT ? EXIT_LIMIT : EXIT_HANG;
}
