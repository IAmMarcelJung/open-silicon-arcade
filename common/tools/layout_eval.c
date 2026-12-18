// layout_eval.c — replay an rvsim -R run trace against a code layout: direct-mapped cache misses. Default =
// the Greyhound XIP cache (8 x 32 B, plus the prefetch of the word after each taken transfer, as rvsim);
// set_geometry() for another cache (gf180 nb I$: 128 x 16 B, no prefetch). Data reads from flash are not in
// the trace (~3% of XIP misses). Shared library for layout_text.py.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define XIP_LINE_SHIFT 5u        // 32 B lines
#define XIP_LINES      8u        // direct-mapped sets
#define MAX_LINES      4096u
#define WORD_MASK  3u
#define WORD       4u
#define NO_LINE    UINT64_MAX

static uint32_t line_shift = XIP_LINE_SHIFT, num_lines = XIP_LINES;
static int prefetch = 1;         // the word after a run's last byte is fetched too (XIP)

// Cache geometry: 2^shift B lines, lines sets (<= MAX_LINES), prefetch 0/1. Returns 0, -1 if out of range.
int set_geometry(uint32_t shift, uint32_t lines, int pf)
{
    if (!lines || lines > MAX_LINES)
        return -1;
    line_shift = shift;
    num_lines = lines;
    prefetch = pf;
    return 0;
}

static uint32_t n_runs;
static uint32_t *r_fid, *r_os, *r_oe;   // function, start offset, last-byte offset

// Runs -> (function, offsets); runs outside the nf listed functions (SRAM, startup) are dropped.
// fstart must be sorted ascending. Returns kept runs, -1 on error.
long load_trace(const char *path, uint32_t nf, const uint32_t *fstart, const uint32_t *fsize)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return -1;
    fseek(f, 0, SEEK_END);
    long bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    size_t total = (size_t)bytes / (2 * sizeof(uint32_t));
    uint32_t *raw = malloc(total * 2 * sizeof(uint32_t));
    free(r_fid); free(r_os); free(r_oe);
    r_fid = malloc(total * sizeof(uint32_t));
    r_os = malloc(total * sizeof(uint32_t));
    r_oe = malloc(total * sizeof(uint32_t));
    if (!raw || !r_fid || !r_os || !r_oe || fread(raw, 2 * sizeof(uint32_t), total, f) != total) {
        fclose(f);
        free(raw);
        return -1;
    }
    fclose(f);
    n_runs = 0;
    for (size_t i = 0; i < total; i++) {
        uint32_t s = raw[2 * i], e = raw[2 * i + 1];
        uint32_t lo = 0, hi = nf;                 // last function with fstart <= s
        while (hi - lo > 1) {
            uint32_t mid = (lo + hi) / 2;
            if (fstart[mid] <= s) lo = mid; else hi = mid;
        }
        if (!nf || s < fstart[lo] || e > fstart[lo] + fsize[lo] || e <= s)
            continue;
        r_fid[n_runs] = lo;
        r_os[n_runs] = s - fstart[lo];
        r_oe[n_runs] = e - 1u - fstart[lo];
        n_runs++;
    }
    free(raw);
    return n_runs;
}

// Last line a run touches: its last byte a, with prefetch the word after the word holding a (C code is 2-aligned).
static uint64_t last_line(uint32_t a)
{
    return (prefetch ? (a & ~WORD_MASK) + WORD : a) >> line_shift;
}

// Misses with function i at base[i]; per_func (may be NULL) gets misses per function.
uint64_t eval_dm(const uint32_t *base, uint64_t *per_func, uint32_t nf)
{
    uint64_t tag[MAX_LINES], misses = 0;
    for (unsigned k = 0; k < num_lines; k++) tag[k] = NO_LINE;
    if (per_func) memset(per_func, 0, nf * sizeof *per_func);
    for (uint32_t i = 0; i < n_runs; i++) {
        uint32_t b = base[r_fid[i]];
        uint64_t l0 = (b + r_os[i]) >> line_shift, l1 = last_line(b + r_oe[i]);
        for (uint64_t l = l0; l <= l1; l++) {
            unsigned set = (unsigned)(l % num_lines);
            if (tag[set] != l) {
                tag[set] = l;
                misses++;
                if (per_func) per_func[r_fid[i]]++;
            }
        }
    }
    return misses;
}

// Belady OPT with num_lines lines on this layout's line sequence: floor for any placement policy.
uint64_t eval_opt(const uint32_t *base)
{
    uint64_t n = 0;
    for (uint32_t i = 0; i < n_runs; i++) {
        uint32_t b = base[r_fid[i]];
        n += last_line(b + r_oe[i]) - ((b + r_os[i]) >> line_shift) + 1;
    }
    uint64_t *seq = malloc(n * sizeof *seq), *next = malloc(n * sizeof *next), k = 0, maxl = 0;
    for (uint32_t i = 0; i < n_runs; i++) {
        uint32_t b = base[r_fid[i]];
        for (uint64_t l = (b + r_os[i]) >> line_shift; l <= last_line(b + r_oe[i]); l++) {
            if (k && seq[k - 1] == l) continue;
            seq[k++] = l;
            if (l > maxl) maxl = l;
        }
    }
    uint64_t *last = malloc((maxl + 1) * sizeof *last);
    for (uint64_t l = 0; l <= maxl; l++) last[l] = UINT64_MAX;
    for (uint64_t i = k; i-- > 0;) {
        next[i] = last[seq[i]];
        last[seq[i]] = i;
    }
    uint64_t line[MAX_LINES], nu[MAX_LINES], misses = 0;
    unsigned used = 0;
    for (uint64_t i = 0; i < k; i++) {
        unsigned j = 0;
        while (j < used && line[j] != seq[i]) j++;
        if (j == used) {
            misses++;
            if (used < num_lines) used++;
            else {
                j = 0;
                for (unsigned m = 1; m < num_lines; m++) if (nu[m] > nu[j]) j = m;
            }
            line[j] = seq[i];
        }
        nu[j] = next[i];
    }
    free(seq); free(next); free(last);
    return misses;
}
