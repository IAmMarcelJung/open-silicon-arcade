/* Host check: soft_math.c vs the reference products (random + edge operands). */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "soft_math.h"
uint32_t __mulsi3(uint32_t a, uint32_t b);
uint64_t __muldi3(uint64_t a, uint64_t b);
void *_sbrk(ptrdiff_t n) { return malloc((size_t)n); }
#define N_RANDOM 20000000L
static uint32_t rnd(void)
{
    static uint64_t s = 0x9E3779B97F4A7C15ULL;
    s ^= s << 13; s ^= s >> 7; s ^= s << 17;
    uint32_t v = (uint32_t)s;
    switch ((s >> 40) & 3) { case 0: return v; case 1: return v & 0xFFFF; case 2: return (uint32_t)-(int32_t)(v & 0xFFFFF); default: return v >> (s >> 59); }
}
int main(void)
{
    static const uint32_t edge[] = {0, 1, 0xFFFF, 0x10000, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF, 0x8000, 0xFFFF0000, 0x10001};
    soft_math_init();
    long bad = 0;
    for (long i = 0; i < N_RANDOM + 100; i++) {
        uint32_t a = i < 100 ? edge[i % 10] : rnd(), b = i < 100 ? edge[i / 10] : rnd();
        fixed_t f = FixedMul((fixed_t)a, (fixed_t)b), fr = (fixed_t)(((long long)(int32_t)a * (int32_t)b) >> 16);
        uint32_t m = __mulsi3(a, b), mr = a * b;
        uint64_t A = (uint64_t)a << 17 | b, B = (uint64_t)b * 3 + a;
        if (f != fr || m != mr || __muldi3(A, B) != A * B) {
            if (bad++ < 5) printf("MISMATCH a=%08x b=%08x fix %d/%d mul %u/%u\n", a, b, f, fr, m, mr);
        }
    }
    printf("%s: %ld mismatches in %ld cases\n", bad ? "FAIL" : "PASS", bad, N_RANDOM + 100);
    return bad != 0;
}
