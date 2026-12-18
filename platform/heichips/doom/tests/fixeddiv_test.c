/* Host check: the engine's FixedDiv with FIXEDDIV_SHIFT=1 (shift-subtract divide of the cores without a divide
 * instruction) vs the reference ((long long)a << 16) / b behind the same overflow test. Run from this directory:
 *   cc -O2 -std=gnu17 -DFIXEDDIV_SHIFT=1 -DNORMALUNIX -I../../../engines/doom_riscv/src -o tests/fixeddiv_test \
 *      tests/fixeddiv_test.c ../../../engines/doom_riscv/src/m_fixed.c && tests/fixeddiv_test [random cases]
 */
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "m_fixed.h"
#include "doomtype.h"
void I_Error(char *e, ...) { (void)e; abort(); }
static fixed_t ref(fixed_t a, fixed_t b)
{
    if ((abs(a) >> 14) >= abs(b)) return (a ^ b) < 0 ? MININT : MAXINT;
    return (fixed_t)(((long long)a << 16) / (long long)b);
}
static uint64_t s = 0x9E3779B97F4A7C15ULL;
static uint32_t rnd(void)
{
    s ^= s << 13; s ^= s >> 7; s ^= s << 17;
    uint32_t v = (uint32_t)s;
    switch ((s >> 40) & 7) {
    case 0: return v; case 1: return v & 0xFFFF; case 2: return (uint32_t)-(int32_t)(v & 0xFFFFF);
    case 3: return v >> (s >> 59); case 4: return (uint32_t)-(int32_t)(v >> (s >> 59));
    case 5: return v & 0x7FF; case 6: return (v & 0xF) << (s >> 59); default: return 0x7FFFFFFF - (v & 0xFF);
    }
}
int main(int argc, char **argv)
{
    long n = argc > 1 ? atol(argv[1]) : 100000000L, bad = 0, fast = 0;
    static const int32_t edge[] = {0, 1, -1, 2, -2, 0x3FFF, 0x4000, 0x4001, -0x4000, 0xFFFF, 0x10000, -0x10000,
        0x7FFF, 0x8000, 0x7FFFFFFF, -0x7FFFFFFF, 0x7FFFC000, 0x7FFFBFFF, 0x1FFFF, 0x20000, -0x20000, 12345, -12345};
    const int ne = sizeof edge / sizeof edge[0];
    for (int i = 0; i < ne; i++)
        for (int j = 0; j < ne; j++) {
            fixed_t a = edge[i], b = edge[j];
            if (FixedDiv(a, b) != ref(a, b)) { if (bad++ < 5) printf("MISMATCH %d / %d\n", a, b); }
        }
    /* every magnitude pair: |a| ~ 2^ea, |b| ~ 2^eb, all sign combinations (each skip path) */
    for (int ea = 0; ea < 31; ea++)
        for (int eb = 0; eb < 31; eb++)
            for (int k = 0; k < 20000; k++) {
                fixed_t a = (fixed_t)(((rnd() >> 1) >> (30 - ea)) | (1u << ea)), b = (fixed_t)(((rnd() >> 1) >> (30 - eb)) | (1u << eb));
                if (k & 1) a = -a;
                if (k & 2) b = -b;
                if (FixedDiv(a, b) != ref(a, b)) { if (bad++ < 5) printf("MISMATCH mag %d / %d\n", a, b); }
            }
    for (long k = 0; k < n; k++) {
        fixed_t a = (fixed_t)rnd(), b = (fixed_t)rnd();
        if (a == INT_MIN) continue;   /* a = MININT keeps FixedDiv2 */
        fixed_t r = ref(a, b);
        if (r != MININT && r != MAXINT) fast++;
        if (FixedDiv(a, b) != r) { if (bad++ < 5) printf("MISMATCH %d / %d: %d vs %d\n", a, b, FixedDiv(a, b), r); }
        /* boundary of the overflow test: |a| near (|b| << 14) */
        if (b != INT_MIN && b != 0 && abs(b) < 0x20000) {
            int64_t m = (int64_t)abs(b) << 14;
            for (int d = -2; d <= 2; d++) {
                int64_t x = m + 0x3FFF * (d > 0) + d;
                if (x <= 0 || x > INT_MAX) continue;
                fixed_t aa = (k & 1) ? -(fixed_t)x : (fixed_t)x;
                if (FixedDiv(aa, b) != ref(aa, b)) { if (bad++ < 5) printf("MISMATCH edge %d / %d\n", aa, b); }
            }
        }
    }
    printf("%s: %ld mismatches, %ld random cases (%ld through the divide) + edges\n", bad ? "FAIL" : "PASS", bad, n, fast);
    return bad != 0;
}
