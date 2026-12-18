// cpu.h — CV32E40X helpers: cycle counter, sleep.
#ifndef COMMON_CPU_H
#define COMMON_CPU_H

#include <stdint.h>

#ifdef HOST_BUILD
// Host checks: "sleep/spin forever" = dump the screen and exit 0 (pass) / 1 (fail).
#include <stdlib.h>
int fb_write_ppm(const char *path);
static inline void cpu_cycle_counter_enable(void) {}
static inline void cpu_spin_cycles(uint32_t n) { (void)n; }
static inline uint32_t cpu_cycles(void)
{
    static uint32_t fake;
    return fake++;
}
static inline void cpu_sleep_forever(void)
{
    fb_write_ppm(HOST_PPM_PATH);
    exit(EXIT_SUCCESS);
}
static inline void cpu_spin_forever(void)
{
    fb_write_ppm(HOST_PPM_PATH);
    exit(EXIT_FAILURE);
}
#else
// mcountinhibit resets to "all inhibited" on CV32E40X: mcycle stays 0 until cleared.
#define CPU_CSR_MCOUNTINHIBIT "0x320"

static inline void cpu_cycle_counter_enable(void)
{
    __asm__ volatile("csrw " CPU_CSR_MCOUNTINHIBIT ", zero");
}

static inline uint32_t cpu_cycles(void)
{
    uint32_t c;
    __asm__ volatile("rdcycle %0" : "=r"(c));
    return c;
}

// Busy-wait n cycles (bench clock-switch windows).
static inline void cpu_spin_cycles(uint32_t n)
{
    cpu_cycle_counter_enable();
    for (uint32_t t0 = cpu_cycles(); cpu_cycles() - t0 < n;)
        ;
}

// wfi drives core_sleep high (bench "done/pass" signal); no IRQs are enabled.
static inline void cpu_sleep_forever(void)
{
    for (;;)
        __asm__ volatile("wfi");
}

// Busy loop: core_sleep stays low (bench "fail" signal).
static inline void cpu_spin_forever(void)
{
    for (;;)
        __asm__ volatile("");
}
#endif

#endif
