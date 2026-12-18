// fab_cfg.h — fabric bitstream load with resync, check and retry (FB_CFG_RETRY).
// fabric_config (fabulous_fabric rtl) leaves busy only on a header word with the desync bit, so one extra or lost
// word shifts the framing and busy stays 1. fab_cfg_load resyncs the FSM before each load, hashes the words as
// streamed against a second flash read, and reloads on an early desync, a busy timeout or a hash mismatch.
#ifndef COMMON_FAB_CFG_H
#define COMMON_FAB_CFG_H

#include <stdbool.h>
#include <stdint.h>

#define FAB_CFG_TRIES 4u                 // loads before giving up

// Per-try outcome codes (fab_cfg_diag.log).
#define FAB_CFG_OK      'K'              // busy fell, hash matched
#define FAB_CFG_TIMEOUT 'T'              // busy still 1 after the last word; resync brought it to 0
#define FAB_CFG_LOCKUP  'L'              // busy still 1 after the resync too: FSM out of its states (reset only)
#define FAB_CFG_HASH    'H'              // busy fell but the streamed words differ from the reference read
#define FAB_CFG_EARLY   'E'              // busy already 0 before the last word (early desync: a word was lost)
#define FAB_CFG_KEPT    'S'              // CFG_SKIP_SAME: same bitstream handed over by a warm restart, not reloaded

struct fab_cfg_diag {
    uint32_t tries;                      // loads streamed
    uint32_t busy_entry;                 // busy before the CPU wrote anything (1 = FSM already framing)
    uint32_t busy_synced;                // busy after the first resync (1 = not resyncable before any load)
    uint32_t ready_cycles;               // last load: cycles from the last word to busy = 0 (or the timeout)
    uint32_t hash_ref;                   // reference hash of the bitstream (flash read)
    uint32_t hash_last;                  // hash of the words as streamed by the last load
    char log[FAB_CFG_TRIES + 1];         // outcome per try, NUL-terminated
};

extern struct fab_cfg_diag fab_cfg_diag;

// Load words[0..n) into the fabric. true = configured (busy 0, hash OK); false = gave up (see fab_cfg_diag).
bool fab_cfg_load(const uint32_t *words, uint32_t n);
// Print fab_cfg_diag (two console lines).
void fab_cfg_report(void);

#if CFG_SKIP_SAME
// Warm-restart handoff in SRAM .sram_noinit: whoever configured the fabric writes {magic, bitstream hash, ~hash}
// (fab_cfg_handoff_write) right before it jumps to the reset vector (Quit; later the boot selector); start.S copies it
// to fab_cfg_handoff_boot and clears it first thing, so it is good for exactly one boot. Power-up (random SRAM), the
// reset button or another bitstream find no valid record and load as usual. HANDOFF_FIXED (multi-game flash,
// handoff.mk): fab_cfg_handoff sits at the fixed SRAM address all images of the flash agree on (linker --defsym).
#define FAB_CFG_HANDOFF_WORDS 3u
extern uint32_t fab_cfg_handoff[FAB_CFG_HANDOFF_WORDS];
extern uint32_t fab_cfg_handoff_boot[FAB_CFG_HANDOFF_WORDS];
// true = the boot record names this very bitstream: the fabric is configured with it, skip the load (log 'S').
// Consumes the record either way.
bool fab_cfg_keep(const uint32_t *words, uint32_t n);
// Record the bitstream loaded or kept at this boot, for the next warm restart.
void fab_cfg_handoff_write(void);
// true = this boot kept the fabric (fab_cfg_keep said yes): the picture of the previous image is still shown.
bool fab_cfg_kept(void);
#endif

#endif
