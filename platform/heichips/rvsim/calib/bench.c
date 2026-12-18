/* Doom-like kernels on FazyRV ExoTiny: code in QSPI flash, data in QSPI PSRAM. */
#include <stdint.h>
#define UART_REG (*(volatile uint32_t *)0x30000004)
#define FRACBITS 16
#define COL_HEIGHT 100
#define SPAN_WIDTH 160
#define TEX_SIZE 128
#define MUL_CALLS 64
typedef int32_t fixed_t;

static uint8_t texture[TEX_SIZE];
static uint8_t colormap[256];
static uint8_t screen[SPAN_WIDTH * COL_HEIGHT];
static uint8_t flat[64 * 64];
volatile int32_t sink;

static void put(char c) { UART_REG = (uint32_t)c; }

__attribute__((noinline)) static fixed_t fixed_mul(fixed_t a, fixed_t b)
{
    return (fixed_t)(((int64_t)a * b) >> FRACBITS);
}

__attribute__((noinline)) static void draw_column(uint8_t *dest, fixed_t frac, fixed_t step)
{
    for (int count = COL_HEIGHT; count > 0; count--) {
        *dest = colormap[texture[(frac >> FRACBITS) & (TEX_SIZE - 1)]];
        dest += SPAN_WIDTH;
        frac += step;
    }
}

__attribute__((noinline)) static void draw_span(uint8_t *dest, uint32_t xfrac, uint32_t yfrac, uint32_t xstep, uint32_t ystep)
{
    for (int count = SPAN_WIDTH; count > 0; count--) {
        uint32_t spot = ((yfrac >> (16 - 6)) & (63 * 64)) + ((xfrac >> 16) & 63);
        *dest++ = colormap[flat[spot]];
        xfrac += xstep;
        yfrac += ystep;
    }
}

int main(void)
{
    for (int i = 0; i < TEX_SIZE; i++) texture[i] = (uint8_t)(i * 3);
    for (int i = 0; i < 256; i++) colormap[i] = (uint8_t)(255 - i);
    for (int i = 0; i < 64 * 64; i += 61) flat[i] = (uint8_t)i;
    put('A');
#if defined(K_COL)
    draw_column(screen, 0x1234, 0x8000);
#elif defined(K_SPAN)
    draw_span(screen, 0x10000, 0x20000, 0x1800, 0x0c00);
#elif defined(K_ISA)
    extern void isa_kernel(void); isa_kernel();
#elif defined(K_MUL)
    int32_t acc = 0;
    for (int i = 0; i < MUL_CALLS; i++) acc += fixed_mul(0x12345 + i, 0x6789a - i);
    sink = acc;
#endif
    put('D'); put('O'); put('N'); put('E');
    for (;;) ;
}
