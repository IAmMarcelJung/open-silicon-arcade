// fab_cfg.c — see fab_cfg.h. Runs from main flash before the fabric answers.
#include "fab_cfg.h"

#include <stdio.h>

#ifdef FAB_CFG_HOST
// Host test (doom/tools/fab_cfg_test.c) provides the fabric_config model.
void cfg_write(uint32_t w);
bool cfg_busy(void);
uint32_t cfg_cycles(void);
#else
#include <soc.h>
#include "cpu.h"
static inline void cfg_write(uint32_t w) { *REG_BITSTREAM = (int)w; }
static inline bool cfg_busy(void) { return *REG_FABRIC_CONFIG_BUSY != 0; }
static inline uint32_t cfg_cycles(void) { return cpu_cycles(); }
#endif

#define CFG_ROWS          16u            // fabric NumRows: data words per frame
#define CFG_DESYNC        (1u << 20)     // header bit: end of bitstream (FSM back to idle)
// From any FSM state: up to CFG_ROWS data words, then a header word: CFG_ROWS + 1, plus one spare.
#define CFG_RESYNC_WORDS  (CFG_ROWS + 2u)
#define CFG_READY_CYCLES  100000u        // busy falls a few cycles after the last word
#define FNV_BASIS         0x811C9DC5u
#define FNV_PRIME         0x01000193u

struct fab_cfg_diag fab_cfg_diag;

#if CFG_SKIP_SAME
#define HANDOFF_MAGIC   0x46414243u      // "FABC"
#define HANDOFF_HASH    1u
#define HANDOFF_CHECK   2u
#if !HANDOFF_FIXED
uint32_t fab_cfg_handoff[FAB_CFG_HANDOFF_WORDS] __attribute__((section(".sram_noinit")));
#endif
uint32_t fab_cfg_handoff_boot[FAB_CFG_HANDOFF_WORDS] __attribute__((section(".sram_noinit")));
#endif

// Idle ignores desync words; header/data states walk to idle.
static void cfg_resync(void)
{
    for (uint32_t i = 0; i < CFG_RESYNC_WORDS; i++)
        cfg_write(CFG_DESYNC);
}

static uint32_t hash_step(uint32_t h, uint32_t w)
{
    return (h ^ w) * FNV_PRIME;
}

static uint32_t cfg_hash(const volatile uint32_t *w, uint32_t n)
{
    uint32_t h = FNV_BASIS;
    for (uint32_t i = 0; i < n; i++)
        h = hash_step(h, w[i]);
    return h;
}

// Streams w[0..n), returns the hash of the words as written; *early = busy already 0 before the last word
// (an early desync: a lost word made a data word a header).
static uint32_t cfg_stream(const volatile uint32_t *w, uint32_t n, bool *early)
{
    uint32_t h = FNV_BASIS;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t x = w[i];
        if (i == n - 1)
            *early = !cfg_busy();
        cfg_write(x);
        h = hash_step(h, x);
    }
    return h;
}

// true = busy fell within CFG_READY_CYCLES; ready_cycles = time waited.
static bool cfg_wait_ready(void)
{
    uint32_t t0 = cfg_cycles(), dt = 0;
    while (cfg_busy() && (dt = cfg_cycles() - t0) < CFG_READY_CYCLES)
        ;
    fab_cfg_diag.ready_cycles = dt;
    return !cfg_busy();
}

bool fab_cfg_load(const uint32_t *words, uint32_t n)
{
    const volatile uint32_t *w = words;
    struct fab_cfg_diag *d = &fab_cfg_diag;
    d->busy_entry = cfg_busy();
    cfg_resync();
    d->busy_synced = cfg_busy();
    d->hash_ref = cfg_hash(w, n);
    for (d->tries = 0; d->tries < FAB_CFG_TRIES;) {
        if (d->tries)
            cfg_resync();
        bool early = false;
        d->hash_last = cfg_stream(w, n, &early);
        char r = FAB_CFG_OK;
        if (early) {
            r = FAB_CFG_EARLY;
        } else if (!cfg_wait_ready()) {
            cfg_resync();
            r = cfg_busy() ? FAB_CFG_LOCKUP : FAB_CFG_TIMEOUT;
        } else if (d->hash_last != d->hash_ref) {
            r = FAB_CFG_HASH;
            d->hash_ref = cfg_hash(w, n);  // either read may be the bad one
        }
        d->log[d->tries++] = r;
        d->log[d->tries] = '\0';
        if (r == FAB_CFG_OK)
            return true;
        if (r == FAB_CFG_LOCKUP)
            return false;                // only a SoC reset leaves it
    }
    return false;
}

#if CFG_SKIP_SAME
bool fab_cfg_keep(const uint32_t *words, uint32_t n)
{
    volatile uint32_t *r = fab_cfg_handoff_boot;
    uint32_t magic = r[0], hash = r[HANDOFF_HASH], check = r[HANDOFF_CHECK];
    for (uint32_t i = 0; i < FAB_CFG_HANDOFF_WORDS; i++)
        r[i] = 0;
    if (magic != HANDOFF_MAGIC || check != ~hash)
        return false;
    struct fab_cfg_diag *d = &fab_cfg_diag;
    d->hash_ref = cfg_hash(words, n);
    if (d->hash_ref != hash)
        return false;
    d->tries = 0;
    d->log[0] = FAB_CFG_KEPT;
    d->log[1] = '\0';
    return true;
}

void fab_cfg_handoff_write(void)
{
    const struct fab_cfg_diag *d = &fab_cfg_diag;
    char last = d->tries ? d->log[d->tries - 1] : d->log[0];
    if (last != FAB_CFG_OK && last != FAB_CFG_KEPT)
        return;                          // no good load to hand over
    uint32_t hash = d->hash_ref;
#if CFG_SKIP_TEST_BADHASH
    hash ^= 1u;                          // test build: the next boot must reload
#endif
    volatile uint32_t *r = fab_cfg_handoff;
    r[HANDOFF_HASH] = hash;
    r[HANDOFF_CHECK] = ~hash;
    r[0] = HANDOFF_MAGIC;
}

bool fab_cfg_kept(void)
{
    return fab_cfg_diag.log[0] == FAB_CFG_KEPT;
}
#endif

void fab_cfg_report(void)
{
    const struct fab_cfg_diag *d = &fab_cfg_diag;
    printf("CFG %s TRIES %lu B0 %lu BS %lu\n", d->log, (unsigned long)d->tries,
           (unsigned long)d->busy_entry, (unsigned long)d->busy_synced);
    printf("RDY %lu HASH %08lx\n", (unsigned long)d->ready_cycles, (unsigned long)d->hash_ref);
}
