/* M4 full-chip test: boot through the fabric, CCX multiply unit in the fabric (corner cases vs a software
 * reference), tic counter on GPI, then the M2 LCD bytes. */
#include <stdint.h>
#include "../../doom_exo/exotiny.h"

#define FRACBITS   16
#define LCD_CMD    0x2AU
#define NUM_CASES  (sizeof(cases) / sizeof(cases[0]))
#define TIC_FIRST  1U   /* tic_counter: first tic one clock after reset, next one 1/35 s later (beyond the sim) */

static const uint8_t lcd_args[] = {0x00, 0x00, 0x00, 0x9F};
static const int32_t cases[][2] = {
    {0x00010000, 0x00010000}, {-0x00018000, 0x00028000}, {0x7fffffff, 0x7fffffff},
    {(int32_t)0x80000000, (int32_t)0x80000000}, {0x12345678, (int32_t)0x9abcdef0}, {-1, -1}, {1, -1},
};

static void put(char c) { REG_SIMCHAR = (uint32_t)c; }
static void puts_(const char *s) { while (*s) put(*s++); }

static inline int32_t ccx_fixmul(int32_t a, int32_t b)
{
    int32_t r;
    __asm__ volatile(".insn r 0x5B, 1, 0, %0, %1, %2" : "=r"(r) : "r"(a), "r"(b));
    return r;
}

static inline uint32_t ccx_mul(uint32_t a, uint32_t b)
{
    uint32_t r;
    __asm__ volatile(".insn r 0x5B, 0, 0, %0, %1, %2" : "=r"(r) : "r"(a), "r"(b));
    return r;
}

static int64_t ref_mul64(int32_t a, int32_t b)
{
    uint64_t ua = (uint64_t)(int64_t)a, r = 0;
    uint32_t ub = (uint32_t)b;
    for (int i = 0; i < 32; i++)
        if (ub & (1u << i)) r += ua << i;
    if (b < 0) r -= ua << 32;
    return (int64_t)r;
}

static void spi_wait(void) { while (!(REG_SPISTAT & SPISTAT_RDY)) ; }
static void spi_byte(uint8_t b, unsigned dc)
{
    spi_wait();
    REG_SPICTRL = SPICTRL_PRESC_FAST;
    REG_GPO = GPO_SOFTCS | (dc ? GPO_PIN : 0U);
    REG_SPIDATA = (uint32_t)b << 24;
}

int main(void)
{
    puts_("BOOT\n");
    int fails = 0;
    for (unsigned i = 0; i < NUM_CASES; i++) {
        int32_t a = cases[i][0], b = cases[i][1];
        int64_t p = ref_mul64(a, b);
        int ok = ccx_fixmul(a, b) == (int32_t)(p >> FRACBITS) && ccx_mul((uint32_t)a, (uint32_t)b) == (uint32_t)p;
        put(ok ? 'P' : 'F');
        fails += !ok;
    }
    puts_(fails ? "\nERR\n" : "\nCCX OK\n");
    if (fails) for (;;) ;
    if ((REG_GPI & GPI_TIC_MASK) != TIC_FIRST) {
        puts_("TIC ERR\n");
        for (;;) ;
    }
    puts_("TIC OK\n");
    spi_byte(LCD_CMD, 0U);
    for (unsigned i = 0; i < sizeof lcd_args; i++) spi_byte(lcd_args[i], 1U);
    spi_wait();
    puts_("DONE");
    for (;;) ;
}
