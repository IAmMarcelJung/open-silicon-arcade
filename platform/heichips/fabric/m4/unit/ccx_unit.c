/* M4 unit test: CCX sel1 = FIXMUL (a*b)>>16, sel0 = MUL low 32, real ccx_mul RTL behind the HeiChips wrapper. */
#include <stdint.h>
#define UART_REG (*(volatile uint32_t *)0x2000000C)
#define FRACBITS 16
#define RANDOM_CASES 200
#define BENCH_CALLS 64
#define LFSR_SEED 0xACE1u
#define LFSR_TAPS 0x80200003u   /* x^32 + x^22 + x^2 + x + 1 */
#define NUM_CORNERS (sizeof(corners) / sizeof(corners[0]))

static void put(char c) { UART_REG = (uint32_t)c; }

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

/* reference without a hardware multiplier: shift-add, 64-bit */
static int64_t ref_mul64(int32_t a, int32_t b)
{
    uint64_t ua = (uint64_t)(int64_t)a, r = 0;
    uint32_t ub = (uint32_t)b;
    for (int i = 0; i < 32; i++)
        if (ub & (1u << i)) r += ua << i;
    if (b < 0) r -= ua << 32;          /* b's sign bit has weight -2^31 */
    return (int64_t)r;
}

static uint32_t lfsr = LFSR_SEED;
static uint32_t rnd(void) { lfsr = (lfsr >> 1) ^ (-(lfsr & 1u) & LFSR_TAPS); return lfsr; }

static const int32_t corners[][2] = {
    {0x00010000, 0x00010000}, {0x00018000, 0x00028000}, {-0x00018000, 0x00028000}, {0x7fffffff, 0x00000002},
    {(int32_t)0x80000000, 0x00010000}, {(int32_t)0x80000000, (int32_t)0x80000000}, {0x7fffffff, 0x7fffffff},
    {0x12345678, (int32_t)0x9abcdef0}, {0, 0x55555555}, {-1, -1}, {-1, 1}, {1, -1},
};

static int check(int32_t a, int32_t b)
{
    int64_t p = ref_mul64(a, b);
    return ccx_fixmul(a, b) == (int32_t)(p >> FRACBITS) && ccx_mul((uint32_t)a, (uint32_t)b) == (uint32_t)p;
}

int main(void)
{
    int fails = 0;
    for (unsigned i = 0; i < NUM_CORNERS; i++) fails += !check(corners[i][0], corners[i][1]);
    put(fails ? 'F' : 'P');
    for (int i = 0; i < RANDOM_CASES; i++) {
        int32_t a = (int32_t)rnd(), b = (int32_t)rnd();
        if (i & 1) b >>= (i & 31);     /* mix in small magnitudes */
        fails += !check(a, b);
    }
    put(fails ? 'F' : 'P');
    int32_t x = 0x00020000;            /* dependent chain, rd == rs1 */
    x = ccx_fixmul(x, x);
    x = ccx_fixmul(x, 0x00008000);
    __asm__ volatile(".insn r 0x5B, 0, 0, %0, %0, %1" : "+r"(x) : "r"(3));   /* x = 2.0 * 3 */
    fails += (x != 0x00060000);
    put(x == 0x00060000 ? 'P' : 'F');
    put('A');
    int32_t acc = 0;
    for (int i = 0; i < BENCH_CALLS; i++) acc += ccx_fixmul(0x12345 + i, 0x6789a - i);
    put('B');
    put(fails ? 'E' : 'O'); put(acc ? 'K' : 'k');
    put('D'); put('O'); put('N'); put('E');
    for (;;) ;
}
