// fab_cfg_test.c — host test of common/fab_cfg.c against a model of fabulous_fabric rtl/fabric_config.sv
// (2-bit state register incl. the unused encoding 3, frame registers, frame strobes into a config memory).
// Faults on the bus: extra word, lost word, flash read glitch, state upset; once or on every load.
// Usage: fab_cfg_test [bitstream.h]   (default: synthetic bitstream of the same shape)
#define FAB_CFG_HOST
#include "../../../../common/fab_cfg.c"

#include <stdlib.h>
#include <string.h>

#define ROWS        16u
#define COLS        11u
#define FRAMES      20u
#define COL_SHIFT   27u
#define COL_MASK    0xFu
#define FRAME_MASK  ((1u << FRAMES) - 1u)
#define START       0xFAB0FAB1u
#define DESYNC      (1u << 20)
#define PREAMBLE    4u
#define MAX_WORDS   65536u
#define SEED        12345u
#define LCG_A       1103515245u
#define LCG_C       12345u
#define POS_STEP    37u               // fault positions tried (stride through the stream)
#define POISON      0xDEADBEEFu       // value of an injected extra word

enum { S_IDLE, S_HEADER, S_DATA, S_ILLEGAL };
enum fault { F_NONE, F_EXTRA, F_DROP, F_GLITCH, F_UPSET };
static const char *fault_name[] = { "none", "extra", "drop", "glitch", "upset" };

static struct {
    unsigned state, rs, col;
    uint32_t fsel, rows[ROWS];
    uint32_t mem[COLS][FRAMES][ROWS];
} m;

static uint32_t bs[MAX_WORDS], n_bs;
static uint32_t clean_mem[COLS][FRAMES][ROWS];
static enum fault fault;
static uint32_t fault_pos, load_no, pos, glitch_saved;
static bool fault_every, glitched;
static uint32_t now;

static void model_word(uint32_t x)
{
    switch (m.state) {
    case S_IDLE:
        if (x == START)
            m.state = S_HEADER;
        break;
    case S_HEADER:
        if (x & DESYNC) {
            m.state = S_IDLE;
        } else {
            m.state = S_DATA;
            m.fsel = x & FRAME_MASK;
            m.col = (x >> COL_SHIFT) & COL_MASK;
            m.rs = ROWS - 1;
        }
        break;
    case S_DATA:
        m.rows[m.rs] = x;
        if (m.rs == 0) {
            m.state = S_HEADER;
            for (unsigned f = 0; f < FRAMES; f++)
                if (m.col < COLS && (m.fsel >> f & 1u))
                    memcpy(m.mem[m.col][f], m.rows, sizeof m.rows);
        } else {
            m.rs--;
        }
        break;
    default:                              // no case item: next_state = curr_state
        break;
    }
}

static bool fault_now(void)
{
    return (fault_every || load_no == 1) && pos == fault_pos;
}

void cfg_write(uint32_t x)
{
    if (x == START) {                     // a load's stream (resync words never equal START)
        load_no++;
        pos = 0;
        if (fault == F_GLITCH && (fault_every || load_no == 1)) {
            glitch_saved = bs[PREAMBLE + 1 + fault_pos];
            bs[PREAMBLE + 1 + fault_pos] ^= DESYNC;   // read glitch on a later word of this load
            glitched = true;
        }
    } else if (load_no) {
        pos++;
    }
    if (fault_now() && fault == F_DROP)
        return;
    if (fault_now() && fault == F_EXTRA)
        model_word(POISON);
    model_word(x);
    if (fault_now() && fault == F_UPSET)
        m.state = S_ILLEGAL;
}

bool cfg_busy(void)
{
    if (glitched) {                       // the glitch lasts for one read pass
        bs[PREAMBLE + 1 + fault_pos] = glitch_saved;
        glitched = false;
    }
    return m.state != S_IDLE;
}

uint32_t cfg_cycles(void)
{
    return now++;
}

static uint32_t lcg(uint32_t *s)
{
    return *s = *s * LCG_A + LCG_C;
}

static void synth_bitstream(void)
{
    uint32_t s = SEED;
    n_bs = 0;
    for (unsigned i = 0; i < PREAMBLE; i++)
        bs[n_bs++] = 0;
    bs[n_bs++] = START;
    for (unsigned c = 0; c < COLS; c++)
        for (unsigned f = 0; f < FRAMES; f++) {
            bs[n_bs++] = (c << COL_SHIFT) | (1u << f);
            for (unsigned r = 0; r < ROWS; r++)
                bs[n_bs++] = lcg(&s) & lcg(&s);   // sparse like real config data (~1/4 of the bits set)
        }
    bs[n_bs++] = DESYNC;
}

static bool read_header(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f)
        return false;
    int ch;
    while ((ch = fgetc(f)) != EOF && ch != '{')
        ;
    unsigned v;
    n_bs = 0;
    while (n_bs < MAX_WORDS && fscanf(f, " 0x%x ,", &v) == 1)
        bs[n_bs++] = v;
    fclose(f);
    return n_bs > 0;
}

static void reset_model(void)
{
    memset(&m, 0, sizeof m);
    load_no = pos = 0;
    glitched = false;
}

static int failures;
#define HIST_LOGS 8u
static struct { enum fault f; char log[FAB_CFG_TRIES + 1]; unsigned n; } hist[HIST_LOGS * 5];
static unsigned n_hist;

static void hist_add(enum fault f, const char *log)
{
    for (unsigned i = 0; i < n_hist; i++)
        if (hist[i].f == f && !strcmp(hist[i].log, log)) {
            hist[i].n++;
            return;
        }
    if (n_hist < sizeof hist / sizeof hist[0]) {
        hist[n_hist].f = f;
        strcpy(hist[n_hist].log, log);
        hist[n_hist++].n = 1;
    }
}

// One boot with the given fault; check result, log and the configuration.
static void run(enum fault f, uint32_t at, bool every, bool expect_ok, const char *expect_log)
{
    reset_model();
    fault = f;
    fault_pos = at;
    fault_every = every;
    bool ok = fab_cfg_load(bs, n_bs);
    bool mem_ok = !memcmp(m.mem, clean_mem, sizeof m.mem);
    bool log_ok = !expect_log || !strcmp(fab_cfg_diag.log, expect_log);
    hist_add(f, fab_cfg_diag.log);
    bool pass = ok == expect_ok && (!ok || mem_ok) && log_ok;
    if (!pass) {
        failures++;
        printf("FAIL %-6s at %5u every=%d: ok=%d mem=%d log=%s\n", fault_name[f], at, every, ok, mem_ok,
               fab_cfg_diag.log);
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 ? !read_header(argv[1]) : (synth_bitstream(), false)) {
        fprintf(stderr, "cannot read %s\n", argv[1]);
        return EXIT_FAILURE;
    }
    reset_model();
    fault = F_NONE;
    for (uint32_t i = 0; i < n_bs; i++)
        model_word(bs[i]);
    memcpy(clean_mem, m.mem, sizeof m.mem);
    if (m.state != S_IDLE) {
        fprintf(stderr, "bitstream does not end idle\n");
        return EXIT_FAILURE;
    }
    uint32_t stream = n_bs - PREAMBLE - 1;   // words after START
    unsigned runs = 0, retried = 0;
    run(F_NONE, 0, false, true, "K");
    runs++;
    // Once: any word in the stream (not the last: a fault after the last word is outside the load).
    for (uint32_t at = 1; at + 1 < stream; at += POS_STEP) {
        run(F_EXTRA, at, false, true, NULL);
        run(F_DROP, at, false, true, NULL);
        run(F_GLITCH, at, false, true, NULL);
        run(F_UPSET, at, false, false, "L");
        runs += 4;
        retried += fab_cfg_diag.tries > 1;
    }
    // On every load: gives up.
    run(F_EXTRA, stream / 2, true, false, NULL);
    run(F_UPSET, stream / 2, true, false, "L");
    runs += 2;
    for (unsigned i = 0; i < n_hist; i++)
        printf("  %-6s %-5s %u\n", fault_name[hist[i].f], hist[i].log, hist[i].n);
    printf("fab_cfg_test: %u words, %u runs, %d failures\n", n_bs, runs, failures);
    return failures ? EXIT_FAILURE : EXIT_SUCCESS;
}
