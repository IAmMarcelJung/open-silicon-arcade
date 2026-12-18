#ifndef CCX_H
#define CCX_H
/* FazyRV CCX (opcode custom-2 0x5B) = heichips/m4 fabric multiply unit; force-included when EXO_CCX=1.
 * funct3 1: FIXMUL (a*b)>>16 (floor, bit-exact with ((long long)a*b)>>FRACBITS); funct3 0: low 32 bits of a*b. */
#if EXO_CCX && !defined(__ASSEMBLER__)
static inline int ccx_fixmul(int a, int b)
{
    int r;
    __asm__(".insn r 0x5B, 1, 0, %0, %1, %2" : "=r"(r) : "r"(a), "r"(b));
    return r;
}

static inline unsigned ccx_mul(unsigned a, unsigned b)
{
    unsigned r;
    __asm__(".insn r 0x5B, 0, 0, %0, %1, %2" : "=r"(r) : "r"(a), "r"(b));
    return r;
}

/* FixedMul call sites (and m_fixed.h's prototype) become the inline instruction */
#define FixedMul(a, b) ccx_fixmul(a, b)
#endif
#endif /* CCX_H */
