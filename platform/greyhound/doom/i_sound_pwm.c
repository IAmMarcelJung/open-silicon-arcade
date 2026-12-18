// i_sound_pwm.c — Doom sound effects on the fabric audio block next to icache_fb (bringup
// designs/greyhound/audio_pwm, or audio_i2s with AUDIO_OUT=i2s: same registers, own sample clock):
// replaces doom_riscv/src/riscv/s_sound.c (SOUND=1). No music.
// 8 channels, mono, mixed one output sample (AUD_NXT per write) per fabric_irq[1] interrupt; the
// handler and the channel state sit in SRAM (IRQ_VEC=sram), sample data are read in place from the
// WAD in boot flash (XIP), one word per channel per 4 samples. The handler writes the sample mixed in the previous call first, so the
// deadline (one sample period) only covers interrupt entry. With no channel playing it writes
// silence and turns its interrupt off; the core then holds mid level (underrun = hold).
// Distance attenuation as linuxdoom S_AdjustSoundParams; stereo separation and pitch dropped.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "doomdef.h"
#include "doomstat.h"
#include "p_local.h"
#include "s_sound.h"
#include "sounds.h"
#include "w_wad.h"

#include "greyhound_v1.h"
#if CFG_STORE
#include "cfg_store.h"
#endif

// ── audio_pwm registers (icache_fb ctrl block, word index 6 / 7) ──
#define AUD_CTRL_BLOCK   0x00400000u
#define AUD_REG_DATA     0x18u
#define AUD_REG_CTRL     0x1Cu
#define AUD_DATA         ((volatile uint32_t *)(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_DATA))
#define AUD_CTRL         ((volatile uint32_t *)(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_CTRL))
#define AUD_CTRL_EN      0x1u
#define AUD_CTRL_IRQ     0x2u
#define AUD_CTRL_CLR     0x4u
#ifndef AUD_NXT
#define AUD_NXT          1           // samples per write (core parameter NXT)
#endif
#ifndef SND_BLOCK
#define SND_BLOCK        0           // samples mixed per refill (0: one per interrupt)
#endif
#ifndef AUD_TICK_CLKS
#define AUD_TICK_CLKS    2400u       // fabric clocks per sample: audio_pwm 3 VGA lines, audio_i2s 2048
#endif
#ifndef FABRIC_CLK_DIV
#define FABRIC_CLK_DIV   1           // CPU clocks per fabric clock (half-rate fabric: 2)
#endif
#define AUD_RATE         (F_CPU / (AUD_TICK_CLKS * FABRIC_CLK_DIV))   // pwm 10490 Hz, i2s 12292 Hz
#define AUD_IRQ_MIE      (1u << 17)  // fabric_irq[1] = fast irq 1
#define MSTATUS_MIE      (1u << 3)

// ── Mixer ──
#ifndef MIX_CH
#define MIX_CH           8           // vanilla Doom default snd_channels = 3
#endif
#define SMP_BITS         8
#define SMP_MID          (1 << (SMP_BITS - 1))
#define SMP_MAX          ((1 << SMP_BITS) - 1)
#define VOL_BITS         6           // channel gain 0..VOL_ONE
#define VOL_ONE          (1 << VOL_BITS)
#define SFX_VOL_MAX      15          // snd_SfxVolume range 0..15
#define MIX_HEADROOM     2           // full volume = 1/2 scale per channel (demo: 5 % clipped at 1/1)
#define POS_BITS         16          // sample position 16.16

// ── DMX sound lumps: u16 format, u16 rate, u32 length, then 8-bit unsigned samples, the first and
// last DMX_PAD bytes of which are padding ──
#define DMX_HDR          8
#define DMX_RATE_OFS     2
#define DMX_LEN_OFS      4
#define DMX_PAD          16
#define SFX_NAME_LEN     9           // "ds" + 6 + NUL
#define LUMP_UNSET       (-1)        // S_sfx lumpnum before the first lookup (sounds.c leaves 0 = PLAYPAL)
#define LUMP_NONE        (-2)        // not in the (stripped) WAD: silent, no repeated lookups

// ── linuxdoom s_sound.c distance model ──
#define S_CLIPPING_DIST  (1200 * FRACUNIT)
#define S_CLOSE_DIST     (200 * FRACUNIT)
#define S_ATTENUATOR     ((S_CLIPPING_DIST - S_CLOSE_DIST) >> FRACBITS)
#define BOSS_MAP         8           // no clipping on map 8

#define SRAM_DATA        __attribute__((section(".sram_data")))
#define SRAM_CODE        __attribute__((section(".sram_text.i_sound_pwm")))

typedef struct {
    const uint8_t *p;                // samples (flash)
    uint32_t       pos, step, end;   // POS_BITS fixed point
    int32_t        vol;              // 0..VOL_ONE
    uint32_t       wa, w;            // last flash word read (address, data): 1 XIP access per 4 samples
} mix_ch_t;

// Interrupt-side state (SRAM)
static mix_ch_t ch[MIX_CH] SRAM_DATA;
static volatile uint32_t ch_on SRAM_DATA;     // bit i: channel i playing (the handler clears it at the end)
static uint32_t aud_next SRAM_DATA;  // mixed sample(s) for the next write
static volatile uint32_t aud_irq_on SRAM_DATA;

// Game-side state
static void       *ch_origin[MIX_CH];
static sfxinfo_t  *ch_sfx[MIX_CH];

int snd_SfxVolume = SFX_VOL_MAX;
int snd_MusicVolume;
int numChannels;

static inline uint32_t irq_off(void)
{
    uint32_t m;
    __asm__ volatile("csrrc %0, mstatus, %1" : "=r"(m) : "r"(MSTATUS_MIE));
    return m & MSTATUS_MIE;
}

static inline void irq_restore(uint32_t m)
{
    if (m)
        __asm__ volatile("csrs mstatus, %0" ::"r"(MSTATUS_MIE));
}

static inline __attribute__((always_inline)) uint32_t mix_one(void)
{
    int32_t acc = 0;
    for (uint32_t m = ch_on; m; m &= m - 1) {
        uint32_t i = (uint32_t)__builtin_ctz(m);
        mix_ch_t *c = &ch[i];
        uint32_t a = (uint32_t)c->p + (c->pos >> POS_BITS);
        uint32_t wa = a & ~(uint32_t)(sizeof(uint32_t) - 1);
        if (wa != c->wa) {
            c->wa = wa;
            c->w = *(const uint32_t *)wa;
        }
        int32_t smp = (int32_t)((c->w >> ((a - wa) * SMP_BITS)) & SMP_MAX);
        acc += (smp - SMP_MID) * c->vol;
        c->pos += c->step;
        if (c->pos >= c->end)
            ch_on &= ~(1u << i);
    }
    acc = (acc >> VOL_BITS) + SMP_MID;
    return (uint32_t)(acc < 0 ? 0 : acc > SMP_MAX ? SMP_MAX : acc);
}

#if SND_BLOCK
// Block mixing: snd_refill mixes SND_BLOCK samples per channel visit (channel state loaded once per
// block); the interrupt (asm below) only writes the next queued sample and refills right after the last
// one (a full sample period before the next deadline), or first when the queue is empty (start).
#if AUD_NXT != 1
#error "SND_BLOCK needs AUD_NXT 1"
#endif
#define AUD_DATA_ASM     "0x50400018"   // = AUD_DATA (asm literal)
#define SMP_MID_ASM      "128"          // = SMP_MID
_Static_assert(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_DATA == 0x50400018u, "AUD_DATA_ASM");
_Static_assert(SMP_MID == 128, "SMP_MID_ASM");
typedef struct {
    uint32_t rd, n;                  // next index, samples left (asm offsets 0 / 4)
    uint8_t  buf[SND_BLOCK];         // asm offset 8
} snd_q_t;
snd_q_t snd_q SRAM_DATA __attribute__((used));

void __attribute__((used, noinline)) SRAM_CODE snd_refill(void)
{
    uint32_t on = ch_on;
    if (!on) {
        *AUD_CTRL = AUD_CTRL_EN;     // idle: irq off, the core holds the last sample
        aud_irq_on = 0;
        snd_q.n = 0;
        return;
    }
    int32_t acc[SND_BLOCK] = {0};
    for (uint32_t m = on; m; m &= m - 1) {
        uint32_t i = (uint32_t)__builtin_ctz(m);
        mix_ch_t *c = &ch[i];
        uint32_t p = (uint32_t)c->p, pos = c->pos, step = c->step, end = c->end, wa = c->wa, w = c->w;
        int32_t vol = c->vol;
        for (uint32_t k = 0; k < SND_BLOCK; k++) {
            uint32_t a = p + (pos >> POS_BITS);
            uint32_t aw = a & ~(uint32_t)(sizeof(uint32_t) - 1);
            if (aw != wa) {
                wa = aw;
                w = *(const uint32_t *)aw;
            }
            acc[k] += ((int32_t)((w >> ((a - aw) * SMP_BITS)) & SMP_MAX) - SMP_MID) * vol;
            pos += step;
            if (pos >= end) {
                on &= ~(1u << i);
                break;
            }
        }
        c->pos = pos;
        c->wa = wa;
        c->w = w;
    }
    ch_on = on;                      // game code changes ch_on only with interrupts off
    for (uint32_t k = 0; k < SND_BLOCK; k++) {
        int32_t v = (acc[k] >> VOL_BITS) + SMP_MID;
        snd_q.buf[k] = (uint8_t)(v < 0 ? 0 : v > SMP_MAX ? SMP_MAX : v);
    }
    snd_q.rd = 0;
    snd_q.n = SND_BLOCK;
}

// Fast path saves 3 registers; the refill path the other caller-saved ones (80 B frame, 16 B aligned).
// Start (queue empty): mid level first (the old handler's first write), so the refill has a full period.
__asm__(".pushsection .sram_text.i_sound_isr, \"ax\", @progbits\n"
        ".globl fabric_irq1_handler\n"
        ".balign 4\n"
        "fabric_irq1_handler:\n"
        "  addi sp, sp, -80\n"
        "  sw a0, 0(sp)\n  sw a1, 4(sp)\n  sw a2, 8(sp)\n"
        "  lui a0, %hi(snd_q)\n  addi a0, a0, %lo(snd_q)\n"
        "  lw a1, 4(a0)\n"
        "  beqz a1, 2f\n"                       // empty (start): mid level now, refill
        "  lw a1, 0(a0)\n"
        "  add a2, a0, a1\n  lbu a2, 8(a2)\n"
        "  addi a1, a1, 1\n  sw a1, 0(a0)\n"
        "  li a1, " AUD_DATA_ASM "\n  sw a2, 0(a1)\n"
        "  lw a1, 4(a0)\n  addi a1, a1, -1\n  sw a1, 4(a0)\n"
        "  beqz a1, 4f\n"                       // last one sent: refill now (a period before the deadline)
        "9:lw a0, 0(sp)\n  lw a1, 4(sp)\n  lw a2, 8(sp)\n"
        "  addi sp, sp, 80\n"
        "  mret\n"
        "2:li a1, " AUD_DATA_ASM "\n  li a2, " SMP_MID_ASM "\n  sw a2, 0(a1)\n"
        "4:sw ra, 12(sp)\n  sw t0, 16(sp)\n  sw t1, 20(sp)\n  sw t2, 24(sp)\n  sw a3, 28(sp)\n"
        "  sw a4, 32(sp)\n  sw a5, 36(sp)\n  sw a6, 40(sp)\n  sw a7, 44(sp)\n  sw t3, 48(sp)\n"
        "  sw t4, 52(sp)\n  sw t5, 56(sp)\n  sw t6, 60(sp)\n"
        "  call snd_refill\n"
        "  lw ra, 12(sp)\n  lw t0, 16(sp)\n  lw t1, 20(sp)\n  lw t2, 24(sp)\n  lw a3, 28(sp)\n"
        "  lw a4, 32(sp)\n  lw a5, 36(sp)\n  lw a6, 40(sp)\n  lw a7, 44(sp)\n  lw t3, 48(sp)\n"
        "  lw t4, 52(sp)\n  lw t5, 56(sp)\n  lw t6, 60(sp)\n"
        "  j 9b\n"
        ".popsection\n");
#else
void __attribute__((interrupt("machine"))) SRAM_CODE fabric_irq1_handler(void)
{
    *AUD_DATA = aud_next;            // first: the sample deadline
    if (!ch_on) {
        aud_next = SMP_MID;
        *AUD_CTRL = AUD_CTRL_EN;     // idle: irq off, the core holds the last (silent) sample
        aud_irq_on = 0;
        return;
    }
    uint32_t v = 0;
    for (uint32_t k = 0; k < AUD_NXT; k++)
        v |= mix_one() << (k * SMP_BITS);
    aud_next = v;
}
#endif

static uint32_t silence_word(void)
{
    uint32_t v = 0;
    for (uint32_t k = 0; k < AUD_NXT; k++)
        v |= (uint32_t)SMP_MID << (k * SMP_BITS);
    return v;
}

// Channel volume for a source (linuxdoom S_AdjustSoundParams, mono); 0 = inaudible.
static int adjust_vol(mobj_t *listener, mobj_t *source, int vol)
{
    fixed_t adx = abs(listener->x - source->x);
    fixed_t ady = abs(listener->y - source->y);
    fixed_t dist = adx + ady - ((adx < ady ? adx : ady) >> 1);
    if (gamemap != BOSS_MAP && dist > S_CLIPPING_DIST)
        return 0;
    if (dist < S_CLOSE_DIST)
        return vol;
    if (gamemap == BOSS_MAP && dist > S_CLIPPING_DIST)
        dist = S_CLIPPING_DIST;
    return vol * ((S_CLIPPING_DIST - dist) >> FRACBITS) / S_ATTENUATOR;
}

static int32_t mix_vol(int vol)
{
    return vol * VOL_ONE / (SFX_VOL_MAX * MIX_HEADROOM);
}

static void stop_channel(int i)
{
    uint32_t m = irq_off();
    ch_on &= ~(1u << i);
    irq_restore(m);
    ch_origin[i] = NULL;
    ch_sfx[i] = NULL;
}

static int channel_live(int i)
{
    return (ch_on >> i) & 1u;
}

void S_Init(int sfxVolume, int musicVolume)
{
    (void)musicVolume;
    for (int i = 1; i < NUMSFX; i++)   // as stock s_sound.c: lumps not looked up yet
        S_sfx[i].lumpnum = LUMP_UNSET;
    (void)sfxVolume;                 // M_LoadDefaults' 8: the build default / settings record win
#if CFG_STORE
    S_SetSfxVolume((int)cfg_sfx_vol(SND_VOL));
#else
    S_SetSfxVolume(SND_VOL);
#endif
    aud_next = silence_word();
#if SND_BLOCK
    snd_q.n = 0;
#endif
    *AUD_CTRL = AUD_CTRL_EN;
    __asm__ volatile("csrs mie, %0" ::"r"(AUD_IRQ_MIE));
    __asm__ volatile("csrs mstatus, %0" ::"r"(MSTATUS_MIE));
}

// I_Quit restart: audio core off (no irq, no output) before the jump to the reset vector.
void snd_quiesce(void)
{
    *AUD_CTRL = 0;
    aud_irq_on = 0;
}

void S_Start(void)
{
    for (int i = 0; i < MIX_CH; i++)
        stop_channel(i);
}

void S_StopSound(void *origin)
{
    for (int i = 0; i < MIX_CH; i++)
        if (channel_live(i) && ch_origin[i] == origin)
            stop_channel(i);
}

// Free channel, else one playing a less important sound (higher priority value), else -1.
static int get_channel(sfxinfo_t *sfx)
{
    for (int i = 0; i < MIX_CH; i++)
        if (!channel_live(i))
            return i;
    for (int i = 0; i < MIX_CH; i++)
        if (ch_sfx[i] && ch_sfx[i]->priority >= sfx->priority) {
            stop_channel(i);
            return i;
        }
    return -1;
}

static int sfx_lump(sfxinfo_t *sfx)
{
    if (sfx->link)                   // linked sfx (chgun) play the link's samples
        sfx = sfx->link;
    if (sfx->lumpnum == LUMP_UNSET) {
        char name[SFX_NAME_LEN];
        snprintf(name, sizeof name, "ds%s", sfx->name);
        int lump = W_CheckNumForName(name);
        sfx->lumpnum = lump < 0 ? LUMP_NONE : lump;
    }
    return sfx->lumpnum;
}

void S_StartSoundAtVolume(void *origin, int sfx_id, int volume)
{
    sfxinfo_t *sfx = &S_sfx[sfx_id];
    if (sfx->link) {
        volume += sfx->volume;
        if (volume < 1)
            return;
        if (volume > snd_SfxVolume)
            volume = snd_SfxVolume;
    }
    mobj_t *listener = players[consoleplayer].mo;
    if (origin && listener && origin != listener) {
        volume = adjust_vol(listener, origin, volume);
        if (volume <= 0)
            return;
    }
    int lump = sfx_lump(sfx);
    if (lump < 0 || lumpinfo[lump].size <= DMX_HDR + 2 * DMX_PAD)
        return;
    S_StopSound(origin);
    int i = get_channel(sfx);
    if (i < 0)
        return;
    const uint8_t *d = (const uint8_t *)(WAD_FLASH_ADDR + lumpinfo[lump].position);
    uint32_t rate = d[DMX_RATE_OFS] | (uint32_t)d[DMX_RATE_OFS + 1] << 8;
    uint32_t len = d[DMX_LEN_OFS] | (uint32_t)d[DMX_LEN_OFS + 1] << 8 |
                   (uint32_t)d[DMX_LEN_OFS + 2] << 16 | (uint32_t)d[DMX_LEN_OFS + 3] << 24;
    if (len > (uint32_t)lumpinfo[lump].size - DMX_HDR)
        len = (uint32_t)lumpinfo[lump].size - DMX_HDR;
    if (len <= 2 * DMX_PAD)
        return;
    ch_origin[i] = origin;
    ch_sfx[i] = sfx;
    uint32_t m = irq_off();
    ch[i].p = d + DMX_HDR + DMX_PAD;
    ch[i].pos = 0;
    ch[i].step = (rate << POS_BITS) / AUD_RATE;
    ch[i].end = (len - 2 * DMX_PAD) << POS_BITS;
    ch[i].vol = mix_vol(volume);
    ch[i].wa = 0;                    // flash offset 0 = vectors, never sample data
    ch_on |= 1u << i;
    if (!aud_irq_on) {               // irq fires at once (nxt empty): writes silence, mixes on
        aud_irq_on = 1;
        *AUD_CTRL = AUD_CTRL_EN | AUD_CTRL_IRQ | AUD_CTRL_CLR;
    }
    irq_restore(m);
}

void S_StartSound(void *origin, int sound_id)
{
    S_StartSoundAtVolume(origin, sound_id, snd_SfxVolume);
}

void S_UpdateSounds(void *listener_p)
{
    mobj_t *listener = listener_p;
    for (int i = 0; i < MIX_CH; i++) {
        if (!channel_live(i)) {
            ch_origin[i] = NULL;
            ch_sfx[i] = NULL;
            continue;
        }
        mobj_t *src = ch_origin[i];
        if (!src || !listener || src == listener)
            continue;
        int vol = adjust_vol(listener, src, snd_SfxVolume);
        if (vol <= 0)
            stop_channel(i);
        else
            ch[i].vol = mix_vol(vol);   // one aligned word store: atomic for the handler
    }
}

void S_SetSfxVolume(int volume)
{
    snd_SfxVolume = volume < 0 ? 0 : volume > SFX_VOL_MAX ? SFX_VOL_MAX : volume;
}

void S_PauseSound(void) {}
void S_ResumeSound(void) {}
void S_StartMusic(int music_id) { (void)music_id; }
void S_ChangeMusic(int music_id, int looping) { (void)music_id; (void)looping; }
void S_StopMusic(void) {}
void S_SetMusicVolume(int volume) { snd_MusicVolume = volume; }
