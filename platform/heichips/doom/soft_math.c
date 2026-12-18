/*
 * soft_math.c — quarter-square multiply for RV32I without M (FazyRV ExoTiny).
 * a * b = sq[a + b] - sq[|a - b|] with sq[n] = floor(n^2 / 4), exact for 16-bit a, b (a + b and a - b have
 * the same parity). sq lives in PSRAM (512 KB, built at boot without '*'). One 16x16 product = 2 table
 * loads, ~440 clk on ExoTiny vs ~4,600 clk for libgcc's shift-add __mulsi3.
 * Overrides libgcc __mulsi3 / __muldi3 (this file is built without LTO and without using '*'), and
 * provides FixedMul (bit-exact with ((long long)a * b) >> FRACBITS).
 */

#include <stdint.h>
#include <stddef.h>

#include "soft_math.h"

#define HALF_BITS 16U
#define HALF_MASK 0xFFFFU
#define SQ_ENTRIES (2U * HALF_MASK + 1U)   /* n = a + b <= 2 * 0xFFFF */
#define WORD_BITS 32U
#define FRAC_BITS 16U
#define FRAC_ROUND 0xFFFFU                 /* floor of a negative product: round the magnitude up */

extern void *_sbrk(ptrdiff_t incr);

static uint32_t *sq;

void soft_math_init(void)
{
    sq = (uint32_t *)_sbrk((ptrdiff_t)(SQ_ENTRIES * sizeof(uint32_t)));
    /* n = 2m: m^2; n = 2m + 1: m^2 + m. m^2 by adding odd numbers (no multiply). */
    uint32_t m2 = 0, odd = 1;
    for (uint32_t m = 0, n = 0; n < SQ_ENTRIES; m++) {
        sq[n++] = m2;
        if (n < SQ_ENTRIES)
            sq[n++] = m2 + m;
        m2 += odd;
        odd += 2U;
    }
}

static inline uint32_t mul16(uint32_t a, uint32_t b)
{
    uint32_t d = a > b ? a - b : b - a;
    return sq[a + b] - sq[d];
}

/* Unsigned 32 x 32 -> 64. */
static inline uint64_t mul32x32(uint32_t a, uint32_t b)
{
    uint32_t al = a & HALF_MASK, ah = a >> HALF_BITS, bl = b & HALF_MASK, bh = b >> HALF_BITS;
    uint64_t r = mul16(al, bl);
    if (ah)
        r += (uint64_t)mul16(ah, bl) << HALF_BITS;
    if (bh) {
        r += (uint64_t)mul16(al, bh) << HALF_BITS;
        if (ah)
            r += (uint64_t)mul16(ah, bh) << WORD_BITS;
    }
    return r;
}

/* Low 32 bits of a * b (same for signed and unsigned): magnitudes keep small negative operands cheap. */
__attribute__((used)) uint32_t __mulsi3(uint32_t a, uint32_t b)
{
#if EXO_CCX
    return ccx_mul(a, b);
#endif
    uint32_t neg = 0;
    if ((int32_t)a < 0) {
        a = 0U - a;
        neg = ~neg;
    }
    if ((int32_t)b < 0) {
        b = 0U - b;
        neg = ~neg;
    }
    uint32_t al = a & HALF_MASK, ah = a >> HALF_BITS, bl = b & HALF_MASK, bh = b >> HALF_BITS;
    uint32_t r = mul16(al, bl);
    if (ah)
        r += mul16(ah, bl) << HALF_BITS;
    if (bh)
        r += mul16(al, bh) << HALF_BITS;
    return neg ? 0U - r : r;
}

/* Low 64 bits of a * b. */
__attribute__((used)) uint64_t __muldi3(uint64_t a, uint64_t b)
{
    uint32_t al = (uint32_t)a, ah = (uint32_t)(a >> WORD_BITS);
    uint32_t bl = (uint32_t)b, bh = (uint32_t)(b >> WORD_BITS);
    uint64_t r = mul32x32(al, bl);
    uint32_t cross = 0;
    if (ah)
        cross += __mulsi3(ah, bl);
    if (bh)
        cross += __mulsi3(al, bh);
    return r + ((uint64_t)cross << WORD_BITS);
}

#if !EXO_CCX && FIXEDMUL_EXTERN   /* FIXEDMUL_EXTERN=0: the engine's FixedMul (e.g. Zmmul) */
fixed_t FixedMul(fixed_t a, fixed_t b)
{
    uint32_t ua = (uint32_t)a, ub = (uint32_t)b, neg = 0;
    if (a < 0) {
        ua = 0U - ua;
        neg = ~neg;
    }
    if (b < 0) {
        ub = 0U - ub;
        neg = ~neg;
    }
    uint64_t p = mul32x32(ua, ub);
    if (neg)   /* floor((-p) / 2^16) = -ceil(p / 2^16) */
        return (fixed_t)(0U - (uint32_t)((p + FRAC_ROUND) >> FRAC_BITS));
    return (fixed_t)(uint32_t)(p >> FRAC_BITS);
}
#endif /* !EXO_CCX && FIXEDMUL_EXTERN */
