// sd_i2s.cpp — Wolf3D digitized sound effects on the fabric audio_i2s block of icache_fb p8di / p8di2
// (SOUND=1; replaces id_sd.cpp / sd_null.cpp). No AdLib / PC speaker sounds, no music.
// Digis are read in place from the VSWAP in boot flash (tools/vswap_flash.py: pages back to back,
// so every digi is contiguous). Mono mixer of MIX_CH channels at the I2S rate, nearest-sample
// (default linear; SND_INTERP=0: nearest) resampling from 7042 Hz; one output sample per fabric_irq[1] interrupt. The handler is the
// direct-mode trap entry (mtvec mode 0): first in .sram_text, which starts 128 B aligned; it and
// the channel state sit in SRAM. It writes the sample mixed in the previous call first, so the
// deadline only covers interrupt entry. With no channel playing it turns its interrupt off.
// Channels as Wolf4SDL: 0 = player weapons, 1 = boss weapons, the rest shared (oldest replaced).
// Position (left/right attenuation 0..15) becomes a mono gain.
#include "wl_def.h"
#include <SDL_mixer.h>

#include "greyhound_v1.h"
extern "C" {
#include "fb.h"
#include "fbcon.h"
#include "cfg_store.h"
}

// ── audio_i2s registers (icache_fb ctrl block, word index 6 / 7) ──
#define AUD_CTRL_BLOCK   0x00400000u
#define AUD_REG_DATA     0x18u
#define AUD_REG_CTRL     0x1Cu
#define AUD_DATA         ((volatile uint32_t *)(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_DATA))
#define AUD_CTRL         ((volatile uint32_t *)(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_CTRL))
#define AUD_CTRL_EN      0x1u
#define AUD_CTRL_IRQ     0x2u
#define AUD_CTRL_CLR     0x4u
#define AUD_TICK_CLKS    2048u       // fabric clocks per sample (audio_i2s, 256 Fs)
#define AUD_RATE         (F_CPU / (AUD_TICK_CLKS * FABRIC_CLK_DIV))   // 12292 Hz at 25.175 / 50.35 (div 2)
#define AUD_IRQ_MIE      (1u << 17)  // fabric_irq[1] = fast irq 1
#define MSTATUS_MIE      (1u << 3)

// ── Mixer ──
#define MIX_CH           4
#define CH_PLAYER        0           // DigiChannel 0: player weapons
#define CH_BOSS          1           // DigiChannel 1: boss weapons
#define CH_SHARED        2           // first channel of the shared group
#define SMP_BITS         8
#define SMP_MID          (1 << (SMP_BITS - 1))
#define SMP_MAX          ((1 << SMP_BITS) - 1)
#define VOL_BITS         6           // channel gain 0..VOL_ONE
#define VOL_ONE          (1 << VOL_BITS)
#define MIX_HEADROOM     2           // full volume = 1/2 scale per channel
#define POS_BITS         16          // sample position 16.16
#define DIGI_RATE        7042        // Wolf3D digi sample rate (Wolf4SDL ORIGSAMPLERATE)
#define POS_ATTEN_MAX    15          // SetSoundLoc attenuation per side
#define WORD_BYTES       4u
#ifndef SND_INTERP
#define SND_INTERP       1           // linear interpolation between source samples (0: nearest)
#endif
#ifndef SND_IRQ
#define SND_IRQ          1           // 0 (diagnostic): audio interrupt never enabled = silent, same image layout
#endif
#define POS_FRAC_MASK    ((1u << POS_BITS) - 1)
#define SD_NO_CHANNEL    (-1)
// sfx volume 0..SFX_VOL_MAX, linear, SFX_VOL_UNITY = the original level (common/CONFIG.md scale, = Doom's menu).
// Build default SND_VOL; the flash config record (cfg_load) overrides it at boot; pad Select+L/R changes it live.
#define SFX_VOL_UNITY    8
#define SFX_VOL_MAX      ((int)CFG_VOL_MAX)
#ifndef SND_VOL
#define SND_VOL          4           // -6 dB vs the original (user: quieter)
#endif        // SD_PlayDigitized: nothing played (SD_PlaySound returns 0)

#define SRAM_ISR   __attribute__((section(".sram_text.vectors"), aligned(128), interrupt("machine")))
#define SRAM_STATE __attribute__((section(".sram_text.sd_state")))

typedef struct
{
    const uint8_t *p;                // samples (flash)
    uint32_t       pos, step, end;   // POS_BITS fixed point
    int32_t        vol;              // 0..VOL_ONE
    uint32_t       wa, w;            // last flash word read (address, data): 1 XIP access per 4 samples
#if SND_INTERP
    uint32_t       w1;               // the word after it
#endif
} mix_ch_t;

// Interrupt-side state (SRAM)
static mix_ch_t ch[MIX_CH] SRAM_STATE;
static volatile uint32_t ch_on SRAM_STATE;     // bit i: channel i playing (the handler clears it)
static uint32_t aud_next SRAM_STATE;           // mixed sample for the next write
static volatile uint32_t aud_irq_on SRAM_STATE;

typedef struct
{
    const uint8_t *p;
    uint32_t       len;
} digi_t;

static digi_t  *digis;
static word     NumDigi;
static uint32_t ch_age[MIX_CH];      // start order (shared group: replace the oldest)
static uint32_t ch_seq;
static int      LeftPosition, RightPosition;

globalsoundpos channelSoundPos[MIX_CHANNELS];
boolean AdLibPresent, SoundBlasterPresent = true, SoundPositioned;
SDMode  SoundMode;
SDSMode DigiMode;
SMMode  MusicMode;
int DigiMap[LASTSOUND];
int DigiChannel[STARTMUSIC - STARTDIGISOUNDS];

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
#if SND_INTERP
        // window w (at wa) + w1 (at wa + 4) holds samples a and a + 1: one flash read per word
        if (a + 1 >= c->wa + 2 * WORD_BYTES) {
            if (a >= c->wa + WORD_BYTES && a < c->wa + 2 * WORD_BYTES) {
                c->w = c->w1;
                c->wa += WORD_BYTES;
            } else {
                c->wa = a & ~(WORD_BYTES - 1);
                c->w = *(const uint32_t *)c->wa;
            }
            c->w1 = *(const uint32_t *)(c->wa + WORD_BYTES);   // past the end: flash, weight < 1 sample
        }
        uint32_t sh = (a - c->wa) * SMP_BITS;
        int32_t smp = (int32_t)((c->w >> sh) & SMP_MAX);
        int32_t nxt = sh < (WORD_BYTES - 1) * SMP_BITS ? (int32_t)((c->w >> (sh + SMP_BITS)) & SMP_MAX)
                                                       : (int32_t)(c->w1 & SMP_MAX);
        smp += ((nxt - smp) * (int32_t)(c->pos & POS_FRAC_MASK)) >> POS_BITS;
#else
        uint32_t wa = a & ~(WORD_BYTES - 1);
        if (wa != c->wa) {           // the XIP line is gone between interrupts: each read misses
            c->wa = wa;
            c->w = *(const uint32_t *)wa;
        }
        int32_t smp = (int32_t)((c->w >> ((a - wa) * SMP_BITS)) & SMP_MAX);
#endif
        acc += (smp - SMP_MID) * c->vol;
        c->pos += c->step;
        if (c->pos >= c->end)
            ch_on &= ~(1u << i);
    }
    acc = (acc >> VOL_BITS) + SMP_MID;
    return (uint32_t)(acc < 0 ? 0 : acc > SMP_MAX ? SMP_MAX : acc);
}
// Exception (direct mode: every trap enters sd_audio_irq): mcause / mepc / mtval on screen, then stop.
// Flash code, reached by an absolute jump (out of j range from SRAM); never returns.
extern "C" void __attribute__((noinline, used, noreturn)) sd_fatal_trap(void)
{
    uint32_t cause, epc, tval;
    __asm__ volatile("csrr %0, mcause" : "=r"(cause));
    __asm__ volatile("csrr %0, mepc" : "=r"(epc));
    __asm__ volatile("csrr %0, mtval" : "=r"(tval));
    CONSOLE_COLOURS(); fbcon_colour(FB_WHITE, FB_RED);
    fbcon_goto(0, 0);
    fbcon_printf("TRAP MCAUSE %08lX\nMEPC   %08lX\nMTVAL  %08lX\n", (unsigned long)cause,
                 (unsigned long)epc, (unsigned long)tval);
    for (;;)
        ;
}
#if !SND_BLOCK
// Direct-mode trap entry: only the audio interrupt is enabled; an exception goes to sd_fatal_trap.
extern "C" void SRAM_ISR sd_audio_irq(void)
{
    int32_t cause;
    __asm__ volatile("csrr %0, mcause" : "=r"(cause));
    if (cause >= 0) {
        __asm__ volatile("lui t0, %%hi(sd_fatal_trap)\n jr %%lo(sd_fatal_trap)(t0)" ::: "t0");
        __builtin_unreachable();
    }
    *AUD_DATA = aud_next;            // first: the sample deadline
    if (!ch_on) {
        aud_next = SMP_MID;
        *AUD_CTRL = AUD_CTRL_EN;     // idle: irq off, the core holds the last (silent) sample
        aud_irq_on = 0;
        return;
    }
    aud_next = mix_one();
}
#endif

static void stop_channel(int i)
{
    uint32_t m = irq_off();
    ch_on &= ~(1u << i);
    irq_restore(m);
}

static bool channel_live(int i)
{
    return (ch_on >> i) & 1u;
}

// Mono gain from SetSoundLoc's per-side attenuation (0 = loudest .. 15).
static int sfx_vol = SND_VOL;

// Channel gain at play/position time: the master volume costs nothing per sample.
static int32_t pos_vol(int l, int r)
{
    return (2 * POS_ATTEN_MAX - l - r) * VOL_ONE * sfx_vol / (2 * POS_ATTEN_MAX * MIX_HEADROOM * SFX_VOL_UNITY);
}

extern "C" int sd_sfx_vol_step(int delta)
{
    sfx_vol += delta;
    if (sfx_vol < 0)
        sfx_vol = 0;
    if (sfx_vol > SFX_VOL_MAX)
        sfx_vol = SFX_VOL_MAX;
    return sfx_vol;
}

// Digi list from the sound info page (last VSWAP page: start page, length per digi), as Wolf4SDL.
static void setup_digis(void)
{
    const word *info = (const word *)(const void *)PM_GetPage(ChunksInFile - 1);
    NumDigi = (word)(PM_GetPageSize(ChunksInFile - 1) / (2 * sizeof(word)));
    digis = (digi_t *)malloc(NumDigi * sizeof(digi_t));
    CHECKMALLOCRESULT(digis);
    for (int i = 0; i < NumDigi; i++) {
        int start = info[i * 2];
        if (start >= ChunksInFile - 1 - PMSoundStart) {
            NumDigi = (word)i;
            break;
        }
        digis[i].p = PM_GetSound(start);
        digis[i].len = info[i * 2 + 1];
        if (digis[i].p + digis[i].len > PM_GetEnd() || !PM_GetPageSize(PMSoundStart + start))
            digis[i].len = 0;        // shareware: registered-only digis have no pages
    }
    for (int i = 0; i < LASTSOUND; i++)
        DigiMap[i] = -1;
    for (int i = 0; i < STARTMUSIC - STARTDIGISOUNDS; i++)
        DigiChannel[i] = -1;
}

#if SND_BLOCK
// Block mixing (as Doom's i_sound_pwm.c): snd_refill mixes SND_BLOCK samples per channel visit (channel
// state loaded once per block); the interrupt (asm below) only writes the next queued sample and refills
// right after the last one (a full sample period before the next deadline), or first when the queue is
// empty (start: mid level now).
#define AUD_DATA_ASM     "0x50400018"   // = AUD_DATA (asm literal)
#define SMP_MID_ASM      "128"          // = SMP_MID
static_assert(FABRIC_BASE + AUD_CTRL_BLOCK + AUD_REG_DATA == 0x50400018u, "AUD_DATA_ASM");
static_assert(SMP_MID == 128, "SMP_MID_ASM");
typedef struct {
    uint32_t rd, n;                  // next index, samples left (asm offsets 0 / 4)
    uint8_t  buf[SND_BLOCK];         // asm offset 8
} snd_q_t;
extern "C" { snd_q_t snd_q SRAM_STATE __attribute__((used)); }
extern "C" void sd_audio_irq(void);

#ifndef SND_REFILL_SRAM
#define SND_REFILL_SRAM  1           // 1: snd_refill in SRAM (~340 B); 0: flash (XIP: misses every call)
#endif
#if SND_REFILL_SRAM
#define SND_REFILL_SECTION __attribute__((section(".sram_text.snd_refill")))
#else
#define SND_REFILL_SECTION
#endif
extern "C" void __attribute__((used, noinline)) SND_REFILL_SECTION snd_refill(void)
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
#if SND_INTERP
        uint32_t w1 = c->w1;
#endif
        int32_t vol = c->vol;
        for (uint32_t k = 0; k < SND_BLOCK; k++) {
            uint32_t a = p + (pos >> POS_BITS);
#if SND_INTERP
            if (a + 1 >= wa + 2 * WORD_BYTES) {   // window w (wa) + w1 (wa + 4): see mix_one
                if (a >= wa + WORD_BYTES && a < wa + 2 * WORD_BYTES) {
                    w = w1;
                    wa += WORD_BYTES;
                } else {
                    wa = a & ~(WORD_BYTES - 1);
                    w = *(const uint32_t *)wa;
                }
                w1 = *(const uint32_t *)(wa + WORD_BYTES);
            }
            uint32_t sh = (a - wa) * SMP_BITS;
            int32_t smp = (int32_t)((w >> sh) & SMP_MAX);
            int32_t nxt = sh < (WORD_BYTES - 1) * SMP_BITS ? (int32_t)((w >> (sh + SMP_BITS)) & SMP_MAX)
                                                           : (int32_t)(w1 & SMP_MAX);
            smp += ((nxt - smp) * (int32_t)(pos & POS_FRAC_MASK)) >> POS_BITS;
#else
            uint32_t aw = a & ~(WORD_BYTES - 1);
            if (aw != wa) {
                wa = aw;
                w = *(const uint32_t *)aw;
            }
            int32_t smp = (int32_t)((w >> ((a - aw) * SMP_BITS)) & SMP_MAX);
#endif
            acc[k] += (smp - SMP_MID) * vol;
            pos += step;
            if (pos >= end) {
                on &= ~(1u << i);
                break;
            }
        }
        c->pos = pos;
        c->wa = wa;
        c->w = w;
#if SND_INTERP
        c->w1 = w1;
#endif
    }
    ch_on = on;                      // game code changes ch_on only with interrupts off
    for (uint32_t k = 0; k < SND_BLOCK; k++) {
        int32_t v = (acc[k] >> VOL_BITS) + SMP_MID;
        snd_q.buf[k] = (uint8_t)(v < 0 ? 0 : v > SMP_MAX ? SMP_MAX : v);
    }
    snd_q.rd = 0;
    snd_q.n = SND_BLOCK;
}

// Direct-mode trap entry (first in .sram_text, 128 B aligned): mcause >= 0 = exception -> sd_fatal_trap.
// Fast path saves 3 registers; the refill path the other caller-saved ones (80 B frame, 16 B aligned).
__asm__(".pushsection .sram_text.vectors, \"ax\", @progbits\n"
        ".globl sd_audio_irq\n"
        ".balign 128\n"
        "sd_audio_irq:\n"
        "  addi sp, sp, -80\n"
        "  sw a0, 0(sp)\n  sw a1, 4(sp)\n  sw a2, 8(sp)\n"
        "  csrr a0, mcause\n"
        "  bgez a0, 8f\n"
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
        "8:lui t0, %hi(sd_fatal_trap)\n  jr %lo(sd_fatal_trap)(t0)\n"
        ".popsection\n");
#endif

void SD_Startup(void)
{
    sfx_vol = (int)cfg_sfx_vol(SND_VOL);
    setup_digis();
    aud_next = SMP_MID;
    *AUD_CTRL = AUD_CTRL_EN;         // DAC clocks run from now on (power-up ramp)
    __asm__ volatile("csrw mtvec, %0" ::"r"(&sd_audio_irq));   // mode 0 = direct
#if SND_IRQ
    __asm__ volatile("csrs mie, %0" ::"r"(AUD_IRQ_MIE));
#endif
    __asm__ volatile("csrs mstatus, %0" ::"r"(MSTATUS_MIE));
}

void SD_Shutdown(void) {}

#if MENU_EXT
// Quit -> boot selector (libc_backend.c _exit, irqs already off): the audio core stops, its irq with it.
extern "C" void snd_quiesce(void)
{
    *AUD_CTRL = 0;
}
#endif

// Reserved channel of the digi, else a free shared one, else the oldest shared one.
int SD_GetChannelForDigi(int which)
{
    if (DigiChannel[which] != -1)
        return DigiChannel[which];
    int oldest = CH_SHARED;
    for (int i = CH_SHARED; i < MIX_CH; i++) {
        if (!channel_live(i))
            return i;
        if (ch_age[i] < ch_age[oldest])
            oldest = i;
    }
    return oldest;
}

void SD_PositionSound(int leftvol, int rightvol)
{
    LeftPosition = leftvol;
    RightPosition = rightvol;
}

void SD_SetPosition(int channel, int leftvol, int rightvol)
{
    if (channel >= MIX_CH || !channel_live(channel)) {
        channelSoundPos[channel].valid = 0;   // finished (Wolf4SDL: SD_ChannelFinished)
        return;
    }
    ch[channel].vol = pos_vol(leftvol, rightvol);   // one aligned word store: atomic for the handler
}

int SD_PlayDigitized(word which, int leftpos, int rightpos)
{
    if (!DigiMode || which >= NumDigi || !digis[which].len)
        return SD_NO_CHANNEL;
    int i = SD_GetChannelForDigi(which);
    channelSoundPos[i].valid = 0;
    ch_age[i] = ++ch_seq;
    uint32_t m = irq_off();
    ch[i].p = digis[which].p;
    ch[i].pos = 0;
    ch[i].step = ((uint32_t)DIGI_RATE << POS_BITS) / AUD_RATE;
    ch[i].end = digis[which].len << POS_BITS;
    ch[i].vol = pos_vol(leftpos, rightpos);
    ch[i].wa = 0;                    // flash offset 0 = vectors, never sample data
    ch_on |= 1u << i;
    if (!aud_irq_on) {               // irq fires at once (buffer empty): writes silence, mixes on
        aud_irq_on = 1;
        *AUD_CTRL = AUD_CTRL_EN | AUD_CTRL_IRQ | AUD_CTRL_CLR;
    }
    irq_restore(m);
    return i;
}

boolean SD_PlaySound(soundnames sound)
{
    int lp = LeftPosition, rp = RightPosition;
    LeftPosition = RightPosition = 0;
    if (sound == -1 || DigiMode == sds_Off || DigiMap[sound] == -1)
        return false;
    int channel = SD_PlayDigitized((word)DigiMap[sound], lp, rp);
    return (boolean)(channel + 1);
}

void SD_StopDigitized(void)
{
    for (int i = 0; i < MIX_CH; i++)
        stop_channel(i);
}

void SD_StopSound(void) { SD_StopDigitized(); }
void SD_WaitSoundDone(void) {}
void SD_PrepareSound(int which) { (void)which; }   // played in place: nothing to convert
void SD_StartMusic(int chunk) { (void)chunk; }
void SD_ContinueMusic(int chunk, int startoffs) { (void)chunk; (void)startoffs; }
void SD_MusicOn(void) {}
void SD_FadeOutMusic(void) {}
int  SD_MusicOff(void) { return 0; }
boolean SD_MusicPlaying(void) { return false; }
boolean SD_SetSoundMode(SDMode mode) { (void)mode; SoundMode = sdm_Off; return true; }   // no AdLib / PC sounds
boolean SD_SetMusicMode(SMMode mode) { MusicMode = mode; return true; }
word SD_SoundPlaying(void) { return 0; }
void SD_SetDigiDevice(SDSMode mode) { DigiMode = mode; }
